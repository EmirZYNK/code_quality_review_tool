"""Git geçmişi kalite zaman çizelgesi.

Bir Git deposunun commit'lerini eskiden yeniye tarar ve her commit için projenin kalite skorunu, önem ve kategori
dağılımını hesaplar. Ardışık iki commit karşılaştırılarak her commit'in **getirdiği** ve **düzelttiği** bulgular
çıkarılır; böylece "kalite ne zaman, hangi değişiklikle bozuldu?" sorusu cevaplanır.

Tasarım notları
- Dosyalar çalışma klasörüne çıkarılmaz; içerik doğrudan Git nesnelerinden okunur (git ls-tree / cat-file).
- Aynı içerik (aynı blob kimliği) yalnızca bir kez analiz edilir; değişmeyen dosyalar önbellekten gelir.
  Bu yüzden 50 commit'lik bir geçmişin maliyeti, kabaca değişen dosya sayısı kadardır.
- Bulgu eşleştirmesi satır numarasına değil (dosya, kural, satırın kendisi) üçlüsüne dayanır; bir fonksiyonun
  üstüne kod eklenince aşağı kayan eski bulgular "yeni" sayılmaz.
- Bilinen sınırlama: dosya yeniden adlandırılırsa bulguları eski adda "düzeldi", yeni adda "eklendi" görünür.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import subprocess
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Callable

from .ai_detector import analyze_authorship
from .config import Config
from .engine import analyze
from .metrics import quality_score
from .models import SEVERITY_ORDER, Finding
from .project_scan import MAX_FILE_BYTES, MAX_FILES, _ignored

DEFAULT_COMMITS = 30
MAX_COMMITS = 200
GIT_TIMEOUT = 120
# Yalnızca açık https adreslerine izin verilir (file://, ssh, yerel yol enjeksiyonu yok).
_URL_RE = re.compile(r"^https://[A-Za-z0-9.-]+(?::\d+)?/[A-Za-z0-9._~/-]+?(?:\.git)?/?$")
_SEP = "\x1f"


class HistoryError(ValueError):
    """Depo okunamadığında veya geçersiz girdi verildiğinde."""


# --------------------------------------------------------------------------- Git yardımcıları

def _git(repo: str | Path, *args: str, data: bytes | None = None) -> bytes:
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    try:
        done = subprocess.run(["git", "-C", str(repo), *args], input=data, capture_output=True,
                              timeout=GIT_TIMEOUT, env=env, check=False)
    except FileNotFoundError as exc:
        raise HistoryError("git komutu bulunamadı; 'sudo apt install git' ile kurun") from exc
    except subprocess.TimeoutExpired as exc:
        raise HistoryError(f"git {args[0]} zaman aşımına uğradı") from exc
    if done.returncode != 0:
        message = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise HistoryError(f"git {args[0]} başarısız: {message[-1] if message else done.returncode}")
    return done.stdout


def is_git_repo(path: str | Path) -> bool:
    """Klasör bir Git deposu (veya bare depo) mu?"""
    try:
        return _git(path, "rev-parse", "--git-dir").strip() != b""
    except HistoryError:
        return False


def clone(url: str, dest: str | Path, depth: int = DEFAULT_COMMITS) -> Path:
    """Herkese açık bir depoyu yalnızca Git nesneleri olarak (bare) indirir."""
    url = url.strip()
    if not _URL_RE.match(url):
        raise HistoryError("Yalnızca https:// ile başlayan depo adresleri desteklenir, "
                           "ör. https://github.com/kullanici/depo")
    target = Path(dest) / "repo.git"
    _git(dest, "clone", "--bare", "--quiet", "--single-branch", "--no-tags",
         f"--depth={max(1, min(depth, MAX_COMMITS))}", "--", url, str(target))
    return target


@dataclass(frozen=True)
class Commit:
    sha: str
    author: str
    date: str
    subject: str

    @property
    def short(self) -> str:
        """Kısa commit kimliği (7 karakter)."""
        return self.sha[:7]


def list_commits(repo: str | Path, max_commits: int = DEFAULT_COMMITS, rev: str = "HEAD") -> list[Commit]:
    """Ana hattaki (first-parent) son commit'ler, eskiden yeniye."""
    count = max(1, min(int(max_commits), MAX_COMMITS))
    raw = _git(repo, "log", "--first-parent", f"-n{count}", f"--format=%H{_SEP}%an{_SEP}%aI{_SEP}%s", rev, "--")
    commits = []
    for line in raw.decode("utf-8", "replace").splitlines():
        sha, author, date, subject = (line.split(_SEP) + ["", "", ""])[:4]
        commits.append(Commit(sha, author, date, subject))
    return list(reversed(commits))


