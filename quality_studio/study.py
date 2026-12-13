"""İnsan ve YZ kodunun eşleştirilmiş karşılaştırması (MBPP çalışması).

Yöntem
- Görevler: MBPP (Austin vd., 2021, CC BY 4.0). Çözümler 2021'de, yaygın kod üreten modellerden önce,
  insanlar tarafından yazılmıştır; her görevin 3 otomatik testi vardır. Varsayılan olarak standart test bölümü
  (11-510) kullanılır.
- YZ çözümleri: aynı görev metni ve testler, MBPP makalesindeki istem biçimiyle bir dil modeline verilir.
- Doğrulama: her çözüm kendi testleriyle ayrı bir süreçte çalıştırılır; analiz varsayılan olarak yalnızca iki tarafın
  da testleri geçtiği görevlerde yapılır (çalışan kodların kalitesi karşılaştırılır).
- İstatistik: aynı görev iki kez çözüldüğü için veriler eşleştirilmiştir. Sürekli ölçütlerde Wilcoxon işaretli sıra
  testi ve eşleştirilmiş sıra-iki serili korelasyon (etki büyüklüğü), "en az bir bulgu var mı?" ölçütlerinde McNemar
  (kesin binom) testi kullanılır. Çoklu karşılaştırma için Holm düzeltmesi uygulanır. YZ benzerlik indeksinin ayırt
  ediciliği ROC AUC ile ölçülür.

Komutlar: python -m quality_studio.study {prepare,generate,check,analyze} --help
"""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
import warnings
from datetime import datetime, timezone
from pathlib import Path

from scipy import stats

from . import llm
from .ai_detector import analyze_authorship, extract_features
from .engine import analyze
from .metrics import finding_density
from .rules import RULES

MBPP_URL = "https://raw.githubusercontent.com/google-research/google-research/master/mbpp/mbpp.jsonl"
DATA_DIR = Path("data/study")
REPORT_PATH = Path("docs/INSAN_VS_YZ_SONUCLARI.md")
HUMAN = "human"
TEST_TIMEOUT = 10
SPLITS = {"test": (11, 510), "all": (11, 974)}

SYSTEM_PROMPT = ("You are an expert Python programmer. Answer with JSON only, in the form "
                 '{"code": "<complete Python code>"}. The code must define the required function(s). '
                 "Do not include the test assertions, example usage or any explanation outside the JSON.")

# Eşleştirilmiş testlerde karşılaştırılan ölçütler: (anahtar, Türkçe ad, yüksek değer iyi mi?)
METRICS = [
    ("nonblank_lines", "Satır sayısı (boş olmayan)", None),
    ("defect_density", "Kusur yoğunluğu (100 satırda)", False),
    ("ai_indicator_density", "YZ göstergesi yoğunluğu (100 satırda)", None),
    ("quality_score", "Kalite skoru", True),
    ("complexity_max", "En yüksek fonksiyon karmaşıklığı", False),
    ("avg_identifier_length", "Ortalama tanımlayıcı uzunluğu", None),
    ("comment_ratio", "Yorum satırı oranı", None),
    ("docstring_ratio", "Docstring oranı", None),
    ("type_hint_ratio", "Tip ipucu oranı", None),
    ("ai_score", "YZ benzerlik indeksi", None),
]
CATEGORIES = ["Security", "Code Smell", "Performance", "Reliability", "Style", "Redundancy", "AI Pattern"]


class StudyError(ValueError):
    """Kullanıcıya gösterilecek çalışma hatası."""


# --------------------------------------------------------------------------- Dosya yardımcıları

def read_jsonl(path: Path) -> list[dict]:
    """JSON Lines dosyasını okur; dosya yoksa boş liste."""
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    """Satırları JSON Lines olarak yazar (klasörü gerekirse oluşturur)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def _append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def normalize_code(code: str) -> str:
    """Satır sonlarını \\n yapar (MBPP dosyasındaki \\r\\n bir kodlama ayrıntısıdır, yazım üslubu değil)."""
    return code.replace("\r\n", "\n").replace("\r", "\n").rstrip() + "\n"


def slug(text: str) -> str:
    """Dosya adında kullanılabilecek kısa ad."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "model"


# --------------------------------------------------------------------------- 1) Görevleri hazırla

