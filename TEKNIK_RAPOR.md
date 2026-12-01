# Teknik Rapor — Code Quality Studio 2.0

> Bu rapor aracın mimarisini, ölçüm yöntemini, proje çapında hibrit optimizasyon akışını ve **nerede
> yetersiz kaldığını** anlatır. Tablolardaki sayılar `python -m unittest discover -s tests -t .` ve
> arayüzdeki **Proje ve Değerlendirme** sekmesiyle yeniden üretilebilir.

## 1. Amaç ve kapsam

Python kaynak kodunu **çalıştırmadan** (`ast` ile ayrıştırarak) analiz eden; bulguları güvenlik, performans,
code smell, stil, güvenilirlik, tekrar eden kod, sözdizimi ve olasılıksal "yapay zekâ üretimi göstergesi"
kategorilerinde raporlayan, isteğe bağlı LLM katmanı (**Anthropic Claude `claude-haiku-5-5`**, Gemini, Groq,
OpenRouter) ve izole dinamik doğrulama (Docker / kısıtlı yerel süreç) ile birleştiren hibrit bir kod kalitesi
inceleme aracı.

Temel yetenekler:
- Tek dosya hibrit inceleme (AST bulguları → LLM doğrulama/eleme + açıklama + düzeltme + test girdisi → dinamik ölçüm),
- **Çok dosyalı ZIP proje optimizasyonu:** dosyalar arası bağımlılık haritası, sözleşme (imza/metot/`__all__`)
  koruması, yaprak modülden köke sırayla LLM optimizasyonu, geri bildirim döngüsü ve optimize ZIP çıktısı,
- Proje testleriyle (`unittest`) Önce/Sonra regresyon ve hız doğrulaması,
- Muhafazakâr kural tabanlı otomatik yamalar, etki analizi, etiketli veri setlerinde istatistiksel karşılaştırma
  ve kural bazında precision/recall ölçümü.

Kapsam dışı (bilinçli): veri akışı/taint analizi, Python dışı diller, çok kiracılı düşmanca kod için microVM
düzeyinde donanım yalıtımı.

