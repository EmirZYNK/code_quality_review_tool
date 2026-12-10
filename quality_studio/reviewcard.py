"""İnceleme yorumu kartları (kod inceleme botu görünümü) için HTML parçaları.

Streamlit'ten bağımsızdır; app.py bu fonksiyonların döndürdüğü metni st.html ile çizer.
Bütün kullanıcı/kod metni escape edilir, hiçbir şey çalıştırılmaz.
"""
from __future__ import annotations

from html import escape

SEVERITY_TR = {"critical": "Kritik", "high": "Yüksek", "medium": "Orta", "low": "Düşük", "info": "Bilgi"}
KIND_TR = {
    "Security": "Güvenlik açığı",
    "Code Smell": "Kod kokusu",
    "Performance": "Performans sorunu",
    "Reliability": "Olası hata",
    "Style": "Stil",
    "Redundancy": "Gereksiz kod",
    "AI Pattern": "YZ kalıbı",
    "Syntax": "Sözdizimi hatası",
}
VERDICT_TAG = {
    "onayla": ("v-ok", "LLM onayladı"),
    "yanlis_pozitif": ("v-elim", "LLM eledi"),
    "baglama_bagli": ("v-ctx", "Bağlama bağlı"),
}
STAT_ORDER = ("critical", "high", "medium", "low")


def _sev(value: str) -> str:
    return value if value in SEVERITY_TR else "info"


def header(finding: dict, verdict: str | None = None, path: str | None = None) -> str:
    """Kartın üst satırı: bot adı, konum, tür | önem etiketi ve varsa LLM kararı."""
    sev = _sev(finding.get("severity", "info"))
    kind = KIND_TR.get(finding.get("category", ""), finding.get("category", ""))
    where = f"{path}:" if path else "satır "
    tags = [f'<span class="qs-tag sev-{sev}">{escape(kind)} | {SEVERITY_TR[sev]}</span>',
            f'<span class="qs-tag">{escape(str(finding.get("rule", "")))}</span>']
    if finding.get("cwe"):
        tags.append(f'<span class="qs-tag">{escape(finding["cwe"])}</span>')
    if verdict in VERDICT_TAG:
        css, text = VERDICT_TAG[verdict]
        tags.append(f'<span class="qs-tag {css}">{text}</span>')
    return ('<div class="qs-rc-head"><span class="qs-avatar">QS</span><span class="qs-bot">Code Quality Studio</span>'
            f'<span class="qs-loc">{escape(where)}{int(finding.get("line", 0))}</span><span class="qs-spacer"></span>'
            f'{"".join(tags)}</div>'
            f'<div class="qs-rc-title">{escape(str(finding.get("message", "")))}</div>')


def snippet(code: str, line: int, end_line: int | None = None, context: int = 2) -> str:
    """Bulgunun bulunduğu satırları (ve etrafındaki birkaç satırı) numaralı olarak gösterir."""
    lines = code.splitlines()
    if not lines or line < 1:
        return ""
    end_line = max(line, min(end_line or line, line + 6))
    start, stop = max(1, line - context), min(len(lines), end_line + context)
    rows = []
    for number in range(start, stop + 1):
        hit = " hit" if line <= number <= end_line else ""
        rows.append(f'<div class="ln{hit}"><span class="n">{number}</span>{escape(lines[number - 1]) or " "}</div>')
    return f'<div class="qs-snippet">{"".join(rows)}</div>'


def suggestion(code: str, patch: dict) -> str:
    """Otomatik düzeltme önerisini satır bazında − / + farkı olarak gösterir."""
    start, end = int(patch["start"]), int(patch["end"])
    line_start = code.rfind("\n", 0, start) + 1
    line_end = code.find("\n", end)
    line_end = len(code) if line_end == -1 else line_end
    before = code[line_start:line_end]
    after = code[line_start:start] + patch["after"] + code[end:line_end]
    rows = "".join(f'<div class="ln {kind}"><span class="n">{mark}</span>{escape(text) or " "}</div>'
                   for kind, mark, text in (("del", "−", before), ("add", "+", after)))
    caution = f'<div class="qs-caution">⚠ {escape(patch["caution"])}</div>' if patch.get("caution") else ""
    return (f'<div class="qs-sec"><h5>Önerilen düzeltme · {escape(patch.get("description", ""))}</h5>'
            f'<div class="qs-snippet">{rows}</div>{caution}</div>')


def sections(finding: dict) -> str:
    """'Neden sorun?' ve 'Nasıl düzeltilir?' bölümleri."""
    return (f'<div class="qs-sec"><h5>Neden sorun?</h5><p>{escape(str(finding.get("why", "")))}</p></div>'
            f'<div class="qs-sec"><h5>Nasıl düzeltilir?</h5><p>{escape(str(finding.get("fix", "")))}</p></div>')


def card(code: str, finding: dict, verdict: str | None = None, patch: dict | None = None,
         path: str | None = None) -> str:
    """Tek bir bulgu için tam kart gövdesi (başlık, kod parçası, açıklama, varsa düzeltme önerisi)."""
    dim = " dim" if verdict == "yanlis_pozitif" else ""
    body = header(finding, verdict, path) + snippet(code, int(finding.get("line", 0)), finding.get("end_line"))
    body += sections(finding)
    if patch:
        body += suggestion(code, patch)
    return f'<div class="qs-rc{dim}">{body}</div>'


def patch_for(finding: dict, patches: list[dict]) -> dict | None:
    """Bulguyla aynı kural ve satıra ait ilk otomatik düzeltme önerisi."""
    return next((p for p in patches if p.get("rule") == finding.get("rule") and p.get("line") == finding.get("line")),
                None)


def stats(findings: list[dict], score) -> str:
    """Özet kutucukları: skor, toplam bulgu ve önem dağılımı."""
    counts = {s: sum(1 for f in findings if f.get("severity") == s) for s in STAT_ORDER}
    tiles = [f'<div class="qs-stat score"><div class="k">Kalite skoru</div><div class="v">{escape(str(score))}'
             '<small> / 100</small></div></div>',
             f'<div class="qs-stat"><div class="k">Toplam bulgu</div><div class="v">{len(findings)}</div></div>']
    tiles += [f'<div class="qs-stat {s}"><div class="k">{SEVERITY_TR[s]}</div><div class="v">{counts[s]}</div></div>'
              for s in STAT_ORDER]
    return f'<div class="qs-stats">{"".join(tiles)}</div>'
