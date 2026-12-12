"""Stilometri ve AST sinyallerini birleştiren Yapay Zekâ vs İnsan kodu analiz ve karşılaştırma modülü.

Hiçbir kod çalıştırılmaz; üretilen skorlar olasılıksal stilometrik göstergelerdir, yazarlık kanıtı değildir.
"""
from __future__ import annotations

import ast
import statistics

from .astutil import FUNCTION_NODES
from .config import Config
from .engine import analyze
from .suppress import extract_comments

_IGNORED_NAMES = {"_", "self", "cls"}
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _is_regular_comment(text: str) -> bool:
    lower = text.lower()
    return "# noqa" not in lower and "# cqs:" not in lower


def _collect_identifiers(tree: ast.Module) -> list[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, FUNCTION_NODES):
            names.add(node.name)
            names.update(a.arg for a in (*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs))
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
    return sorted(n for n in names if n not in _IGNORED_NAMES and not (n.startswith("__") and n.endswith("__")))


def _type_and_doc_ratios(tree: ast.Module) -> tuple[float, float]:
    funcs = [n for n in ast.walk(tree) if isinstance(n, FUNCTION_NODES)]
    if not funcs:
        return 0.0, 0.0
    total_slots, annotated, documented = 0, 0, 0
    for fn in funcs:
        if ast.get_docstring(fn):
            documented += 1
        args = [a for a in (*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs) if a.arg not in {"self", "cls"}]
        total_slots += len(args) + 1
        annotated += sum(a.annotation is not None for a in args) + int(fn.returns is not None)
    hint_ratio = round(annotated / total_slots, 3) if total_slots else 0.0
    doc_ratio = round(documented / len(funcs), 3)
    return hint_ratio, doc_ratio


def extract_features(code: str, result=None, config: Config | None = None) -> dict:
    """Koddan stilometrik ve yapısal AI/İnsan özniteliklerini çıkarır."""
    result = result or analyze(code, config)
    if not result.valid:
        return {"valid": False, "error": result.findings[0].why}
    tree = ast.parse(code)
    nonblank = result.metrics["nonblank_lines"]
    comment_lines = len({c.line for c in extract_comments(code) if _is_regular_comment(c.text)})
    identifiers = _collect_identifiers(tree)
    hint_ratio, doc_ratio = _type_and_doc_ratios(tree)
    aip_findings = [f for f in result.findings if f.category == "AI Pattern"]
    aip_rules = sorted({f.rule for f in aip_findings})
    return {
        "valid": True,
        "nonblank_lines": nonblank,
        "comment_lines": comment_lines,
        "comment_ratio": round(comment_lines / max(nonblank, 1), 3),
        "identifier_count": len(identifiers),
        "avg_identifier_length": round(statistics.fmean(map(len, identifiers)), 2) if identifiers else 0.0,
        "max_identifier_length": max(map(len, identifiers), default=0),
        "type_hint_ratio": hint_ratio,
        "docstring_ratio": doc_ratio,
        "comprehension_count": sum(isinstance(n, _COMPREHENSIONS) for n in ast.walk(tree)),
        "aip_count": len(aip_findings),
        "aip_unique_rules": aip_rules,
        "aip_density": round(len(aip_findings) * 100 / max(nonblank, 1), 2),
        "quality_score": result.metrics["score"],
        "defect_count": result.metrics["defect_count"],
        "complexity_max": result.metrics["complexity_max_function"],
    }


def _score_aip(feat: dict, ai_signals: list[str]) -> int:
    unique_count = len(feat["aip_unique_rules"])
    delta = min(30, unique_count * 10)
    if feat["aip_density"] >= 15:
        delta += 15
    elif feat["aip_density"] >= 6:
        delta += 8
    elif feat["aip_count"] > 0:
        delta += 4
    if unique_count:
        rules_text = ", ".join(feat["aip_unique_rules"])
        ai_signals.append(f"{feat['aip_count']} YZ kalıbı tespit edildi ({rules_text})")
    return delta


