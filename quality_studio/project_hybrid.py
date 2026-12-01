"""Çok dosyalı hibrit proje optimizasyonu: AST + bağımlılık bağlamı + LLM + proje doğrulaması.

Zincir: proje grafiği (yaprak -> kök) -> bağlamlı LLM önerisi -> proje çapında sözleşme/referans doğrulaması
-> gerekirse geri bildirimle yeniden düzeltme -> doğrulanmamış kodu reddedip orijinali koruma -> optimize ZIP.
"""
from __future__ import annotations

import io
import json
import zipfile
from collections import Counter
from dataclasses import dataclass
from pathlib import PurePosixPath

from . import hybrid, llm
from .config import Config
from .engine import analyze
from .project_graph import _normalize_path, build_graph, context_for_file, verify_project_change

PROJECT_TASK = "project_opt"


@dataclass(frozen=True)
class OptimizeOptions:
    """Proje optimizasyonu ayarları."""

    live: bool = True
    refine_rounds: int = 1
    max_files: int = 12
    allow_behavior_change: bool = False
    config: Config | None = None


def _defect_stats(result) -> tuple[int, int]:
    defects = [f for f in result.findings if f.category != "AI Pattern" and f.rule != "CQ103"]
    high = sum(f.severity in ("critical", "high") for f in defects)
    return len(defects), high


def select_targets(files: list[dict], graph: dict, *, max_files: int = 12) -> dict:
    """Optimize edilecek dosyaları önceliklendirir ve yaprak-önce bağımlılık sırasına dizer."""
    eligible: list[dict] = []
    skipped: list[dict] = []
    order_pos = {path: idx for idx, path in enumerate(graph["order"])}
    for entry in files:
        path = _normalize_path(entry["path"])
        result, source = entry.get("result"), entry.get("source", "")
        if entry.get("error") or result is None:
            skipped.append({"path": path, "reason": entry.get("error") or "Okunamadı"})
        elif not result.valid:
            skipped.append({"path": path, "reason": "Sözdizimi hatası"})
        elif len(source) > llm.MAX_CODE_CHARS:
            skipped.append({"path": path, "reason": f"{llm.MAX_CODE_CHARS} karakter sınırını aşıyor"})
        else:
            defects, high = _defect_stats(result)
            if defects == 0:
                skipped.append({"path": path, "reason": "Düzeltilecek bulgu yok"})
            else:
                eligible.append({"path": path, "defects": defects, "high": high,
                                 "order": order_pos.get(path, len(order_pos))})

    if len(eligible) > max_files:
        ranked = sorted(eligible, key=lambda r: (-r["high"], -r["defects"], r["order"], r["path"]))
        chosen = ranked[:max_files]
        for extra in ranked[max_files:]:
            skipped.append({"path": extra["path"], "reason": f"Dosya limiti ({max_files}) nedeniyle atlandı"})
    else:
        chosen = eligible

    ordered = sorted(chosen, key=lambda r: (r["order"], r["path"]))
    return {"targets": ordered, "skipped": sorted(skipped, key=lambda r: r["path"])}


def _project_prompt(path: str, code: str, findings: list[dict], context_text: str) -> str:
    items = hybrid._rule_guidance(findings)
    neighbor = context_text or "(Bu dosyanın diğer proje dosyalarıyla içe/dışa bağımlılığı yok.)"
    return (
        llm.BEHAVIOR_RULE +
        f"Aşağıda bir projenin '{path}' dosyası, AST bulguları ve diğer proje dosyalarıyla ilişkileri var.\n"
        "KURALLAR:\n"
        "1) Diğer dosyaların kullandığı genel fonksiyon adlarını, sınıf adlarını, metot adlarını, parametre "
        "sayılarını/isimlerini ve __all__ listesini KESİNLİKLE BOZMA.\n"
        "2) Her bulgu için karar ver ('onayla' | 'yanlis_pozitif' | 'baglama_bagli'), gerekçe ve kısa açıklama yaz.\n"
        "3) Onayladığın ('onayla') TÜM bulguları kodda gerçekten düzelt; özellikle Güvenlik (SEC*), Performans "
        "(PERF*) ve Stil (CQ104/106) bulgularını atlama.\n"
        "   * 'eval()' için standart kütüphane 'ast.literal_eval' kullan (gerekirse 'import ast' ekle).\n"
        "   * '== None' / '!= None' için 'is None' / 'is not None' kullan.\n"
        "   * Döngüde '.count()' yerine döngü dışında 'collections.Counter' kullan.\n"
        "   * Döngüde 'x = x + [y]' yerine '.append()' veya liste üreteci kullan.\n"
        "4) Koda kesinlikle yeni \"\"\"...\"\"\" docstring veya açıklayıcı yorum satırı (# ...) EKLEME.\n"
        "5) 'yanlis_pozitif' dediğin bulgulara dokunma; değişiklik gerekmiyorsa kodu aynen bırak.\n"
        'JSON biçimi: {"aciklamalar": [{"rule": "...", "line": 0, "karar": "onayla | yanlis_pozitif | baglama_bagli", '
        '"gerekce": "...", "neden": "...", "duzeltme": "..."}], '
        '"ek_sorunlar": [{"line": 0, "alinti": "o satırdan birebir parça", "kategori": "'
        + " | ".join(llm.CANDIDATE_CATEGORIES) + '", "baslik": "kısa", "neden": "1 cümle", "duzeltme": "1 cümle"}], '
        '"kod": "tam düzeltilmiş Python kodu", "degisiklikler": ["kısa Türkçe madde"]}\n\n'
        f"PROJE İLİŞKİLERİ:\n{neighbor}\n\n"
        f"BULGULAR:\n{json.dumps(items, ensure_ascii=False)}\n\n"
        f"KOD ({path}):\n{code}"
    )


