"""Report writers: text, JSON, SARIF 2.1.0 and a standalone escaped HTML page."""
from __future__ import annotations

import json
from collections.abc import Sequence
from html import escape

from .codefont import STACK

from . import __version__
from .models import AnalysisResult
from .rules import RULES

SARIF_SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"
_SARIF_LEVEL = {"info": "note", "low": "note", "medium": "warning", "high": "error", "critical": "error"}


def to_json(entries: list[tuple[str, AnalysisResult]], skipped: Sequence[tuple[str, str]] = ()) -> str:
    """JSON report for one or more analysed files; ``skipped`` lists (path, reason) of files not analysed."""
    payload = {
        "tool": "quality-studio",
        "version": __version__,
        "source_executed": False,
        "files": [{"path": path, **result.to_dict()} for path, result in entries],
        "skipped": [{"path": path, "reason": reason} for path, reason in skipped],
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def _skipped_notifications(skipped: Sequence[tuple[str, str]]) -> list[dict]:
    """SARIF toolExecutionNotifications for files that were not analysed."""
    return [{"level": "warning", "message": {"text": f"Dosya analiz edilmedi: {reason}"},
             "locations": [{"physicalLocation": {"artifactLocation": {"uri": path.replace("\\", "/")}}}]}
            for path, reason in skipped]


def to_sarif(entries: list[tuple[str, AnalysisResult]], skipped: Sequence[tuple[str, str]] = ()) -> str:
    """SARIF 2.1.0 report for CI code-scanning tools; skipped files become tool notifications."""
    rule_ids = list(RULES)
    rules = [
        {
            "id": meta.id,
            "name": meta.name.replace(" ", ""),
            "shortDescription": {"text": meta.name},
            "fullDescription": {"text": meta.why},
            "help": {"text": meta.fix},
            "defaultConfiguration": {"level": _SARIF_LEVEL[meta.severity]},
            "properties": {
                "category": meta.category,
                "tags": [meta.category.lower().replace(" ", "-")] + ([f"external/cwe/{meta.cwe.lower()}"] if meta.cwe else []),
            },
        }
        for meta in RULES.values()
    ]
    results = []
    for path, result in entries:
        for finding in result.findings:
            item = {
                "ruleId": finding.rule,
                "level": _SARIF_LEVEL[finding.severity],
                "message": {"text": f"{finding.message}. {finding.why}"},
                "locations": [{"physicalLocation": {
                    "artifactLocation": {"uri": path.replace("\\", "/")},
                    "region": {"startLine": finding.line, "endLine": finding.end_line},
                }}],
                "properties": {"confidence": finding.confidence, "category": finding.category,
                               "source": finding.source, "corroboratedBy": list(finding.corroborated_by)},
            }
            if finding.rule in rule_ids:
                item["ruleIndex"] = rule_ids.index(finding.rule)
            results.append(item)
    document = {
        "$schema": SARIF_SCHEMA,
        "version": "2.1.0",
        "runs": [{
            "tool": {"driver": {"name": "quality-studio", "version": __version__, "rules": rules}},
            "invocations": [{"executionSuccessful": True,
                             "toolExecutionNotifications": _skipped_notifications(skipped)}],
            "results": results,
        }],
    }
    return json.dumps(document, indent=2, ensure_ascii=False)


def to_text(entries: list[tuple[str, AnalysisResult]], skipped: Sequence[tuple[str, str]] = ()) -> str:
    """One line per finding, one warning per skipped file, plus a summary line."""
    lines: list[str] = []
    for path, result in entries:
        for finding in result.findings:
            lines.append(f"{path}:{finding.line}: {finding.rule} [{finding.severity}] {finding.message}")
    lines += [f"{path}: {reason}" for path, reason in skipped]
    total = sum(len(r.findings) for _, r in entries)
    summary = f"{len(entries)} dosyada {total} bulgu."
    if skipped:
        summary += f" {len(skipped)} dosya analiz edilemedi."
    lines.append(summary)
    return "\n".join(lines)


def _section(title: str, code: str, result: AnalysisResult) -> str:
    rows = "".join(
        f"<tr><td>{f.line}</td><td>{escape(f.rule)}</td><td>{escape(f.severity)}</td>"
        f"<td>{escape(f.category)}</td><td>{escape(f.message)}</td><td>{escape(f.fix)}</td></tr>"
        for f in result.findings
    )
    score = escape(str(result.metrics.get("score", "n/a")))
    return (f"<section><h2>{escape(title)}</h2><p>Sezgisel skor: {score} | Bulgu: {len(result.findings)}</p>"
            f"<pre>{escape(code)}</pre><table><thead><tr><th>Satır</th><th>Kural</th><th>Önem</th>"
            f"<th>Kategori</th><th>Sorun</th><th>Öneri</th></tr></thead><tbody>{rows}</tbody></table></section>")


def to_html(before: tuple[str, AnalysisResult], after: tuple[str, AnalysisResult] | None = None) -> str:
    """Standalone, HTML-escaped report; pass `after` for a before/after view."""
    body = _section("Önce" if after else "Kaynak", *before)
    if after:
        body += _section("Sonra", *after)
    style = ("body{font:15px system-ui;max-width:1100px;margin:40px auto;padding:0 20px;background:#0d1117;color:#e6edf3}"
             f"pre{{overflow:auto;background:#161b22;padding:20px;border-radius:8px;font:13px/1.6 {STACK}}}"
             "table{border-collapse:collapse;width:100%;font-size:13px}"
             "th,td{border:1px solid #30363d;padding:9px;text-align:left}section{margin-bottom:36px}h1{color:#5eead4}")
    return ("<!doctype html><html lang=\"tr\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width\"><title>Kod Kalitesi Raporu</title>"
            f"<style>{style}</style></head><body><h1>Kod Kalitesi İncelemesi</h1>"
            "<p>Yalnızca statik sezgiler. Gönderilen kod çalıştırılmadı. Skorlar doğruluk veya güvenlik kanıtı değildir.</p>"
            f"{body}</body></html>")