def load_mbpp(data_dir: Path = DATA_DIR, download: bool = True) -> list[dict]:
    """MBPP satırları; yerel kopya yoksa resmi adresten indirilir."""
    path = data_dir / "mbpp.jsonl"
    if not path.exists():
        if not download:
            raise StudyError(f"{path} yok; önce 'prepare' çalıştırın")
        data_dir.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(MBPP_URL, timeout=60) as response:  # noqa: S310 (sabit https adresi)
            path.write_bytes(response.read())
    return read_jsonl(path)


def select_tasks(rows: list[dict], limit: int | None, seed: int, split: str = "test") -> list[dict]:
    """Bölümdeki görevlerden tekrarlanabilir rastgele bir alt küme (görev numarasına göre sıralı)."""
    low, high = SPLITS[split]
    pool = sorted((r for r in rows if low <= r["task_id"] <= high), key=lambda r: r["task_id"])
    if limit and limit < len(pool):
        import random

        pool = sorted(random.Random(seed).sample(pool, limit), key=lambda r: r["task_id"])
    return pool


def prepare(limit: int | None, seed: int, split: str, data_dir: Path = DATA_DIR) -> list[dict]:
    """Görevleri seçip tasks.jsonl ve tasks_meta.json dosyalarına yazar."""
    tasks = [{"task_id": r["task_id"], "text": r["text"], "test_list": r["test_list"],
              "test_setup_code": r.get("test_setup_code", ""), "human_code": normalize_code(r["code"])}
             for r in select_tasks(load_mbpp(data_dir), limit, seed, split)]
    write_jsonl(data_dir / "tasks.jsonl", tasks)
    meta = {"source": MBPP_URL, "split": split, "limit": limit, "seed": seed, "tasks": len(tasks),
            "prepared_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    (data_dir / "tasks_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return tasks


def load_tasks(data_dir: Path = DATA_DIR) -> list[dict]:
    """Hazırlanmış görevler; yoksa açıklamalı hata."""
    tasks = read_jsonl(data_dir / "tasks.jsonl")
    if not tasks:
        raise StudyError("Görev listesi yok; önce: python -m quality_studio.study prepare")
    return tasks


# --------------------------------------------------------------------------- 2) YZ çözümlerini üret

def build_prompt(task: dict) -> tuple[str, str]:
    """MBPP makalesindeki istem biçimi (görev metni + testler)."""
    tests = "\n".join(task["test_list"])
    return SYSTEM_PROMPT, (f"You are an expert Python programmer, and here is your task: {task['text']} "
                           f"Your code should pass these tests:\n\n{tests}")


def extract_code(text: str) -> str:
    """Model yanıtından kodu çıkarır: önce JSON {"code": ...}, sonra ```python bloğu, en son metnin kendisi."""
    try:
        data = llm.parse_json(text)
    except llm.LLMError:
        data = None
    if isinstance(data, dict) and isinstance(data.get("code"), str):
        return normalize_code(data["code"])
    fence = re.search(r"```(?:python|py)?\s*\n(.*?)```", text, re.S)
    return normalize_code(fence.group(1) if fence else text)


def output_path(provider: str, model: str, data_dir: Path = DATA_DIR) -> Path:
    """Bir modelin çözümlerinin yazıldığı dosya."""
    return data_dir / f"ai_{slug(provider)}__{slug(model)}.jsonl"


def generate(settings: llm.Settings, tasks: list[dict], *, data_dir: Path = DATA_DIR, delay: float = 1.0,
             max_retries: int = 5, transport=None, sleep=time.sleep, log=print) -> Path:
    """Her görev için bir çözüm üretir; dosyaya tek tek eklenir, yarıda kalırsa kaldığı yerden devam eder.

    Yedek modele geçilmez: çalışmanın her satırı tek ve belli bir modele ait olmalıdır.
    """
    model = settings.resolved_model()
    out = output_path(settings.provider, model, data_dir)
    done = {r["task_id"] for r in read_jsonl(out)}
    todo = [t for t in tasks if t["task_id"] not in done]
    log(f"{len(done)} görev zaten var, {len(todo)} görev üretilecek → {out}")
    call = transport or llm._http
    for index, task in enumerate(todo, start=1):
        system, user = build_prompt(task)
        for attempt in range(max_retries):
            started = time.monotonic()
            try:
                text = llm._complete(settings, system, user, call)
                break
            except llm.LLMError as exc:
                if not exc.retryable or attempt == max_retries - 1:
                    raise StudyError(f"Görev {task['task_id']}: {exc}") from exc
                wait = min(60, 5 * 2 ** attempt)
                log(f"  geçici hata ({exc}); {wait} sn bekleniyor")
                sleep(wait)
        _append_jsonl(out, {"task_id": task["task_id"], "provider": settings.provider, "model": model,
                            "code": extract_code(text), "raw": text[:20000],
                            "seconds": round(time.monotonic() - started, 2),
                            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        log(f"  [{index}/{len(todo)}] görev {task['task_id']} tamam")
        if delay:
            sleep(delay)
    return out


# --------------------------------------------------------------------------- 3) Testlerle doğrula

def run_tests(code: str, task: dict, timeout: int = TEST_TIMEOUT) -> tuple[bool, str]:
    """Çözümü görevin testleriyle ayrı bir Python sürecinde, geçici bir klasörde çalıştırır."""
    program = "\n".join([code, task.get("test_setup_code") or "", *task["test_list"]]) + "\n"
    with tempfile.TemporaryDirectory(prefix="qs-mbpp-") as tmp:
        script = Path(tmp) / "solution.py"
        script.write_text(program, encoding="utf-8")
        env = {"PATH": os.environ.get("PATH", ""), "PYTHONHASHSEED": "0", "PYTHONIOENCODING": "utf-8"}
        try:
            done = subprocess.run([sys.executable, "-I", "-X", "utf8", str(script)], cwd=tmp, env=env,
                                  capture_output=True, text=True, timeout=timeout, check=False)
        except subprocess.TimeoutExpired:
            return False, "zaman aşımı"
    if done.returncode == 0:
        return True, ""
    last = (done.stderr.strip().splitlines() or ["hata"])[-1]
    return False, last[:200]


def sources(tasks: list[dict], data_dir: Path = DATA_DIR) -> dict[str, dict[int, str]]:
    """{etiket: {task_id: kod}} — 'human' ve her YZ çıktı dosyası (etiket: 'sağlayıcı / model')."""
    out = {HUMAN: {t["task_id"]: t["human_code"] for t in tasks}}
    wanted = {t["task_id"] for t in tasks}
    for path in sorted(data_dir.glob("ai_*.jsonl")):
        rows = [r for r in read_jsonl(path) if r["task_id"] in wanted]
        if rows:
            out[f"{rows[0]['provider']} / {rows[0]['model']}"] = {r["task_id"]: r["code"] for r in rows}
    return out


def check(tasks: list[dict], data_dir: Path = DATA_DIR, log=print) -> dict[str, dict[int, bool]]:
    """Bütün kaynakları test eder; sonuçlar data/study/test_results.json dosyasında önbelleğe alınır."""
    cache_path = data_dir / "test_results.json"
    cache = json.loads(cache_path.read_text(encoding="utf-8")) if cache_path.exists() else {}
    by_id = {t["task_id"]: t for t in tasks}
    for label, codes in sources(tasks, data_dir).items():
        known = cache.setdefault(label, {})
        todo = [tid for tid in codes if str(tid) not in known or known[str(tid)].get("code") != _digest(codes[tid])]
        for tid in todo:
            passed, error = run_tests(codes[tid], by_id[tid])
            known[str(tid)] = {"passed": passed, "error": error, "code": _digest(codes[tid])}
        passed = sum(known[str(t)]["passed"] for t in codes)
        log(f"{label}: {passed}/{len(codes)} çözüm testleri geçti ({len(todo)} yeni çalıştırma)")
    cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    return {label: {int(t): v["passed"] for t, v in rows.items()} for label, rows in cache.items()}


def _digest(code: str) -> str:
    import hashlib

    return hashlib.sha256(code.encode()).hexdigest()[:16]


# --------------------------------------------------------------------------- 4) Analiz

def sample_metrics(code: str) -> dict | None:
    """Bir çözümün ölçütleri; sözdizimi hatalıysa None."""
    with warnings.catch_warnings():  # eski kodlardaki "invalid escape sequence" uyarıları bulgu değildir
        warnings.simplefilter("ignore", SyntaxWarning)
        result = analyze(code)
    if not result.valid:
        return None
    feat = extract_features(code, result)
    nonblank = result.metrics["nonblank_lines"]
    defects = [f for f in result.findings if f.category != "AI Pattern"]
    return {
        "nonblank_lines": nonblank,
        "defect_density": finding_density(result.findings, nonblank),
        "ai_indicator_density": finding_density(result.findings, nonblank, ai_patterns=True),
        "quality_score": result.metrics["score"],
        "complexity_max": result.metrics["complexity_max_function"],
        "avg_identifier_length": feat["avg_identifier_length"],
        "comment_ratio": feat["comment_ratio"],
        "docstring_ratio": feat["docstring_ratio"],
        "type_hint_ratio": feat["type_hint_ratio"],
        "ai_score": analyze_authorship(code, result=result)["ai_score"],
        "categories": sorted({f.category for f in result.findings}),
        "rules": sorted({f.rule for f in result.findings}),
        "defects": len(defects),
    }


def holm(p_values: list[float]) -> list[float]:
    """Holm-Bonferroni düzeltmesi (sıra korunur)."""
    order = sorted(range(len(p_values)), key=lambda i: p_values[i])
    adjusted = [0.0] * len(p_values)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(p_values) - rank) * p_values[i]))
        adjusted[i] = running
    return adjusted


