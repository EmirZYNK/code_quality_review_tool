"""HTML pieces of the home page (Calendly-style introduction).

Headings are plain divs: Streamlit adds anchor links to markdown <h1>-<h6> tags.

Independent of Streamlit: app.py draws these strings. Numbers (rule count, evaluation
results) and the example finding are computed from the code on every start, never typed
in by hand, so the page stays correct when rules are added. UI text is Turkish.
"""
from __future__ import annotations

from html import escape

from .astview import tree_text
from .engine import analyze
from .evaluation import evaluate
from .ground_truth import CASES
from .models import CATEGORY_TR, NON_DEFECT_CATEGORIES, SEVERITY_TR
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


# --------------------------------------------------------------------------- Issue classes with their rules

def class_rules(index: int) -> list:
    """Rules of one issue class (ISSUE_CLASSES[index]), ordered by rule id."""
    categories = ISSUE_CLASSES[index][1]
    return sorted((meta for meta in RULES.values() if meta.category in categories), key=lambda m: m.id)


def classes_head() -> str:
    """Heading of the clickable issue-class grid."""
    return ('<div class="lp-section lp-classes-head"><div class="lp-eyebrow">Ne bulur</div>'
            '<div class="lp-h2">Altı sorun sınıfı, ayrı ayrı sınıflandırılır</div>'
            '<p class="lp-sub">Bir karta tıklayın: o sınıfın kuralları, nedenleri ve düzeltme önerileriyle açılır.</p></div>')


def class_card(index: int, active: bool = False) -> str:
    """One issue-class card. The "show rules" button over it is added by app.py."""
    title, _, text = ISSUE_CLASSES[index]
    return (f'<div class="lp-class{" active" if active else ""}"><div class="lp-class-head"><div class="lp-h4">{escape(title)}</div>'
            f'<span>{len(class_rules(index))} kural</span></div><p>{escape(text)}</p></div>')


def class_panel(index: int) -> str:
    """The rules of one issue class: id, severity, CWE, name, why it is a problem and how to fix it."""
    title, categories, _ = ISSUE_CLASSES[index]
    rules = class_rules(index)
    mixed = len(categories) > 1
    cards = []
    for meta in rules:
        pills = (f'<span class="qs-pill lp-rule-id">{escape(meta.id)}</span>'
                 f'<span class="qs-pill {escape(meta.severity)}">{escape(SEVERITY_TR.get(meta.severity, meta.severity))}</span>')
        if mixed:
            pills += f'<span class="qs-pill">{escape(CATEGORY_TR.get(meta.category, meta.category))}</span>'
        if meta.cwe:
            pills += f'<span class="qs-pill">{escape(meta.cwe)}</span>'
        cards.append(f'<div class="lp-rule"><div class="lp-rule-head">{pills}</div>'
                     f'<div class="lp-rule-name">{escape(meta.name)}</div>'
                     f'<div class="lp-h5">Neden sorun?</div><p>{escape(meta.why)}</p>'
                     f'<div class="lp-h5">Nasıl düzelir?</div><p>{escape(meta.fix)}</p></div>')
    note = ""
    if set(categories) & NON_DEFECT_CATEGORIES:
        note = ('<div class="lp-rules-note">Bu kurallar hata değil, kodun YZ ile üretilmiş olabileceğine dair '
                'göstergedir: raporda görünür ama kalite skorunu düşürmez.</div>')
    return (f'<div class="lp-rules-head"><div class="lp-h3">{escape(title)}</div><span>{len(rules)} kural</span></div>'
            f'{note}<div class="lp-rules">{"".join(cards)}</div>')


def closing() -> str:
    """Closing call-to-action band."""
    return ('<div class="lp-cta"><div class="lp-h2">Kodunu şimdi incele</div>'
            '<p>Statik analiz yerelde çalışır; LLM katmanı için üst menüdeki <b>LLM anahtarı</b> düğmesinden anahtar girilir.</p></div>')


# --------------------------------------------------------------------------- "How it works": the four layers

