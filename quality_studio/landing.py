"""Ana sayfa (tanıtım) bölümleri için HTML parçaları.

Streamlit'ten bağımsızdır; app.py bu metinleri st.html ile çizer. Sayılar (kural sayısı, değerlendirme
sonuçları) sabit yazılmaz, her açılışta koddan hesaplanır; böylece sayfa projeyle birlikte güncel kalır.
"""
from __future__ import annotations

from html import escape

from . import reviewcard
from .engine import analyze
from .evaluation import evaluate
from .ground_truth import CASES
from .rules import RULES

# Ana sayfadaki canlı örnek: aracın ne yaptığını ilk ekranda gösteren küçük, hatalı bir fonksiyon.
HERO_CODE = '''def find_user(db, uid):
    query = "SELECT * FROM users WHERE id=" + uid
    return db.execute(query)
'''

# Proje tanımındaki altı sorun sınıfı (Engineering Design II, Proje 06) ve araçtaki karşılıkları.
ISSUE_CLASSES = [
    ("YZ üretim kalıpları", ("AI Pattern",),
     "Gereksiz ara değişken, aşırı açıklayıcı isimler, kodu tekrar eden yorumlar."),
    ("Kod kokuları ve gereksiz kod", ("Code Smell", "Redundancy"),
     "Uzun ve karmaşık fonksiyonlar, kopya bloklar, kullanılmayan değişken ve importlar, ulaşılamayan kod."),
    ("Güvenlik açıkları", ("Security",), "SQL enjeksiyonu, eval, gömülü parola, zaman aşımsız istek (CWE eşlemeli)."),
    ("Performans sorunları", ("Performance",),
     "İç içe döngüler, döngü içinde tekrar derlenen ifade veya açılan dosya."),
    ("Bakım ve güvenilirlik", ("Reliability",), "Yutulan hatalar, çıplak except, değişebilir varsayılan argüman."),
    ("Stil tutarsızlıkları", ("Style",), "None/True ile == karşılaştırma, eksik docstring, çok uzun satır."),
]

STEPS = [
    ("Kodu ekle", "Python dosyası yükle, kodu yapıştır ya da projeyi ZIP olarak ver."),
    ("Statik analiz", "AST kuralları sorunları bulur; ruff ve bandit varsa sonuçlar çapraz doğrulanır."),
    ("LLM doğrulaması", "İsteğe bağlı model her bulguyu onaylar ya da eler ve açıklamayı netleştirir."),
    ("Düzelt ve ölç", "Önerilen yamayı uygula; skor farkı ve gerekirse çalıştırma süresi ölçülür."),
]


def hero_example() -> tuple[str, dict]:
    """Canlı örnek kod ve motorun onda bulduğu en önemli bulgu (gerçek analiz sonucu)."""
    findings = [f.to_dict() for f in analyze(HERO_CODE).findings]
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}
    findings.sort(key=lambda f: (order.get(f.get("severity"), 5), f.get("line", 0)))
    return HERO_CODE, findings[0]


def hero_text() -> str:
    """Sol sütun: başlık ve açıklama (butonlar app.py'de bunun altına eklenir)."""
    return ('<div class="lp-hero-text">'
            '<div class="lp-eyebrow">YZ destekli kod kalite incelemesi</div>'
            '<h1>Kod incelemesi,<br><span>zahmetsiz.</span></h1>'
            '<p>Python kodundaki güvenlik açıklarını, kod kokularını ve YZ üretim kalıplarını bulur. '
            'Her bulgu için <b>neden sorun olduğunu</b> ve <b>nasıl düzeltileceğini</b> açıklar.</p>'
            '</div>')


def hero_visual(code: str, finding: dict) -> str:
    """Sağ sütun: mavi zemin üzerinde, motorun gerçekten ürettiği bir inceleme kartı."""
    return ('<div class="lp-hero-visual"><div class="lp-blob"></div>'
            '<div class="lp-window"><div class="lp-window-bar"><i></i><i></i><i></i>'
            '<span>find_user.py</span></div>'
            f'{reviewcard.card(code, finding)}</div></div>')