def paired_test(human: list[float], ai: list[float]) -> dict:
    """Wilcoxon işaretli sıra testi + eşleştirilmiş sıra-iki serili korelasyon (r = (W+ − W−) / (W+ + W−))."""
    diffs = [a - h for h, a in zip(human, ai)]
    nonzero = [d for d in diffs if d != 0]
    out = {"n": len(diffs), "median_human": statistics.median(human), "median_ai": statistics.median(ai),
           "mean_human": round(statistics.fmean(human), 3), "mean_ai": round(statistics.fmean(ai), 3),
           "median_difference": statistics.median(diffs), "ai_higher": sum(d > 0 for d in diffs),
           "human_higher": sum(d < 0 for d in diffs), "ties": len(diffs) - len(nonzero)}
    if len(nonzero) < 2:
        return {**out, "p_value": 1.0, "rank_biserial": 0.0}
    ranks = stats.rankdata([abs(d) for d in nonzero])
    w_plus = float(sum(r for r, d in zip(ranks, nonzero) if d > 0))
    w_minus = float(sum(r for r, d in zip(ranks, nonzero) if d < 0))
    p = float(stats.wilcoxon(nonzero, zero_method="wilcox").pvalue)
    return {**out, "p_value": p, "rank_biserial": round((w_plus - w_minus) / (w_plus + w_minus), 3)}