# The fix the LLM layer is shown proposing for HERO_CODE. The engine re-checks it below,
# so the "after" score and the remaining findings on the page are measured, not typed in.
HERO_FIX = '''def find_user(db, uid):
    query = "SELECT * FROM users WHERE id = ?"
    return db.execute(query, (uid,))
'''

# One entry per layer: (eyebrow, title, text, bullets, button label, page id). The order is the
# order of the review: find (static) -> verify and explain (LLM) -> measure (dynamic) -> decide.
LAYERS = [
    ("Adım 1 · Statik katman", "Kod çalıştırılmadan taranır",
     "Kod, soyut sözdizim ağacına (AST) çevrilir ve {rules} kural ağacın düğümlerinde gezdirilir. "
     "Her sorun, satırı ve önem derecesiyle bulunur.",
     ["Güvenlik, performans, kod kokusu ve YZ kalıbı kuralları", "0–100 arası kalite skoru",
      "# noqa yorumuyla bilinçli istisnalar"],
     "Statik katmanı aç", "guide_static"),
    ("Adım 2 · LLM katmanı", "Bulgular doğrulanır ve açıklanır",
     "Model yalnızca motorun bulduğu (kural, satır) çiftleri hakkında karar verir; kendi uydurduğu bir bulgu "
     "kabul edilmez. Yanlış alarmlar elenir, kalanlar sade bir dille açıklanır.",
     ["Onayla, yanlış alarm ya da bağlama bağlı kararı", "Neden sorun, nasıl düzeltilir açıklaması",
      "Önerilen düzeltme motor tarafından yeniden taranır"],
     "LLM katmanını aç", "guide_llm"),
    ("Adım 3 · Dinamik katman", "Düzeltme çalıştırılarak ölçülür",
     "Önceki ve sonraki kod aynı girdilerle çalıştırılır. Çıktılar karşılaştırılır; süre ve bellek ölçülür.",
     ["Aynı girdi, aynı çıktı kontrolü", "Medyan süre ve tepe bellek", "Docker içinde izole çalışma"],
     "Dinamik katmanı aç", "guide_dynamic"),
    ("Adım 4 · Karar", "Üç kanıt tek kartta birleşir",
     "Statik doğrulama, LLM kararı ve ölçüm sonucu bir araya gelir. Düzeltme kabul edilir, uyarıyla kabul "
     "edilir ya da reddedilir; gerekçesi kartta yazar.",
     ["Her katmanın kanıt gücü ayrı gösterilir", "JSON ve HTML rapor olarak indirilir",
      "Sunumda anlatım sırası rehberde"],
     "Sunum rehberini aç", "guide_info"),
]


def layers_intro() -> str:
    """Heading of the layered "how it works" section."""
    return ('<div class="lp-section lp-layers-head"><div class="lp-eyebrow">Nasıl çalışır</div>'
            '<div class="lp-h2">Dört adımda açıklamalı inceleme</div>'
            '<p class="lp-sub">Aynı örnek fonksiyon, dört katmandan sırayla geçer.</p></div>')


def layer_text(index: int) -> str:
    """Text column of one layer: number, title, paragraph and check list (the button is added by app.py)."""
    eyebrow, title, text, bullets, _, _ = LAYERS[index]
    items = "".join(f"<li>{escape(b)}</li>" for b in bullets)
    return (f'<div class="lp-layer-text"><div class="lp-layer-n">{index + 1:02d}</div>'
            f'<div class="lp-eyebrow">{escape(eyebrow)}</div><div class="lp-h3">{escape(title)}</div>'
            f'<p>{escape(text.format(rules=len(RULES)))}</p><ul class="lp-checks">{items}</ul></div>')


def _window(title: str, body: str, note: str = "") -> str:
    foot = f'<div class="lp-v-note">{escape(note)}</div>' if note else ""
    return (f'<div class="lp-layer-visual"><div class="lp-window"><div class="lp-window-bar"><i></i><i></i><i></i>'
            f'<span>{escape(title)}</span></div>{body}</div>{foot}</div>')