def _refine_prompt(path: str, code: str, previous: str, context_text: str, feedback: list[str]) -> str:
    neighbor = context_text or "(İç/dış bağımlılık yok.)"
    return (
        llm.BEHAVIOR_RULE +
        f"'{path}' dosyası için önceki düzeltmen proje doğrulamasından geçemedi. Sorunları gidererek yeniden düzelt.\n"
        "Genel fonksiyon/metot imzalarını, __all__ dışa aktarımlarını ve proje referanslarını koru; yeni bulgu doğurma.\n"
        "Koda yeni \"\"\"...\"\"\" docstring veya yorum satırı (# ...) EKLEME.\n"
        'JSON biçimi: {"kod": "tam düzeltilmiş kod", "degisiklikler": ["kısa Türkçe madde"]}\n\n'
        f"PROJE İLİŞKİLERİ:\n{neighbor}\n\n"
        f"DOĞRULAMA HATALARI:\n{json.dumps(feedback, ensure_ascii=False)}\n\n"
        f"ORİJİNAL KOD:\n{code}\n\nÖNCEKİ DENEME:\n{previous}"
    )


def _rejection_reasons(after: str, check: dict) -> list[str]:
    reasons = [f"{c['kontrol']}: {c['ayrinti']}" for c in check["checks"] if not c["gecti"]]
    parsed = analyze(after)
    if parsed.valid:
        reasons += [f"Kalan bulgu: {f['rule']} satır {f['line']}: {f['message']}"
                    for f in parsed.issues if f["category"] != "AI Pattern"]
    return reasons[:10]


def _doc_only_rejection() -> dict:
    return {
        "verified": False,
        "checks": [{"kontrol": "Gerçek düzeltme", "gecti": False,
                    "ayrinti": "Yalnızca docstring eklenmiş; gerçek bulgular düzeltilmemiş."}],
        "effect": None, "contract_issues": [], "new_broken_refs": [], "new_cycles": [],
    }


def _validate_candidate(raw, sources: dict[str, str], path: str, options: OptimizeOptions) -> dict:
    if not isinstance(raw, dict):
        raise llm.LLMError("Model beklenen JSON nesnesini döndürmedi.")
    before = sources[path]
    findings = analyze(before, options.config).issues
    chosen = [f for f in findings if f["category"] != "AI Pattern"][:llm.MAX_FINDINGS_PER_CALL]
    severities = {(f["rule"], f["line"]): f["severity"] for f in chosen}
    notes, rejected, dropped = hybrid._clean_explanations(raw.get("aciklamalar"), set(severities), severities)
    extras, rejected_extras = llm.clean_candidates(raw.get("ek_sorunlar"), before, findings, relocate=True)
    fixed_raw = raw.get("kod")
    if not isinstance(fixed_raw, str) or not fixed_raw.strip():
        return {"kod": None, "degisiklik_yok": True, "changes": [], "explanations": notes,
                "extra_issues": extras[:hybrid.MAX_EXTRA_ISSUES], "verification": None,
                "rejected": {"notes": rejected, "verdicts": dropped, "extras": rejected_extras}}
    raw_fixed = llm.strip_code_fence(fixed_raw) + "\n"
    raw_unchanged = raw_fixed.strip() == before.strip()
    fixed = raw_fixed if raw_unchanged else llm.strip_new_docstrings(before, raw_fixed)
    doc_only = not raw_unchanged and fixed.strip() == before.strip()
    if doc_only:
        check, fixed_out = _doc_only_rejection(), raw_fixed
    elif raw_unchanged:
        check, fixed_out = None, None
    else:
        check, fixed_out = verify_project_change(sources, path, fixed, options.config), fixed
    changes = [str(c)[:200] for c in raw.get("degisiklikler", []) if isinstance(c, str)][:8]
    return {"kod": fixed_out, "degisiklik_yok": raw_unchanged, "changes": changes,
            "explanations": notes, "extra_issues": extras[:hybrid.MAX_EXTRA_ISSUES], "verification": check,
            "rejected": {"notes": rejected, "verdicts": dropped, "extras": rejected_extras}}