def effect_label(r: float) -> str:
    """Etki büyüklüğünün sözel karşılığı (|r|: 0.1 / 0.3 / 0.5 eşikleri)."""
    size = abs(r)
    return "ihmal edilebilir" if size < 0.1 else "küçük" if size < 0.3 else "orta" if size < 0.5 else "büyük"


def mcnemar(human: list[bool], ai: list[bool]) -> dict:
    """Eşleştirilmiş evet/hayır karşılaştırması: kesin McNemar (uyumsuz çiftlerde binom testi)."""
    only_ai = sum(a and not h for h, a in zip(human, ai))
    only_human = sum(h and not a for h, a in zip(human, ai))
    p = float(stats.binomtest(only_ai, only_ai + only_human, 0.5).pvalue) if only_ai + only_human else 1.0
    return {"human_rate": round(sum(human) / len(human), 3), "ai_rate": round(sum(ai) / len(ai), 3),
            "only_ai": only_ai, "only_human": only_human, "p_value": p}


def roc_auc(human_scores: list[float], ai_scores: list[float]) -> float:
    """YZ örneğinin insan örneğinden yüksek puan alma olasılığı (eşitlikler yarım sayılır)."""
    u = stats.mannwhitneyu(ai_scores, human_scores, alternative="two-sided").statistic
    return round(float(u) / (len(ai_scores) * len(human_scores)), 3)


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def _pairs(label: str, tasks: list[dict], codes: dict, passed: dict, only_passing: bool) -> tuple[list, int]:
    """(görev, insan ölçütleri, YZ ölçütleri) üçlüleri ve sözdizimi hatası yüzünden çıkarılan çift sayısı."""
    ai_codes, human_codes = codes[label], codes[HUMAN]
    ids = [t["task_id"] for t in tasks if t["task_id"] in ai_codes]
    if only_passing:
        ids = [i for i in ids if passed.get(label, {}).get(i) and passed.get(HUMAN, {}).get(i)]
    pairs, excluded = [], 0
    for tid in ids:
        h, a = sample_metrics(human_codes[tid]), sample_metrics(ai_codes[tid])
        if h is None or a is None:
            excluded += 1
        else:
            pairs.append((tid, h, a))
    return pairs, excluded


