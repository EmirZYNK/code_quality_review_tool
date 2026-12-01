# Code Quality Studio 2.0

Python kaynak kodunu **çalıştırmadan** (AST ile) analiz eden; güvenlik, performans, kod kokusu, stil,
güvenilirlik, tekrar eden kod ve olasılıksal "yapay zekâ üretimi göstergelerini" raporlayan, **Anthropic Claude
(`claude-haiku-5-5`)** ve izole dinamik çalıştırma (**Docker** / yerel yedek) ile birleştiren hibrit kod kalitesi
inceleme ve proje optimizasyon aracı.

> LLM katmanı **isteğe bağlıdır**: API anahtarı girilmezse araç statik/dinamik katmanlarla çalışır.
> Anahtar kullanmak için proje köküne `llm_api_key.txt` dosyası koyup içine API anahtarınızı yapıştırabilirsiniz
> (`.gitignore` ile korunur) ya da arayüzden/ortam değişkeninden verebilirsiniz.
> Skor ve YZ göstergeleri sezgiseldir; doğruluk, güvenlik veya yazarlık kanıtı değildir.

## Kurulum ve çalıştırma

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
(Anaconda ile kurulum ve çalıştırma adımları için calistir.txt dosyasına bakın.)
Sekmeler
Sekme	Ne gösterir
Hibrit İnceleme	Tek dosyada beş adımlı akış: 1) Statik analiz (37 kural, işaretli kod) → 2) LLM doğrulama/eleme ve açıklama (onayla / yanlış pozitif / bağlama bağlı + gerekçe, AST'nin kaçırdığı öneriler) → 3) Önce | Sonra (imza/sözleşme ve sıfır tolerans doğrulaması) → 4) Dinamik analiz (fonksiyon ve Sınıf.metot ölçümü) → 5) Karar kartı (geri bildirimle düzeltme ve JSON raporu)
Proje ve Değerlendirme	Proje (ZIP): statik tarama, bağımlılık ve döngü haritası, kırık referans tespiti, tüm projeyi ilişkileri bozmadan Claude ile optimize etme, proje unittest testleriyle regresyon doğrulama ve optimize .zip indirme. İnsan vs YZ: istatistiksel karşılaştırma. Kural Değerlendirmesi: 143 vakada precision/recall
Katmanlar ve Sunum Rehberi	Statik / Dinamik / LLM katmanlarının anlatımı, AST ağacı görünümü, elle dinamik ölçüm, sunum rehberi
Hibrit ve Proje Çapında Güvence Zinciri
AST Bulur (37 kural): Kod çalıştırılmadan analiz edilir; proje taramasında tüm dosyaların import grafiği,
parametre imzaları, sınıf metotları ve __all__ sözleşmeleri çıkarılır.
LLM Doğrular & Optimize Eder: Varsayılan olarak claude-haiku-5-5 kullanılır. Proje optimizasyonunda dosyalar
yaprak modüllerden köke doğru sırayla ve komşu dosya imzalarıyla birlikte gönderilir.
Sözleşme & Sıfır Tolerans Doğrulaması: İmza/metot kıran, başka dosyadaki import/çağrıyı bozan, yeni döngü
ekleyen veya yeni bulgu doğuran adaylar reddedilir ve geri bildirimle yeniden düzelttirilir; yine geçemezse
orijinal dosya korunur.
Dinamik Doğrulama: Tek dosyada dönüş/stdout/stderr/yerinde değişim ve hız/bellek; ZIP projelerinde varsa
unittest test takımı Önce/Sonra çalıştırılarak regresyon denetlenir.
Testler
Bash
python -m unittest discover -s tests -t .
python -m quality_studio quality_studio app.py --fail-on medium
Toplam 263 birim ve duman testi geçer (tests/test_self_and_safety.py dahil).
Klasörler
Yol	İçerik
quality_studio/	motor, 37 kural, metrikler, yama, rapor, istatistik, benchmark, proje grafiği/hibrit/benchmark, LLM katmanı, CLI
app.py	tek Streamlit arayüzü
tests/	263 birim, regresyon ve arayüz duman testi
data/human_vs_ai_dataset.csv	20 görev × 2 (20 human + 20 ai) karşılaştırmalı Python veri seti
data/example_dataset.csv	minimal CSV format örneği (10 + 10)
docs/TEKNIK_RAPOR.md	mimari, yöntem, ölçümler ve sınırlamalar
Code
---

### 3) `CHANGELOG.md` (En üstüne eklenecek yeni bölüm)

```markdown
## 2.1.0 — Çok dosyalı proje optimizasyonu, Claude Haiku 5.5 ve proje test doğrulaması

### Added
- **Anthropic Claude (`claude-haiku-5-5`) ve `llm_api_key.txt` desteği (`llm.py`, `.gitignore`):**
  Varsayılan LLM sağlayıcısı Anthropic Claude Messages API oldu; proje kökündeki `llm_api_key.txt`
  dosyasından otomatik anahtar okuma, `Settings.key_source()`, HTTP `529` yeniden deneme ve
  `refusal` yönetimi eklendi.
- **Proje Bağımlılık ve Sözleşme Motoru (`project_graph.py`):**
  Modül/`__init__.py`/`src/`/göreli import çözümlemesi, döngüsel bağımlılık tespiti, yaprak-önce
  topolojik optimizasyon sırası, çağrı imza uyuşmazlığı tespiti (`broken_refs`), `compare_contracts`
  ve proje çapında `verify_project_change`.
- **Çok Dosyalı Hibrit Proje Optimizasyonu (`project_hybrid.py`, `app.py`):**
  ZIP projelerinde bağımlılık sırasıyla ve komşu dosya imzalarıyla birlikte LLM optimizasyonu,
  sözleşme/referans kırılmasında geri bildirimle yeniden düzeltme, orijinal dosyaları koruma ve
  Python dışı varlıklarla birlikte `optimized_project.zip` indirme.
- **Proje Düzeyi Dinamik Doğrulama (`project_benchmark.py`, `benchmark.py`, `hybrid.py`):**
  Çok dosyalı projelerdeki `unittest` test takımlarını salt-okunur Docker (`-B`) veya yerel modda
  Önce/Sonra çalıştırarak regresyon denetimi; tek dosyada `Sınıf.metot` ölçümü desteği.
- **Yeni Kural `CQ203` (`catalog.py`, `smell.py`):** `with` bloğu olmadan `open()` kullanımı (CWE-404).
- **Karşılaştırmalı Veri Seti (`data/human_vs_ai_dataset.csv`):** 20 eşleştirilmiş görev için
  20 `human` + 20 `ai` örneği.

### Fixed
- `benchmark.py`: Windows'ta yerel ölçüm alt süreçlerindeki `_Py_HashRandomization_Init` hatası giderildi.
- `compare.py`: `load_dataset` artık hem `label,code` hem `etiket,kod` başlıklarını kabul eder.
- `hybrid.py` & `app.py`: `hybrid_report` içine `allow_behavior_change` aktarıldı; eski sekme adları güncellendi.
- `cli.py` & `project_scan.py`: `--external` bayrağı klasör ve ZIP taramalarında da etkinleştirildi.
- Kural iyileştirmeleri: `SEC105` karşılaştırmada gömülü parola, `SEC104` dönüşüm sonrası SQL takibi,
  `PERF101` `range(len(x) - 1)` normalizasyonu, `RED001` salt-yazma filtresi, `RED002` tuple unpacking/walrus.
- `llm.verify_fix`: İmza ve sınıf metodu sözleşmesi kontrolü eklendi.

### Tests
- `tests/test_project_graph.py`, `tests/test_project_hybrid.py`, `tests/test_project_benchmark.py` ve
  regresyon testleriyle toplam **263 test** yeşil.