def metrics() -> list[tuple[str, str]]:
    """Güven şeridi: koddan hesaplanan gerçek sayılar."""
    report = evaluate()
    micro = report["micro"]
    categories = {meta.category for meta in RULES.values()} - {"Syntax"}
    return [
        (str(len(RULES)), "statik kural"),
        (str(len(categories)), "sorun kategorisi"),
        (str(len(CASES)), "etiketli test vakası"),
        (f"%{round(micro['precision'] * 100)}", "kesinlik (precision)"),
        (f"%{round(micro['recall'] * 100)}", "duyarlılık (recall)"),
    ]


def metric_strip(items: list[tuple[str, str]]) -> str:
    """Sayılar şeridinin HTML'i."""
    cells = "".join(f'<div class="lp-metric"><b>{escape(v)}</b><span>{escape(k)}</span></div>' for v, k in items)
    return ('<section class="lp-strip"><div class="lp-strip-title">Kural değerlendirme setinde ölçülen sonuçlar'
            f'</div><div class="lp-metrics">{cells}</div></section>')


def steps() -> str:
    """Dört adımlı "Nasıl çalışır" bölümü."""
    cards = "".join(f'<div class="lp-step"><div class="lp-step-n">{i}</div><h4>{escape(t)}</h4><p>{escape(d)}</p></div>'
                    for i, (t, d) in enumerate(STEPS, start=1))
    return ('<section class="lp-section"><div class="lp-eyebrow">Nasıl çalışır</div>'
            '<h2>Dört adımda açıklamalı inceleme</h2>'
            f'<div class="lp-steps">{cards}</div></section>')


def issue_classes() -> str:
    """Altı sorun sınıfı kartları; her kartta o sınıftaki kural sayısı."""
    counts: dict[str, int] = {}
    for meta in RULES.values():
        counts[meta.category] = counts.get(meta.category, 0) + 1
    cards = "".join(
        f'<div class="lp-class"><div class="lp-class-head"><h4>{escape(title)}</h4>'
        f'<span>{sum(counts.get(c, 0) for c in cats)} kural</span></div><p>{escape(text)}</p></div>'
        for title, cats, text in ISSUE_CLASSES)
    return ('<section class="lp-section lp-soft"><div class="lp-eyebrow">Ne bulur</div>'
            '<h2>Altı sorun sınıfı, ayrı ayrı sınıflandırılır</h2>'
            f'<div class="lp-classes">{cards}</div></section>')


def history_teaser() -> str:
    """Projeye özgü özellik: Git geçmişi kalite zaman çizelgesi."""
    bars = "".join(f'<i style="height:{h}%" class="{c}"></i>' for h, c in
                   [(30, ""), (42, ""), (38, ""), (70, "bad"), (64, ""), (52, ""), (44, "good"), (36, "good")])
    return ('<section class="lp-feature"><div class="lp-feature-text">'
            '<div class="lp-eyebrow">Kalite geçmişi</div>'
            '<h2>Kalite ne zaman bozuldu?</h2>'
            '<p>Bir deponun commit\'lerini tek tek tarar. Kalite skorunun ve YZ benzerlik indeksinin zaman içindeki '
            'değişimini çizer; her commit\'in <b>hangi sorunu getirdiğini</b> ve <b>hangisini düzelttiğini</b> '
            'satır kaymalarından etkilenmeden eşleştirir.</p></div>'
            f'<div class="lp-feature-visual"><div class="lp-bars">{bars}</div>'
            '<div class="lp-bars-caption"><span class="bad">● sorun getiren commit</span>'
            '<span class="good">● düzelten commit</span></div></div></section>')


def closing() -> str:
    """Sayfa sonundaki çağrı bölümü."""
    return ('<section class="lp-cta"><h2>Kodunu şimdi incele</h2>'
            '<p>API anahtarı gerekmez: statik analiz yerelde çalışır. LLM katmanı isteğe bağlıdır.</p></section>')