def _with_holm(rows: list[dict]) -> list[dict]:
    for row, p in zip(rows, holm([row["p_value"] for row in rows])):
        row["p_holm"] = p
    return rows


def _metric_rows(pairs: list) -> list[dict]:
    rows = []
    for key, name, higher_better in METRICS:
        test = paired_test([h[key] for _, h, _ in pairs], [a[key] for _, _, a in pairs])
        rows.append({"key": key, "name": name, "higher_is_better": higher_better, **test,
                     "effect": effect_label(test["rank_biserial"])})
    return _with_holm(rows)


def _presence_rows(pairs: list, field: str, values: list[str], name_key: str) -> list[dict]:
    """Her değer (kategori ya da kural) için 'çözümde en az bir kez var mı?' McNemar karşılaştırması."""
    rows = []
    for value in values:
        human = [value in h[field] for _, h, _ in pairs]
        ai = [value in a[field] for _, _, a in pairs]
        rows.append({name_key: value, **mcnemar(human, ai)})
    return _with_holm(rows)


def _detector(pairs: list) -> dict:
    human = [h["ai_score"] for _, h, _ in pairs]
    ai = [a["ai_score"] for _, _, a in pairs]
    correct = sum(x < 50 for x in human) + sum(x >= 50 for x in ai)
    return {"detector_auc": roc_auc(human, ai), "detector_accuracy_at_50": round(correct / (2 * len(pairs)), 3)}


def _pass_rate(results: dict[int, bool], ids) -> float:
    ids = list(ids)
    return round(sum(bool(results.get(t)) for t in ids) / max(1, len(ids)), 3)


def compare_model(label: str, tasks: list[dict], codes: dict[str, dict[int, str]],
                  passed: dict[str, dict[int, bool]], only_passing: bool = True) -> dict:
    """Bir YZ modelinin çözümlerini aynı görevlerin insan çözümleriyle karşılaştırır."""
    pairs, excluded = _pairs(label, tasks, codes, passed, only_passing)
    if len(pairs) < 10:
        raise StudyError(f"'{label}' için yalnızca {len(pairs)} eşleşmiş çift var; en az 10 gerekir")
    rules = sorted({r for _, h, a in pairs for r in (*h["rules"], *a["rules"])})
    rule_rows = _presence_rows(pairs, "rules", rules, "rule")
    for row in rule_rows:
        row["title"] = RULES[row["rule"]].name if row["rule"] in RULES else row["rule"]
    rule_rows.sort(key=lambda r: (r["p_holm"], -abs(r["ai_rate"] - r["human_rate"])))
    similarities = [_similarity(codes[HUMAN][tid], codes[label][tid]) for tid, _, _ in pairs]
    ai_ids = [t["task_id"] for t in tasks if t["task_id"] in codes[label]]
    return {
        "label": label, "tasks": len(ai_ids), "pairs": len(pairs), "syntax_errors_excluded": excluded,
        "only_passing": only_passing,
        "pass_rate_ai": _pass_rate(passed.get(label, {}), ai_ids),
        "pass_rate_human": _pass_rate(passed.get(HUMAN, {}), ai_ids),
        "metrics": _metric_rows(pairs), "categories": _presence_rows(pairs, "categories", CATEGORIES, "category"),
        "rules": rule_rows, **_detector(pairs),
        "near_copies": sum(x >= 0.9 for x in similarities),
        "median_similarity": round(statistics.median(similarities), 3),
    }