def _excluded(name: str, exclude: tuple[str, ...]) -> bool:
    return any(name == prefix.rstrip("/") or name.startswith(prefix.rstrip("/") + "/") for prefix in exclude)


def parse_exclude(text: str) -> tuple[str, ...]:
    """'examples/, tests' → ('examples', 'tests')"""
    return tuple(p.strip().strip("/") for p in re.split(r"[,\s]+", text or "") if p.strip().strip("/"))


def _python_blobs(repo: str | Path, sha: str, exclude: tuple[str, ...] = ()) -> dict[str, str]:
    """{yol: blob_kimliği} — commit'teki analiz edilecek .py dosyaları."""
    out: dict[str, str] = {}
    for entry in _git(repo, "ls-tree", "-r", "-z", sha).split(b"\0"):
        if not entry:
            continue
        meta, _, path = entry.partition(b"\t")
        mode, kind, blob = meta.split()
        name = path.decode("utf-8", "replace")
        if (kind == b"blob" and mode != b"120000" and name.endswith(".py") and not _ignored(PurePosixPath(name))
                and not _excluded(name, exclude)):
            out[name] = blob.decode()
    if len(out) > MAX_FILES:
        raise HistoryError(f"Bir commit'te çok fazla Python dosyası var (en fazla {MAX_FILES})")
    return out


def _read_blobs(repo: str | Path, blobs: list[str]) -> dict[str, bytes]:
    """Birden çok blob'u tek bir 'git cat-file --batch' çağrısıyla okur."""
    if not blobs:
        return {}
    raw = _git(repo, "cat-file", "--batch", data=("\n".join(blobs) + "\n").encode())
    out, pos = {}, 0
    for blob in blobs:
        header_end = raw.index(b"\n", pos)
        name, kind, size = raw[pos:header_end].split()
        size = int(size)
        out[name.decode()] = raw[header_end + 1:header_end + 1 + size]
        pos = header_end + 1 + size + 1
    return out


# --------------------------------------------------------------------------- Analiz

@dataclass
class _FileAnalysis:
    valid: bool
    nonblank: int
    findings: list[Finding] = field(default_factory=list)
    lines: list[str] = field(default_factory=list)
    skipped: str | None = None
    ai_score: int | None = None


def _analyze_blob(raw: bytes, config: Config | None) -> _FileAnalysis:
    if len(raw) > MAX_FILE_BYTES:
        return _FileAnalysis(True, 0, skipped="dosya çok büyük")
    try:
        source = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return _FileAnalysis(True, 0, skipped="UTF-8 değil")
    try:
        result = analyze(source, config)
    except ValueError as exc:
        return _FileAnalysis(True, 0, skipped=str(exc))
    ai = analyze_authorship(source, config, result) if result.valid else {"valid": False}
    return _FileAnalysis(result.valid, result.metrics.get("nonblank_lines", 0), list(result.findings),
                         source.splitlines(), ai_score=ai["ai_score"] if ai.get("valid") else None)


def _fingerprint(path: str, finding: Finding, lines: list[str]) -> tuple[str, str, str]:
    text = lines[finding.line - 1].strip() if 0 < finding.line <= len(lines) else ""
    return path, finding.rule, " ".join(text.split())


def _finding_row(path: str, finding: Finding) -> dict:
    return dict(finding.to_dict(), file=path)


def _snapshot(files: dict[str, _FileAnalysis]) -> tuple[Counter, dict]:
    keys: Counter = Counter()
    rows: dict = {}
    for path, item in files.items():
        for finding in item.findings:
            key = _fingerprint(path, finding, item.lines)
            keys[key] += 1
            rows.setdefault(key, _finding_row(path, finding))
    return keys, rows


def _sorted(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda f: (-SEVERITY_ORDER[f["severity"]], f["file"], f["line"]))