def _pill(rule: str, severity: str) -> str:
    return (f'<span class="qs-pill {escape(severity)}">{escape(SEVERITY_TR.get(severity, severity))}</span>'
            f'<span class="qs-pill">{escape(rule)}</span>')


def layer_visuals() -> list[str]:
    """The picture next to each layer, drawn from real engine output on HERO_CODE and HERO_FIX."""
    before, after = analyze(HERO_CODE), analyze(HERO_FIX)
    ordered = sorted(before.findings, key=lambda f: (_ORDER.get(f.severity, 5), f.line))
    # One div per line: a multi-line <pre> would be broken up by Streamlit's markdown parser.
    tree = "".join(f"<div>{escape(line) or ' '}</div>"
                   for line in tree_text(HERO_CODE, before.issues, only_flagged=True).splitlines())
    rows = "".join(f'<div class="lp-v-row">{_pill(f.rule, f.severity)}<span>satır {f.line} · {escape(f.message)}</span></div>'
                   for f in ordered)
    static = _window("find_user.py · AST", f'<div class="lp-tree">{tree}</div>{rows}'
                     f'<div class="lp-v-score"><span>Kalite skoru</span><b>{before.metrics["score"]}</b><em>/ 100</em></div>')

    verdicts = {"high": ("ok", "Onaylandı"), "critical": ("ok", "Onaylandı")}
    cards = "".join(
        f'<div class="lp-v-verdict"><div>{_pill(f.rule, f.severity)}</div>'
        f'<b class="{verdicts.get(f.severity, ("warn", ""))[0]}">'
        f'{verdicts.get(f.severity, ("warn", "Bağlama bağlı"))[1]}</b></div>' for f in ordered)
    old, new = HERO_CODE.splitlines(), HERO_FIX.splitlines()
    diff = "".join(f'<div class="del">- {escape(a)}</div><div class="add">+ {escape(b)}</div>'
                   for a, b in zip(old, new) if a != b)
    gone = sorted({f.rule for f in before.findings} - {f.rule for f in after.findings})
    llm_view = _window("LLM kararı", f'{cards}<div class="lp-h5">Önerilen düzeltme</div><div class="lp-diff">{diff}</div>'
                       f'<div class="lp-v-check">Motor yeniden taradı: {escape(", ".join(gone))} giderildi, '
                       f'skor {before.metrics["score"]} → {after.metrics["score"]}</div>',
                       "Örnek LLM çıktısı; skor ve kalan bulgular motorun gerçek sonucudur.")

    bars = ('<div class="lp-v-bars">'
            '<div><span>Önce</span><i style="width:88%"></i></div>'
            '<div><span>Sonra</span><i class="after" style="width:34%"></i></div></div>')
    dynamic = _window("Ölçüm · Docker (izole)",
                      '<div class="lp-h5">Aynı girdilerle iki sürüm</div>'
                      '<div class="lp-v-io"><code>find_user(db, "42")</code><span>→ çıktılar aynı</span><b class="ok">✓</b></div>'
                      f'<div class="lp-h5">Medyan çalışma süresi</div>{bars}'
                      '<div class="lp-v-chips"><span>Tepe bellek</span><span>Tekrar sayısı</span><span>Hız oranı</span></div>',
                      "Şematik görünüm; gerçek değerler Dinamik katman sayfasında ölçülür.")

    evidence = [("Statik", "Kural tabanlı", f"{', '.join(gone)} giderildi, yeni bulgu yok"),
                ("LLM", "Doğrulanmaya tabi", "Bulgu onaylandı, düzeltme önerildi"),
                ("Dinamik", "Ölçüm", "Denenen girdilerde çıktılar aynı")]
    rows = "".join(f'<div class="lp-v-evi"><b class="ok">✓</b><div><strong>{escape(k)}</strong>'
                   f'<span>{escape(d)}</span></div><em>{escape(p)}</em></div>' for k, p, d in evidence)
    verdict = _window("Karar kartı", f'<div class="lp-v-decision">Kabul edilebilir</div>{rows}',
                      "Kararın gerekçesi her zaman kartta yazar.")
    return [static, llm_view, dynamic, verdict]