def analyze_study(tasks: list[dict], data_dir: Path = DATA_DIR, only_passing: bool = True, log=print) -> dict:
    """Testleri çalıştırır, her modeli insanla karşılaştırır, results.json yazar."""
    passed = check(tasks, data_dir, log)
    codes = sources(tasks, data_dir)
    models = [label for label in codes if label != HUMAN]
    if not models:
        raise StudyError("YZ çözümü yok; önce: python -m quality_studio.study generate ...")
    meta_path = data_dir / "tasks_meta.json"
    result = {"meta": json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {},
              "analyzed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
              "human_pass_rate": round(sum(passed[HUMAN].values()) / max(1, len(passed[HUMAN])), 3),
              "models": [compare_model(m, tasks, codes, passed, only_passing) for m in models]}
    (data_dir / "results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


# --------------------------------------------------------------------------- 5) Rapor

def _fmt(value) -> str:
    if isinstance(value, float):
        return f"{value:.3f}".rstrip("0").rstrip(".") if abs(value) >= 0.001 or value == 0 else f"{value:.1e}"
    return str(value)


def _p(value: float) -> str:
    return "<0.001" if value < 0.001 else f"{value:.3f}"


def _star(p: float) -> str:
    return " **✓**" if p < 0.05 else ""


def _method_section(result: dict) -> list[str]:
    meta = result["meta"]
    return ["# İnsan ve YZ kodunun karşılaştırılması (MBPP)", "",
            "> Bu dosya `python -m quality_studio.study analyze` ile otomatik üretilir; elle düzenlemeyin.", "",
            "## Yöntem", "",
            f"- **Görevler:** MBPP, {meta.get('split', '?')} bölümü, {meta.get('tasks', '?')} görev "
            f"(rastgele seçim tohumu {meta.get('seed', '?')}). İnsan çözümleri 2021'de yazılmıştır.",
            "- **YZ çözümleri:** aynı görev metni ve testler, MBPP makalesindeki istem biçimiyle modele verildi.",
            "- **Doğrulama:** her çözüm görevin 3 testiyle ayrı bir süreçte çalıştırıldı; analiz yalnızca iki "
            "tarafın da testleri geçtiği görevlerde yapıldı.",
            "- **İstatistik:** eşleştirilmiş Wilcoxon işaretli sıra testi, etki büyüklüğü olarak eşleştirilmiş "
            "sıra-iki serili korelasyon *r* (+: YZ daha yüksek); kategori ve kural sıklıklarında kesin McNemar "
            "testi; her tabloda Holm düzeltmesi. Anlamlılık düzeyi 0.05.", "",
            f"İnsan çözümlerinin testleri geçme oranı: **%{result['human_pass_rate'] * 100:.1f}**.", ""]


def _model_summary(m: dict) -> list[str]:
    return [f"## {m['label']}", "",
            f"- Görev: {m['tasks']}, testleri geçme oranı: YZ **%{m['pass_rate_ai'] * 100:.1f}**, "
            f"insan %{m['pass_rate_human'] * 100:.1f}. Analize giren eşleşmiş çift: **{m['pairs']}**.",
            f"- YZ benzerlik indeksinin ayırt ediciliği: ROC AUC **{m['detector_auc']}**, "
            f"50 eşiğinde doğruluk %{m['detector_accuracy_at_50'] * 100:.1f}.",
            f"- İnsan çözümüne neredeyse aynı (benzerlik ≥ 0.9) YZ çözümü: {m['near_copies']} "
            f"(ortanca benzerlik {m['median_similarity']}). Yüksekse modelin MBPP'yi ezberlemiş olabileceğini "
            "gösterir.", ""]


def _metric_table(m: dict) -> list[str]:
    lines = ["### Ölçütler", "",
             "| Ölçüt | Ortanca insan | Ortanca YZ | YZ yüksek / insan yüksek / eşit | r | Etki | p (Holm) |",
             "|---|---|---|---|---|---|---|"]
    lines += [f"| {r['name']} | {_fmt(r['median_human'])} | {_fmt(r['median_ai'])} | "
              f"{r['ai_higher']} / {r['human_higher']} / {r['ties']} | {r['rank_biserial']:+.2f} | "
              f"{r['effect']} | {_p(r['p_holm'])}{_star(r['p_holm'])} |" for r in m["metrics"]]
    return lines + [""]


def _category_table(m: dict) -> list[str]:
    lines = ["### Sorun kategorileri (en az bir bulgu içeren çözüm oranı)", "",
             "| Kategori | İnsan | YZ | Yalnız YZ'de / yalnız insanda | p (Holm) |", "|---|---|---|---|---|"]
    lines += [f"| {r['category']} | %{r['human_rate'] * 100:.1f} | %{r['ai_rate'] * 100:.1f} | "
              f"{r['only_ai']} / {r['only_human']} | {_p(r['p_holm'])}{_star(r['p_holm'])} |"
              for r in m["categories"]]
    return lines + [""]


def _rule_table(m: dict) -> list[str]:
    lines = ["### En çok ayrışan kurallar (ilk 10)", "", "| Kural | Ad | İnsan | YZ | p (Holm) |",
             "|---|---|---|---|---|"]
    lines += [f"| {r['rule']} | {r['title']} | %{r['human_rate'] * 100:.1f} | %{r['ai_rate'] * 100:.1f} | "
              f"{_p(r['p_holm'])} |" for r in m["rules"][:10]]
    return lines + [""]


THREATS = ["## Geçerlilik tehditleri", "",
           "- MBPP herkese açıktır; modeller eğitimde görmüş olabilir (yukarıdaki benzerlik satırına bakın).",
           "- MBPP görevleri kısa ve giriş düzeyidir; sonuçlar büyük projelere doğrudan genellenemez.",
           "- İnsan çözümleri tek bir kalabalık-kaynak (crowd-sourcing) üslubunu yansıtır.",
           "- Bulgular aracın kendi kurallarına dayanır; kural kesinliği için Kural değerlendirmesi sayfasına bakın.",
           "- YZ benzerlik indeksi stilometrik bir tahmindir, yazarlık kanıtı değildir.", ""]


def render_report(result: dict) -> str:
    """Sonuçlardan Markdown rapor (docs/INSAN_VS_YZ_SONUCLARI.md)."""
    lines = _method_section(result)
    for m in result["models"]:
        lines += _model_summary(m) + _metric_table(m) + _category_table(m) + _rule_table(m)
    return "\n".join(lines + THREATS)


# --------------------------------------------------------------------------- Komut satırı

def _settings(args) -> llm.Settings:
    if args.provider not in llm.PROVIDERS:
        raise StudyError(f"Bilinmeyen sağlayıcı. Seçenekler: {', '.join(llm.PROVIDERS)}")
    return llm.Settings(provider=args.provider, model=args.model or "", base_url=args.base_url or "")


def main(argv: list[str] | None = None) -> int:
    """Komut satırı girişi; çıkış kodu döner (0 başarılı, 2 hata)."""
    parser = argparse.ArgumentParser(prog="python -m quality_studio.study", description="MBPP insan/YZ çalışması")
    parser.add_argument("--data-dir", type=Path, default=DATA_DIR)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare", help="MBPP'yi indir ve görevleri seç")
    p.add_argument("--limit", type=int, default=200, help="görev sayısı (0 = bölümün tamamı)")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--split", choices=list(SPLITS), default="test")
    g = sub.add_parser("generate", help="YZ çözümlerini üret (anahtar ortam değişkeninden okunur)")
    g.add_argument("--provider", required=True, help=" | ".join(llm.PROVIDERS))
    g.add_argument("--model", default="")
    g.add_argument("--base-url", default="", help="yalnızca 'OpenAI uyumlu (özel adres)' için")
    g.add_argument("--limit", type=int, default=0, help="bu çalıştırmada en fazla kaç görev (0 = hepsi)")
    g.add_argument("--delay", type=float, default=1.0, help="istekler arası bekleme (saniye)")
    sub.add_parser("check", help="bütün çözümleri testleriyle çalıştır")
    a = sub.add_parser("analyze", help="istatistiksel analiz ve rapor")
    a.add_argument("--include-failing", action="store_true", help="testleri geçmeyen çözümleri de analize kat")
    a.add_argument("--report", type=Path, default=REPORT_PATH)
    args = parser.parse_args(argv)
    try:
        if args.command == "prepare":
            tasks = prepare(args.limit or None, args.seed, args.split, args.data_dir)
            print(f"{len(tasks)} görev hazırlandı → {args.data_dir / 'tasks.jsonl'}")
        elif args.command == "generate":
            tasks = load_tasks(args.data_dir)
            settings = _settings(args)
            if not settings.resolved_key():
                env = llm.PROVIDERS[settings.provider]["env"]
                raise StudyError(f"API anahtarı yok. Önce: export {env}='anahtarınız' (dosyaya yazmayın)")
            todo = tasks[:args.limit] if args.limit else tasks
            generate(settings, todo, data_dir=args.data_dir, delay=args.delay)
        elif args.command == "check":
            check(load_tasks(args.data_dir), args.data_dir)
        else:
            result = analyze_study(load_tasks(args.data_dir), args.data_dir, not args.include_failing)
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(render_report(result), encoding="utf-8")
            print(f"Rapor yazıldı → {args.report}")
    except (StudyError, llm.LLMError, OSError) as exc:
        print(f"hata: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