def _score_style(feat: dict, ai_signals: list[str], human_signals: list[str]) -> int:
    delta = 0
    avg_len = feat["avg_identifier_length"]
    if feat["identifier_count"] >= 2:
        if avg_len >= 18:
            delta += 18
            ai_signals.append(f"Çok uzun tanımlayıcı adları (ort. {avg_len:.1f} karakter)")
        elif avg_len >= 13:
            delta += 10
            ai_signals.append(f"Açıklayıcı uzun değişken/fonksiyon adları (ort. {avg_len:.1f} karakter)")
        elif avg_len <= 7:
            delta -= 10
            human_signals.append(f"Kısa ve özlü tanımlayıcı adları (ort. {avg_len:.1f} karakter)")
    if feat["comment_lines"] >= 2 and feat["comment_ratio"] >= 0.25:
        delta += 14
        ai_signals.append(f"Yüksek yorum yoğunluğu (%{feat['comment_ratio'] * 100:.0f})")
    elif feat["comment_lines"] >= 1 and feat["comment_ratio"] >= 0.15:
        delta += 7
        ai_signals.append(f"Belirgin yorum yoğunluğu (%{feat['comment_ratio'] * 100:.0f})")
    elif feat["nonblank_lines"] >= 8 and feat["comment_lines"] == 0:
        delta -= 5
        human_signals.append("Satır içi açıklama yorumu yok (pratik insan yazımı eğilimi)")
    return delta


def _score_structure(feat: dict, ai_signals: list[str], human_signals: list[str]) -> int:
    delta = 0
    if feat["docstring_ratio"] >= 0.8 and feat["type_hint_ratio"] >= 0.7:
        delta += 12
        ai_signals.append("Tam docstring ve tip belirteci kapsamı")
    elif feat["docstring_ratio"] >= 0.8 and feat["nonblank_lines"] <= 35:
        delta += 6
        ai_signals.append("Kısa kod parçasında eksiksiz docstring")
    if feat["comprehension_count"] >= 1 and feat["aip_count"] == 0 and feat["avg_identifier_length"] < 13:
        delta -= 8
        human_signals.append("Özlü Pythonic yapı (comprehension) ve sıfır YZ kalıbı")
    return delta


def _verdict_label(ai_score: int) -> tuple[str, str, str]:
    if ai_score >= 60:
        conf = "yüksek" if ai_score >= 75 else "orta"
        return "ai_likely", "Yapay Zekâ Üretimi (Olası)", conf
    if ai_score >= 40:
        return "uncertain", "Belirsiz (Karma Sinyaller)", "düşük"
    conf = "yüksek" if ai_score <= 22 else "orta"
    return "human_likely", "İnsan Yazımı (Olası)", conf


def analyze_authorship(code: str, config: Config | None = None, result=None) -> dict:
    """Kodun stilometrik olarak Yapay Zekâ mı yoksa İnsan yazımı mı olma olasılığını hesaplar.

    ``result`` verilirse (aynı kodun hazır analizi) kod ikinci kez analiz edilmez.
    """
    result = result if result is not None else analyze(code, config)
    feat = extract_features(code, result, config)
    if not feat["valid"]:
        return {"valid": False, "error": feat["error"]}
    ai_signals: list[str] = []
    human_signals: list[str] = []
    raw_score = (20 + _score_aip(feat, ai_signals) + _score_style(feat, ai_signals, human_signals)
                 + _score_structure(feat, ai_signals, human_signals))
    ai_score = max(2, min(98, raw_score))
    verdict, verdict_tr, confidence = _verdict_label(ai_score)
    aip_items = [f.to_dict() for f in result.findings if f.category == "AI Pattern"]
    return {
        "valid": True,
        "ai_score": ai_score,
        "human_score": 100 - ai_score,
        "verdict": verdict,
        "verdict_tr": verdict_tr,
        "confidence": confidence,
        "ai_signals": ai_signals,
        "human_signals": human_signals,
        "aip_findings": aip_items,
        "features": feat,
    }