def _commit_point(commit: Commit, files: dict[str, _FileAnalysis], introduced: list[dict], fixed: list[dict]) -> dict:
    findings = [f for item in files.values() for f in item.findings]
    nonblank = sum(item.nonblank for item in files.values())
    severity = Counter(f.severity for f in findings)
    weighted = [(item.ai_score, item.nonblank) for item in files.values()
                if item.ai_score is not None and item.nonblank]
    ai_lines = sum(n for _, n in weighted)
    category = Counter(f.category for f in findings)
    return {
        "sha": commit.sha, "short": commit.short, "author": commit.author, "date": commit.date,
        "subject": commit.subject,
        "files": len(files), "lines": nonblank,
        "syntax_errors": sum(not item.valid for item in files.values()),
        "score": quality_score(findings, nonblank) if nonblank else 100,
        "issues": len(findings),
        # Satır sayısıyla ağırlıklı ortalama YZ benzerlik indeksi (0-100); kesin bir yazar tespiti değildir.
        "ai_score": round(sum(a * n for a, n in weighted) / ai_lines) if ai_lines else None,
        "severity": {s: severity.get(s, 0) for s in SEVERITY_ORDER},
        "category": dict(category),
        "introduced": _sorted(introduced), "fixed": _sorted(fixed),
    }


def _diff(before: tuple[Counter, dict], after: tuple[Counter, dict]) -> tuple[list[dict], list[dict]]:
    old_keys, old_rows = before
    new_keys, new_rows = after
    introduced = [new_rows[k] for k, n in (new_keys - old_keys).items() for _ in range(n)]
    fixed = [old_rows[k] for k, n in (old_keys - new_keys).items() for _ in range(n)]
    return introduced, fixed


def build_timeline(repo: str | Path, max_commits: int = DEFAULT_COMMITS, config: Config | None = None,
                   progress: Callable[[int, int], None] | None = None, exclude: tuple[str, ...] = ()) -> dict:
    """Depo geçmişinin kalite zaman çizelgesi.

    İlk taranan commit'in bulguları "eklendi" sayılmaz (önceki durum bilinmiyor); onun için
    ``baseline=True`` işaretlenir.
    """
    if not is_git_repo(repo):
        raise HistoryError("Bu klasör bir Git deposu değil")
    commits = list_commits(repo, max_commits)
    if not commits:
        raise HistoryError("Depoda commit bulunamadı")
    cache: dict[str, _FileAnalysis] = {}
    points: list[dict] = []
    previous = (Counter(), {})
    for index, commit in enumerate(commits):
        blobs = _python_blobs(repo, commit.sha, exclude)
        missing = sorted({b for b in blobs.values() if b not in cache})
        for blob, raw in _read_blobs(repo, missing).items():
            cache[blob] = _analyze_blob(raw, config)
        files = {path: cache[blob] for path, blob in blobs.items() if cache[blob].skipped is None}
        current = _snapshot(files)
        introduced, fixed = _diff(previous, current) if index else ([], [])
        point = _commit_point(commit, files, introduced, fixed)
        point["baseline"] = index == 0
        point["analyzed_new_files"] = len(missing)
        points.append(point)
        previous = current
        if progress:
            progress(index + 1, len(commits))
    return {"commits": points, "authors": author_summary(points), "hotspots": hotspots(points),
            "unique_files_analyzed": len(cache)}


# --------------------------------------------------------------------------- Özetler

def _weight(rows: list[dict]) -> int:
    return sum(SEVERITY_ORDER[r["severity"]] for r in rows)


def author_summary(points: list[dict]) -> list[dict]:
    """Yazar başına commit, getirilen ve düzeltilen bulgu sayısı (ilk/temel commit hariç)."""
    table: dict[str, dict] = {}
    for p in points:
        row = table.setdefault(p["author"], {"author": p["author"], "commits": 0, "introduced": 0, "fixed": 0})
        row["commits"] += 1
        if not p["baseline"]:
            row["introduced"] += len(p["introduced"])
            row["fixed"] += len(p["fixed"])
    for row in table.values():
        row["net"] = row["introduced"] - row["fixed"]
    return sorted(table.values(), key=lambda r: (-r["commits"], r["author"]))


def hotspots(points: list[dict], limit: int = 5) -> list[dict]:
    """Önem ağırlıklı en çok sorun getiren commit'ler."""
    ranked = [p for p in points if not p["baseline"] and p["introduced"]]
    ranked.sort(key=lambda p: (-_weight(p["introduced"]), p["date"]))
    return [{"short": p["short"], "subject": p["subject"], "author": p["author"], "date": p["date"],
             "introduced": len(p["introduced"]), "fixed": len(p["fixed"]), "weight": _weight(p["introduced"])}
            for p in ranked[:limit]]