def _unresolved_confirmed(before: str, after: str, explanations: dict, config: Config | None) -> list[str]:
    confirmed = Counter(key.split(":", 1)[0] for key, note in explanations.items()
                        if note.get("karar") == "onayla")
    if not confirmed:
        return []
    before_counts = Counter(f["rule"] for f in analyze(before, config).issues)
    after_res = analyze(after, config)
    if not after_res.valid:
        return []
    after_counts = Counter(f["rule"] for f in after_res.issues)
    return [f"Onayladığın '{rule}' bulgusu kodda hâlâ düzeltilmemiş; sadece docstring eklemek yetmez."
            for rule, count in sorted(confirmed.items())
            if after_counts[rule] > max(0, before_counts[rule] - count)]


def _refine_file(sources: dict[str, str], path: str, initial: dict, settings: llm.Settings,
                 options: OptimizeOptions, transport) -> tuple[dict, list[dict]]:
    current = initial
    history: list[dict] = []
    before = sources[path]
    context_text = context_for_file(build_graph(sources), path)
    rounds = max(0, min(int(options.refine_rounds), hybrid.MAX_REFINE_ROUNDS))
    for turn in range(1, rounds + 1):
        check = current["verification"]
        if not current["kod"] or not check:
            break
        missing = _unresolved_confirmed(before, current["kod"], current["explanations"], options.config)
        if check["verified"] and not missing:
            break
        feedback = [*_rejection_reasons(current["kod"], check), *missing][:10]
        prompt = _refine_prompt(path, before, current["kod"], context_text, feedback)

        def validate_refine(raw, prev_code=current["kod"]):
            if not isinstance(raw, dict) or not isinstance(raw.get("kod"), str) or not raw["kod"].strip():
                raise llm.LLMError("Model düzeltilmiş kod döndürmedi.")
            raw_fixed = llm.strip_code_fence(raw["kod"]) + "\n"
            if raw_fixed.strip() == prev_code.strip():
                raise llm.LLMError("Model önceki öneriyi değiştirmedi.")
            fixed = llm.strip_new_docstrings(before, raw_fixed)
            if fixed.strip() == before.strip():
                return {"kod": raw_fixed, "changes": [], "verification": _doc_only_rejection()}
            changes = [str(c)[:200] for c in raw.get("degisiklikler", []) if isinstance(c, str)][:8]
            return {"kod": fixed, "changes": changes,
                    "verification": verify_project_change(sources, path, fixed, options.config)}

        try:
            refined = llm._run_task(settings, "project_refine", (llm._SYSTEM, prompt), validate_refine,
                                    live=True, transport=transport).data
        except llm.LLMError as exc:
            history.append({"tur": turn, "gecti": False, "nedenler": feedback, "hata": str(exc)})
            break
        history.append({"tur": turn, "gecti": refined["verification"]["verified"], "nedenler": feedback, "hata": ""})
        current = {**current, "kod": refined["kod"], "changes": refined["changes"] or current["changes"],
                   "verification": refined["verification"]}
    return current, history


def optimize_project_file(sources: dict[str, str], path: str, settings: llm.Settings, *,
                          options: OptimizeOptions = OptimizeOptions(), transport=llm._http) -> dict:
    """Tek bir proje dosyasını komşu imzalarla birlikte LLM'e verir ve proje çapında doğrular."""
    norm = _normalize_path(path)
    before = sources[norm]
    findings = analyze(before, options.config).issues
    chosen = [f for f in findings if f["category"] != "AI Pattern" and f["rule"] != "CQ103"][:llm.MAX_FINDINGS_PER_CALL]
    if not chosen:
        return {"path": norm, "status": "degisiklik_yok", "before": before, "after": before, "candidate": None,
                "source": "–", "model": "–", "changes": [], "explanations": {}, "extra_issues": [],
                "verification": None, "refine_history": [], "error": None}
    llm._check_size(before)
    context_text = context_for_file(build_graph(sources), norm)
    prompt = _project_prompt(norm, before, chosen, context_text)
    outcome = llm._run_task(settings, PROJECT_TASK, (llm._SYSTEM, prompt),
                            lambda raw: _validate_candidate(raw, sources, norm, options),
                            live=options.live, transport=transport)
    data, history = _refine_file(sources, norm, outcome.data, settings, options, transport)
    check = data["verification"]
    if data["degisiklik_yok"] or data["kod"] is None:
        status, accepted = "degisiklik_yok", before
    elif check and check["verified"]:
        status, accepted = "optimize_edildi", data["kod"]
    else:
        status, accepted = "reddedildi", before
    return {"path": norm, "status": status, "before": before, "after": accepted, "candidate": data["kod"],
            "source": outcome.source, "model": outcome.model, "changes": data["changes"],
            "explanations": data["explanations"], "extra_issues": data["extra_issues"],
            "verification": check, "refine_history": history, "error": None}