def _feature_rows(first: dict, second: dict, label_a: str, label_b: str) -> list[dict]:
    fa, fb = first["features"], second["features"]
    return [
        {"Ölçüt": "YZ Benzerlik İndeksi (%)", label_a: f"%{first['ai_score']}", label_b: f"%{second['ai_score']}"},
        {"Ölçüt": "Tahmin", label_a: first["verdict_tr"], label_b: second["verdict_tr"]},
        {"Ölçüt": "Tetiklenen AIP kural sayısı", label_a: fa["aip_count"], label_b: fb["aip_count"]},
        {"Ölçüt": "100 satırda AIP yoğunluğu", label_a: fa["aip_density"], label_b: fb["aip_density"]},
        {"Ölçüt": "Ort. tanımlayıcı uzunluğu (karakter)", label_a: fa["avg_identifier_length"],
         label_b: fb["avg_identifier_length"]},
        {"Ölçüt": "Yorum satırı oranı (%)", label_a: round(fa["comment_ratio"] * 100, 1),
         label_b: round(fb["comment_ratio"] * 100, 1)},
        {"Ölçüt": "Tip belirteci oranı (%)", label_a: round(fa["type_hint_ratio"] * 100, 1),
         label_b: round(fb["type_hint_ratio"] * 100, 1)},
        {"Ölçüt": "Docstring oranı (%)", label_a: round(fa["docstring_ratio"] * 100, 1),
         label_b: round(fb["docstring_ratio"] * 100, 1)},
        {"Ölçüt": "Boş olmayan satır", label_a: fa["nonblank_lines"], label_b: fb["nonblank_lines"]},
        {"Ölçüt": "Kalite skoru (sezgisel)", label_a: fa["quality_score"], label_b: fb["quality_score"]},
        {"Ölçüt": "Kusur bulgusu (AIP hariç)", label_a: fa["defect_count"], label_b: fb["defect_count"]},
    ]


def compare_codes(code_a: str, code_b: str, label_a: str = "Kod A (İnsan)", label_b: str = "Kod B (YZ)",
                  config: Config | None = None) -> dict:
    """İki Python kodunu (ör. İnsan yazımı ve YZ yazımı) stilometri, AIP kalıpları ve kalite açısından karşılaştırır."""
    first, second = analyze_authorship(code_a, config), analyze_authorship(code_b, config)
    if not first["valid"]:
        return {"valid": False, "error": f"{label_a} geçersiz Python sözdizimine sahip: {first['error']}",
                "first": first, "second": second}
    if not second["valid"]:
        return {"valid": False, "error": f"{label_b} geçersiz Python sözdizimine sahip: {second['error']}",
                "first": first, "second": second}
    diff = second["ai_score"] - first["ai_score"]
    if abs(diff) < 10:
        winner, summary = "tie", (f"İki kod benzer düzeyde YZ sinyali taşıyor ({label_a}: %{first['ai_score']}, "
                                  f"{label_b}: %{second['ai_score']}).")
    elif diff > 0:
        winner = "second"
        summary = (f"{label_b}, {label_a} koduna göre {diff} puan daha yüksek YZ benzerliği taşıyor "
                   f"(%{second['ai_score']} vs %{first['ai_score']}).")
    else:
        winner = "first"
        summary = (f"{label_a}, {label_b} koduna göre {-diff} puan daha yüksek YZ benzerliği taşıyor "
                   f"(%{first['ai_score']} vs %{second['ai_score']}).")
    return {
        "valid": True,
        "label_a": label_a,
        "label_b": label_b,
        "first": first,
        "second": second,
        "score_diff": diff,
        "more_likely_ai": winner,
        "summary": summary,
        "feature_rows": _feature_rows(first, second, label_a, label_b),
    }


def evaluate_authorship_dataset(samples, config: Config | None = None, threshold: int = 50) -> dict:
    """Etiketli ('human', 'ai') veri seti üzerinde dedektörün doğruluk ve ayrıştırma başarımını ölçer."""
    scores: dict[str, list[int]] = {}
    tp = fp = tn = fn = skipped = 0
    for label, code in samples:
        res = analyze_authorship(code, config)
        if not res["valid"]:
            skipped += 1
            continue
        scores.setdefault(label, []).append(res["ai_score"])
        predicted_ai = res["ai_score"] >= threshold
        if label == "ai":
            tp += int(predicted_ai)
            fn += int(not predicted_ai)
        elif label == "human":
            fp += int(predicted_ai)
            tn += int(not predicted_ai)
    means = {k: round(statistics.fmean(v), 2) for k, v in scores.items() if v}
    total_binary = tp + fp + tn + fn
    precision = round(tp / (tp + fp), 3) if (tp + fp) else None
    recall = round(tp / (tp + fn), 3) if (tp + fn) else None
    f1 = round(2 * precision * recall / (precision + recall), 3) if precision and recall else None
    return {
        "threshold": threshold,
        "skipped": skipped,
        "mean_ai_score_by_label": means,
        "separation": round(means["ai"] - means["human"], 2) if {"ai", "human"} <= set(means) else None,
        "binary_metrics": {
            "total": total_binary, "tp": tp, "fp": fp, "tn": tn, "fn": fn,
            "accuracy": round((tp + tn) / total_binary, 3) if total_binary else None,
            "precision": precision, "recall": recall, "f1": f1,
        },
    }