## 2. Mimari
quality_studio/
engine.py analyze(): parse -> 5 kural modülü -> noqa -> (ruff/bandit) -> metrik+skor
rules/ catalog.py (37 kural kaydı) + security/smell/performance/redundancy/ai_patterns
metrics.py tek karmaşıklık tanımı, yapı metrikleri, boyut duyarlı skor formülü
refactor.py kural tabanlı yama önerisi/uygulama (UTF-8 bayt->karakter ofset dönüşümü ile)
impact.py önce/sonra statik etki karşılaştırması
compare.py istatistiksel veri seti karşılaştırması (Mann-Whitney U, Cliff's delta, bootstrap, Fisher)
evaluation.py ground_truth.py üzerinde precision/recall + Wilson aralıkları
external.py isteğe bağlı ruff/bandit çapraz doğrulama
project_scan.py ZIP/dizin tarama (zip-slip, boyut, şifre kontrolleri, --external desteği)
project_graph.py çok dosyalı AST bağımlılık haritası, döngüler, sözleşme/imza doğrulama
project_hybrid.py bağımlılık sırasıyla proje optimizasyonu, proje çapı doğrulama, optimize ZIP üretimi
project_benchmark.py proje testlerini (unittest) Docker veya yerel modda Önce/Sonra çalıştırma
report.py text / JSON / SARIF 2.1.0 / HTML
benchmark.py fonksiyon ve Sınıf.metot için Docker izole (veya yerel yedek) süre/bellek/çıktı ölçümü
llm.py sağlayıcıdan bağımsız LLM katmanı (Claude/Gemini/Groq/OpenRouter), llm_api_key.txt, önbellek
hybrid.py tek çağrıda doğrulama/eleme/düzeltme/test girdisi + üç katmanın birleşik kararı
cli.py çıkış kodlu komut satırı
app.py tek Streamlit arayüzü (3 sekme: Hibrit İnceleme, Proje ve Değerlendirme, Katmanlar ve Sunum Rehberi)
Code
Her kural `Context.report()` üzerinden, katalogdaki varsayılan önem/güven/CWE ile bulgu üretir.
Eşikler `Config` içindedir (`--config dosya.json` ile değiştirilebilir); kurallar `--disable` ile kapatılır,
satır bazında `# noqa: KURAL` veya `# cqs: ignore[KURAL]` ile bastırılır.

## 3. Kural kataloğu (37 kural)

| ID | Kural | Kategori | Önem | Güven | CWE |
|---|---|---|---|---|---|
| SEC101 | Use of eval()/exec() | Security | high | high | CWE-95 |
| SEC102 | Unsafe deserialization | Security | high | high | CWE-502 |
| SEC103 | Subprocess with shell=True | Security | high | high | CWE-78 |
| SEC104 | Dynamically built SQL query | Security | high | medium | CWE-89 |
| SEC105 | Possible hardcoded credential | Security | high | medium | CWE-798 |
| SEC106 | Shell command execution | Security | high | medium | CWE-78 |
| SEC107 | Unsafe YAML loading | Security | high | high | CWE-502 |
| SEC108 | Weak hash function | Security | medium | medium | CWE-327 |
| SEC109 | TLS verification disabled | Security | high | high | CWE-295 |
| SEC110 | assert used in runtime code | Security | low | medium | CWE-703 |
| SEC111 | Insecure temporary file name | Security | medium | high | CWE-377 |
| CQ101 | Long function | Code Smell | medium | high | - |
| CQ102 | Too many parameters | Code Smell | low | high | - |
| CQ107 | High cyclomatic complexity | Code Smell | medium | high | - |
| CQ108 | Deeply nested control flow | Code Smell | low | high | - |
| CQ103 | Public function missing docstring | Style | low | high | - |
| CQ104 | Comparison to None with ==/!= | Style | low | high | - |
| CQ106 | Comparison to True/False with ==/!= | Style | low | high | - |
| CQ105 | Mutable default argument | Reliability | medium | high | CWE-665 |
| CQ201 | Bare except clause | Reliability | medium | high | CWE-396 |
| CQ202 | Silenced exception | Reliability | medium | high | CWE-390 |
| CQ203 | open() without with block | Reliability | medium | high | CWE-404 |
| PERF101 | Nested loops | Performance | low | low | - |
| PERF102 | count() called inside a loop | Performance | low | low | - |
| PERF103 | List rebuilt by concatenation inside a loop | Performance | medium | medium | - |
| RED001 | Unused import | Redundancy | low | high | - |
| RED002 | Unused local variable | Redundancy | low | high | - |
| RED003 | Duplicated code block | Redundancy | low | medium | - |
| RED004 | Duplicated function body | Redundancy | medium | medium | - |
| RED005 | Unreachable code | Redundancy | low | high | - |
| RED006 | Redundant pass statement | Redundancy | low | high | - |
| AIP001 | Temporary variable returned immediately | AI Pattern | info | low | - |
| AIP002 | Broad exception swallowed with a default | AI Pattern | info | low | - |
| AIP003 | Comments that restate the code | AI Pattern | info | low | - |
| AIP004 | Boilerplate docstring | AI Pattern | info | low | - |
| AIP005 | Overly verbose identifier | AI Pattern | info | low | - |
| SYN001 | Syntax error | Syntax | high | high | - |

## 4. Yöntem

**Karmaşıklık.** Tek tanım: fonksiyon kapsamındaki karar noktaları (`if`, üçlü ifade, `for`, `while`, `except`,
comprehension ve içindeki `if`, `and/or`, `match case`) + 1. Eşik 15'tir (`CQ107`).

**Skor.** `skor = 100 / (1 + yoğunluk/25)`, `yoğunluk = ağırlıklı_ceza × 100 / max(boş_olmayan_satır, 30)`;
ağırlıklar info 0, low 1, medium 2, high 5, critical 10. AI göstergeleri skora girmez. Skor bir **sezgiseldir**;
doğruluk veya güvenlik kanıtı değildir.

**AI-üretimi göstergeleri (AIP001–AIP005).** Hemen dönen geçici değişken, aşırı savunmacı `try/except`, kodu tekrar
eden yorumlar (≥3), şablon docstring, aşırı uzun isimler. Bunlar **zayıf, olasılıksal sinyallerdir**; yazarlığı
kanıtlamaz, önemleri `info`'dur.

**Çapraz doğrulama (hibrit statik hat).** `--external` ile ve kuruluysa `ruff` ile `bandit` metni okuyarak çalıştırılır
(tek dosya, klasör ve ZIP taramalarında desteklenir). Birim testlerde sahte çıktıyla sınanmıştır.

**Proje bağımlılık ve sözleşme motoru (`project_graph.py`, `project_hybrid.py`).**
- ZIP içindeki tüm modüllerin import grafiği, paket/`src/` çözümlemesi, göreli importlar (`.` / `..`), döngüsel
  bağımlılıklar ve yaprak modülden köke doğru optimizasyon sırası çıkarılır.
- `compare_contracts` genel fonksiyon/sınıf/metot (`__init__` dahil) imzalarını ve `__all__` dışa aktarımlarını
  korur; `verify_project_change` değişikliği tüm proje grafiğine karşı sınayarak kırılan referans, imza uyuşmazlığı
  veya yeni döngü oluşmasını engeller. Doğrulamadan geçemeyen aday geri bildirimle yeniden düzelttirilir; yine
  geçemezse orijinal dosya korunur.

**Yama güvenliği.** `refactor.py` AST bayt ofsetlerini UTF-8 karakter indeksine çevirir; çakışma ve bayat-kaynak
denetiminden geçirir.

## 5. Kural değerlendirmesi (ölçülebilir)

`quality_studio/ground_truth.py` içinde **143 elle etiketlenmiş kod parçası** vardır. Her parçada tetiklenmesi
gereken kuralların **tam kümesi** kodu okuyarak belirlenmiştir. Üç bilinen AST sınırı (`run = eval; run(x)`,
`getattr(os, "system")`, anahtarı değişkende tutan sözlük) bilerek pozitif bırakılmıştır.

| Ölçüt | Değer |
|---|---|
| Vaka sayısı | 143 |
| Pozitif etiket | 77 |
| TP / FP / FN | 74 / 0 / 3 |
| Precision | 1.0 (%95 Wilson: 0.951–1.0) |
| Recall | 0.961 (%95 Wilson: 0.892–0.987) |
| F1 | 0.98 |

Önceki sürüme eklenen/güncellenen kuralların vaka sonuçları (`evaluation.py` üzerinden yeniden üretildi):
- `CQ203` (`with` olmadan `open()`): Destek 1, TP 1, FP 0, FN 0, Precision 1.0, Recall 1.0
- `SEC105` (karşılaştırma dahil): Destek 9, TP 8, FP 0, FN 1, Precision 1.0, Recall 0.889
- `PERF101` (`len()-1` dahil): Destek 5, TP 5, FP 0, FN 0, Precision 1.0, Recall 1.0
- `RED002` (unpacking dahil): Destek 2, TP 2, FP 0, FN 0, Precision 1.0, Recall 1.0
- Kalan 33 kuralın tamamı (bilinen 1'er FN'li `SEC101` [0.667] ve `SEC106` [0.75] hariç) Precision 1.0 / Recall 1.0.

**Bu sayılar nasıl okunmalı.** Etiketler geliştirme ekibi tarafından yazılmış regresyon/akıl sağlığı testidir;
gerçek dünya kodunda dış geçerleme yerine geçmez.

## 6. İstatistiksel karşılaştırma (İnsan vs. YZ)

`compare.py` etiketli veri setlerinde (`label,code` veya `etiket,kod`) her örnek için kusur yoğunluğu ve
AI-gösterge yoğunluğunu ayrı hesaplar; **Mann-Whitney U**, **Cliff's delta**, **bootstrap %95 güven aralığı**,
**Bonferroni** ve sözdizimi hataları için **Fisher exact** testi uygular.

**Karşılaştırmalı değerlendirme (`data/human_vs_ai_dataset.csv`).**
Aynı 20 Python programlama görevi için hazırlanmış 20 `human` ve 20 `ai` örneği (toplam 40 örnek, 0 sözdizimi
hatası) üzerinde çalıştırılan `evaluate_dataset` çıktısı:

| Grup | Örnek | Boş Olmayan Satır | Toplam Bulgu | Ort. Kusur Yoğunluğu | Ort. YZ Göstergesi Yoğunluğu | Kategori Dağılımı |
|---|---|---|---|---|---|---|
| `human` | 20 | 77 | 9 | 12.583 | 0.000 | Style: 7, Reliability: 1, Security: 1 |
| `ai` | 20 | 159 | 75 | 10.061 | 41.279 | AI Pattern: 61, Security: 7, Performance: 3, Style: 3, Reliability: 1 |

* **Kusur yoğunluğu (`ai - human`):** Ortalama fark `-2.523` (%95 GA: `[-11.884, 5.998]`), Mann-Whitney `U = 220.0`,
  `p = 0.572567`, Cliff's delta `d = 0.1` (*önemsiz*). Toplam kusur yoğunluğu iki grupta benzer olsa da **kusur
  profili belirgin biçimde farklıdır**: `human` örneklerindeki bulgular ağırlıklı olarak `Style` (`CQ103` eksik
  docstring) kaynaklıyken, `ai` örneklerindeki bulgular **`Security` (7 vs 1) ve `Performance` (3 vs 0)**
  kategorilerinde yoğunlaşmıştır.
* **YZ göstergesi yoğunluğu (`ai - human`):** Ortalama fark `+41.279` (%95 GA: `[35.935, 46.621]`), `U = 400.0`,
  `p = 0.0`, Cliff's delta `d = 1.0` (*büyük*).

**Bilimsel dürüstlük notu:** `data/human_vs_ai_dataset.csv` aynı görevler için kontrollü hazırlanmış eşleştirilmiş bir
değerlendirme kümesidir; farklı yazarlar ve farklı LLM modellerinden bağımsız toplanmış büyük bir dış veri setiyle
tekrarlanmadan evrensel tespit iddiası yapılmaz. `data/example_dataset.csv` ise yalnızca format örneği olarak korunur.

## 7. Aracı kendi kodunda çalıştırma

`tests/test_self_and_safety.py`, tüm `quality_studio/**/*.py` ve `app.py` dosyalarında orta/yüksek/kritik bulgu
olmamasını (`offenders == []`) ve tek satırda birden fazla ifade bulunmamasını zorunlu kılar. Yeni eklenen
`project_graph.py`, `project_hybrid.py` ve `project_benchmark.py` modülleri `--fail-on low` düzeyinde dahi
**0 bulgu** ile geçer. Mevcut kod tabanında `benchmark.py` (2) ve `hybrid.py` (3) içinde geriye dönük uyumlu
imzalar nedeniyle 5 adet `low` öneminde `CQ102` (parametre sayısı) uyarısı dışında bulgu yoktur.

## 8. Hibrit ve dinamik doğrulama mimarisi

Zincir: **AST analiz eder → LLM doğrular/eler, açıklar ve düzeltir → AST/Sözleşme doğrular → Çalıştırma ölçer.**

- **Tek dosya hibrit inceleme (`hybrid.py`):** Varsayılan sağlayıcı **Anthropic Claude (`claude-haiku-5-5`)**,
  anahtar `llm_api_key.txt` / ortam değişkeni / arayüzden okunur. Tek çağrıda doğrulama/eleme, ek sorun önerisi,
  düzeltilmiş kod ve test girdileri alınır; eleme kararı gerekçesizse (25/60 karakter eşiği) atılır, elenen bulgu
  silinmez. Sıfır toleransla yeni bulgu doğuran veya imzayı/sınıf metodunu bozan düzeltme reddedilir.
- **Çok dosyalı proje optimizasyonu (`project_hybrid.py`):** Yaprak modüllerden köke sırayla çalışır; her dosya
  komşularının imzalarıyla birlikte LLM'e verilir, `verify_project_change` ile doğrulanır, gerekirse geri bildirim
  döngüsüyle düzeltilir ve orijinal ZIP'teki Python dışı varlıkları da koruyarak optimize ZIP üretir.
- **Dinamik ölçüm (`benchmark.py` & `project_benchmark.py`):** Üst düzey fonksiyonların yanı sıra `Sınıf.metot`
  hedeflerini (her çağrıda taze `cls()` örneğiyle) ve çok dosyalı projelerdeki `unittest` test takımlarını (`-B`
  ile salt-okunur Docker veya Windows-uyumlu yerel süreçte) Önce/Sonra çalıştırarak regresyonları yakalar.

## 9. Tehdit modeli

Statik analiz edilen kod **hiçbir zaman içe aktarılmaz veya çalıştırılmaz**. ZIP'te zip-slip (`..`, mutlak yol),
şifreli üye, boyut ve dosya sayısı sınırları denetlenir. API anahtarı yalnızca HTTP başlığında gönderilir, önbelleğe
ve raporlara yazılmaz, `llm_api_key.txt` `.gitignore` ile korunur. Dinamik doğrulamada Docker modu (`--network none`,
`--read-only`, `--cap-drop ALL`, root dışı kullanıcı, 256 MB / 1 CPU / 64 PID) önerilir; yerel yedek mod yalıtım
sağlamaz ve yalnızca güvenilir kodlar için açık kullanıcı onayıyla çalışır.

## 10. Bilinen sınırlamalar ve sonraki adımlar

- Veri akışı/taint analizi yoktur; dinamik öznitelik veya dolaylı değişken akışları kaçabilir.
- Kural değerlendirmesi (143 vaka) ve karşılaştırma veri seti (40 örnek) kontrollü hazırlanmıştır; bağımsız gerçek
  depo verisiyle dış geçerleme faydalı olacaktır.
- `ruff`/`bandit` bağdaştırıcıları testlerde sahte çıktıyla sınanmıştır; gerçek kurulumla ayrıca denenmelidir.
- Docker modu kurulum ve komut bayrakları açısından doğrulanmıştır; Windows'ta Docker Desktop kapalıyken
  testlerde yerel mod kullanılmıştır.