def _total_defects(sources: dict[str, str], config: Config | None) -> int:
    total = 0
    for code in sources.values():
        res = analyze(code, config)
        if res.valid:
            total += sum(f.category != "AI Pattern" for f in res.findings)
    return total


def _build_summary(sources: dict[str, str], working: dict[str, str], results: list[dict],
                   config: Config | None) -> tuple[dict, dict]:
    before_graph, after_graph = build_graph(sources), build_graph(working)
    before_defects = _total_defects(sources, config)
    after_defects = _total_defects(working, config)
    counts = {name: sum(r["status"] == name for r in results)
              for name in ("optimize_edildi", "degisiklik_yok", "reddedildi", "hata")}
    summary = {
        "targeted": len(results),
        **counts,
        "findings_before": before_defects,
        "findings_after": after_defects,
        "resolved": before_defects - after_defects,
        "broken_refs_before": len(before_graph["broken_refs"]),
        "broken_refs_after": len(after_graph["broken_refs"]),
    }
    return summary, after_graph


def optimize_project(sources: dict[str, str], target_paths: list[str], settings: llm.Settings, *,
                     options: OptimizeOptions = OptimizeOptions(), transport=llm._http, on_progress=None) -> dict:
    """Seçili proje dosyalarını sırayla optimize eder; her doğrulanan değişiklik sonraki dosyaya temel olur."""
    working = {_normalize_path(p): code for p, code in sources.items()}
    results: list[dict] = []
    total = len(target_paths)
    for idx, raw_path in enumerate(target_paths, 1):
        path = _normalize_path(raw_path)
        if on_progress is not None:
            on_progress(idx, total, path)
        if path not in working:
            continue
        try:
            res = optimize_project_file(working, path, settings, options=options, transport=transport)
        except llm.LLMError as exc:
            before = working[path]
            res = {"path": path, "status": "hata", "before": before, "after": before, "candidate": None,
                   "source": "–", "model": settings.resolved_model(), "changes": [], "explanations": {},
                   "extra_issues": [], "verification": None, "refine_history": [], "error": str(exc)}
        results.append(res)
        if res["status"] == "optimize_edildi":
            working[path] = res["after"]
    summary, after_graph = _build_summary(sources, working, results, options.config)
    return {"before_sources": dict(sources), "after_sources": working, "results": results,
            "summary": summary, "after_graph": after_graph}


def _copy_safe_archive_entries(original_zip: bytes, updated: dict[str, str], out_zip: zipfile.ZipFile) -> set[str]:
    written: set[str] = set()
    with zipfile.ZipFile(io.BytesIO(original_zip)) as src:
        for info in src.infolist():
            if info.is_dir():
                continue
            pure = PurePosixPath(info.filename.replace("\\", "/"))
            if pure.is_absolute() or ".." in pure.parts or info.flag_bits & 1:
                raise ValueError("Güvensiz ZIP yolu veya şifreli dosya")
            norm = _normalize_path(str(pure))
            payload = updated[norm].encode("utf-8") if norm in updated else src.read(info.filename)
            out_zip.writestr(norm, payload)
            written.add(norm)
    return written


def build_optimized_zip(original_zip: bytes | None, after_sources: dict[str, str]) -> bytes:
    """Optimize edilmiş kodları ve orijinal ZIP'teki diğer dosyaları yeni bir ZIP arşivi olarak döndürür."""
    updated = {_normalize_path(p): code for p, code in after_sources.items()}
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as out_zip:
        written = _copy_safe_archive_entries(original_zip, updated, out_zip) if original_zip else set()
        for path in sorted(updated):
            if path not in written:
                out_zip.writestr(path, updated[path].encode("utf-8"))
    return buffer.getvalue()


def project_hybrid_report(outcome: dict) -> str:
    """Proje optimizasyon sonucunu tek JSON raporu olarak döndürür."""
    payload = {
        "summary": outcome["summary"],
        "files": [
            {k: r[k] for k in ("path", "status", "source", "model", "changes", "explanations",
                               "extra_issues", "verification", "refine_history", "error")}
            for r in outcome["results"]
        ],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)