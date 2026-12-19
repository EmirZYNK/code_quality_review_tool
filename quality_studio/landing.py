"""HTML pieces of the home page (Calendly-style introduction).

Headings are plain divs: Streamlit adds anchor links to markdown <h1>-<h6> tags.

Independent of Streamlit: app.py draws these strings. Numbers (rule count, evaluation
results) and the example finding are computed from the code on every start, never typed
in by hand, so the page stays correct when rules are added. UI text is Turkish.
"""
from __future__ import annotations

from html import escape

from .engine import analyze
from .evaluation import evaluate
from .ground_truth import CASES
from .models import SEVERITY_TR
from .rules import RULES

# A small, flawed function: the first screen shows what the tool does on real output.
HERO_CODE = '''def find_user(db, uid):
    query = "SELECT * FROM users WHERE id=" + uid
    return db.execute(query)
'''

# The six issue classes of the project brief and the rule categories behind them.
ISSUE_CLASSES = [
    ("YZ üretim kalıpları", ("AI Pattern",),
     "Gereksiz ara değişken, aşırı açıklayıcı isimler, kodu tekrar eden yorumlar."),
    ("Kod kokuları ve gereksiz kod", ("Code Smell", "Redundancy"),
     "Uzun ve karmaşık fonksiyonlar, kopya bloklar, kullanılmayan importlar, ölü kod."),
    ("Güvenlik açıkları", ("Security",), "SQL enjeksiyonu, eval, gömülü parola, güvensiz ayarlar (CWE eşlemeli)."),
    ("Performans sorunları", ("Performance",), "İç içe döngüler, döngüde tekrarlanan pahalı işlemler."),
    ("Bakım ve güvenilirlik", ("Reliability",), "Yutulan hatalar, çıplak except, değişebilir varsayılan argüman."),
    ("Stil tutarsızlıkları", ("Style",), "None/True ile == karşılaştırma, eksik docstring."),
]

STEPS = [
    ("Kodu ekle", "Python dosyası yükle, kodu yapıştır ya da projeyi ZIP olarak ver."),
    ("Statik analiz", "AST kuralları sorunları bulur; ruff ve bandit varsa sonuçlar çapraz doğrulanır."),
    ("LLM doğrulaması", "Model her bulguyu onaylar ya da eler, açıklamayı netleştirir."),
    ("Düzelt ve ölç", "Önerilen yama uygulanır; önce/sonra skoru ve çalışma süresi karşılaştırılır."),
]

_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


def hero_finding() -> dict:
    """The most severe finding the engine reports on HERO_CODE."""
    findings = sorted(analyze(HERO_CODE).findings, key=lambda f: (_ORDER.get(f.severity, 5), f.line))
    return findings[0].to_dict()


def hero_text() -> str:
    """Left column: headline and one-paragraph pitch (buttons are added by app.py)."""
    return ('<div class="lp-hero-text"><div class="lp-eyebrow">YZ destekli kod kalite incelemesi</div>'
            '<div class="lp-h1">Kod incelemesi,<br><span>zahmetsiz.</span></div>'
            '<p>Python kodundaki güvenlik açıklarını, kod kokularını ve YZ üretim kalıplarını bulur. '
            'Her bulgu için <b>neden sorun olduğunu</b> ve <b>nasıl düzeltileceğini</b> açıklar.</p></div>')


def _snippet(code: str, hit_line: int) -> str:
    rows = "".join(f'<div class="ln{" hit" if n == hit_line else ""}"><span class="n">{n}</span>'
                   f'<span>{escape(text) or " "}</span></div>'
                   for n, text in enumerate(code.splitlines(), start=1))
    return f'<div class="lp-snippet">{rows}</div>'


def hero_visual(finding: dict) -> str:
    """Right column: a real review card on a blue background, styled like an editor window."""
    sev = finding["severity"]
    return ('<div class="lp-hero-visual"><div class="lp-blob"></div><div class="lp-window">'
            '<div class="lp-window-bar"><i></i><i></i><i></i><span>find_user.py</span></div>'
            f'<div class="lp-find-head"><span class="qs-pill {escape(sev)}">{escape(SEVERITY_TR.get(sev, sev))}</span>'
            f'<span class="qs-pill">{escape(finding["rule"])}</span>'
            f'<span class="qs-pill">satır {finding["line"]}</span></div>'
            f'<div class="lp-find-title">{escape(finding["message"])}</div>'
            f'{_snippet(HERO_CODE, finding["line"])}'
            f'<div class="lp-sec"><div class="lp-h5">Neden sorun?</div><p>{escape(finding["why"])}</p></div>'
            f'<div class="lp-sec"><div class="lp-h5">Nasıl düzeltilir?</div><p>{escape(finding["fix"])}</p></div>'
            '</div></div>')


def metrics() -> list[tuple[str, str]]:
    """Trust strip: real numbers computed from the rules and the ground-truth set."""
    micro = evaluate()["micro"]
    categories = {meta.category for meta in RULES.values()} - {"Syntax"}
    return [(str(len(RULES)), "statik kural"), (str(len(categories)), "sorun kategorisi"),
            (str(len(CASES)), "etiketli test vakası"), (f"%{round(micro['precision'] * 100)}", "kesinlik (precision)"),
            (f"%{round(micro['recall'] * 100)}", "duyarlılık (recall)")]


def metric_strip(items: list[tuple[str, str]]) -> str:
    """HTML of the numbers strip."""
    cells = "".join(f'<div class="lp-metric"><b>{escape(v)}</b><span>{escape(k)}</span></div>' for v, k in items)
    return ('<div class="lp-strip"><div class="lp-strip-title">Kural değerlendirme setinde ölçülen sonuçlar</div>'
            f'<div class="lp-metrics">{cells}</div></div>')


def steps() -> str:
    """The four-step "how it works" section."""
    cards = "".join(f'<div class="lp-step"><div class="lp-step-n">{i}</div><div class="lp-h4">{escape(t)}</div><p>{escape(d)}</p></div>'
                    for i, (t, d) in enumerate(STEPS, start=1))
    return ('<div class="lp-section"><div class="lp-eyebrow">Nasıl çalışır</div>'
            f'<div class="lp-h2">Dört adımda açıklamalı inceleme</div><div class="lp-steps">{cards}</div></div>')


def issue_classes() -> str:
    """The six issue classes, each with the number of rules behind it."""
    counts: dict[str, int] = {}
    for meta in RULES.values():
        counts[meta.category] = counts.get(meta.category, 0) + 1
    cards = "".join(
        f'<div class="lp-class"><div class="lp-class-head"><div class="lp-h4">{escape(title)}</div>'
        f'<span>{sum(counts.get(c, 0) for c in cats)} kural</span></div><p>{escape(text)}</p></div>'
        for title, cats, text in ISSUE_CLASSES)
    return ('<div class="lp-section lp-soft"><div class="lp-eyebrow">Ne bulur</div>'
            f'<div class="lp-h2">Altı sorun sınıfı, ayrı ayrı sınıflandırılır</div><div class="lp-classes">{cards}</div></div>')


def closing() -> str:
    """Closing call-to-action band."""
    return ('<div class="lp-cta"><div class="lp-h2">Kodunu şimdi incele</div>'
            '<p>Statik analiz yerelde çalışır; LLM katmanı için sağ panelden anahtar girilir.</p></div>')