def trend(points: list[dict]) -> dict:
    """İlk ve son commit arasındaki değişim (rapor ve özet kutucukları için)."""
    first, last = points[0], points[-1]
    with_code = [p for p in points if p["lines"]] or points  # Python kodu olmayan commit "en iyi" sayılmasın
    return {"score_first": first["score"], "score_last": last["score"], "score_change": last["score"] - first["score"],
            "ai_first": first["ai_score"], "ai_last": last["ai_score"],
            "issues_first": first["issues"], "issues_last": last["issues"],
            "introduced_total": sum(len(p["introduced"]) for p in points),
            "fixed_total": sum(len(p["fixed"]) for p in points),
            "best": max(with_code, key=lambda p: p["score"])["short"],
            "worst": min(with_code, key=lambda p: p["score"])["short"]}


def timeline_from_url(url: str, max_commits: int = DEFAULT_COMMITS, config: Config | None = None,
                      progress: Callable[[int, int], None] | None = None, exclude: tuple[str, ...] = ()) -> dict:
    """Adresten geçici bir klasöre indirip zaman çizelgesini çıkarır; klasör sonra silinir."""
    with tempfile.TemporaryDirectory(prefix="qs-history-") as tmp:
        repo = clone(url, tmp, depth=max_commits)
        return build_timeline(repo, max_commits, config, progress, exclude)


# --------------------------------------------------------------------------- Komut satırı

CSV_FIELDS = ["short", "date", "author", "subject", "files", "lines", "score", "ai_score", "issues",
              "introduced", "fixed", "critical", "high", "medium", "low", "info"]


def csv_rows(points: list[dict]) -> list[dict]:
    """Commit başına tek satır (rapordaki grafik ve tablolar için)."""
    return [{**{k: p[k] for k in ("short", "date", "author", "subject", "files", "lines", "score", "ai_score",
                                    "issues")},
             "introduced": len(p["introduced"]), "fixed": len(p["fixed"]), **p["severity"]} for p in points]


def main(argv: list[str] | None = None) -> int:
    """Komut satırı girişi; çıkış kodu döner (0 başarılı, 2 hata)."""
    parser = argparse.ArgumentParser(prog="python -m quality_studio.history",
                                     description="Git geçmişi kalite zaman çizelgesi")
    parser.add_argument("repo", help="yerel Git deposu klasörü veya https:// depo adresi")
    parser.add_argument("--commits", type=int, default=DEFAULT_COMMITS,
                        help=f"taranacak son commit sayısı (en fazla {MAX_COMMITS})")
    parser.add_argument("--exclude", default="", help="hariç tutulacak klasörler, ör. 'examples,tests'")
    parser.add_argument("--json", type=Path, help="bütün sonucu JSON olarak bu dosyaya yaz")
    parser.add_argument("--csv", type=Path, help="commit başına özet tabloyu CSV olarak bu dosyaya yaz")
    args = parser.parse_args(argv)
    exclude = parse_exclude(args.exclude)
    try:
        if args.repo.startswith("https://"):
            result = timeline_from_url(args.repo, args.commits, exclude=exclude)
        else:
            result = build_timeline(args.repo, args.commits, exclude=exclude)
    except HistoryError as exc:
        print(f"hata: {exc}", file=sys.stderr)
        return 2
    points = result["commits"]
    for p in points:
        ai = "–" if p["ai_score"] is None else f"%{p['ai_score']}"
        print(f"{p['short']}  {p['date'][:10]}  skor {p['score']:>3}  YZ {ai:>4}  bulgu {p['issues']:>4}  "
              f"+{len(p['introduced']):<3} -{len(p['fixed']):<3} {p['subject'][:50]}")
    t = trend(points)
    print(f"\nSkor {t['score_first']} → {t['score_last']} ({t['score_change']:+d}); "
          f"toplam {t['introduced_total']} bulgu eklendi, {t['fixed_total']} düzeldi.")
    if args.json:
        args.json.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.csv:
        with args.csv.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=CSV_FIELDS)
            writer.writeheader()
            writer.writerows(csv_rows(points))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
