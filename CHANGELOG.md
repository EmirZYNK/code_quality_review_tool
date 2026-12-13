# Changelog

## Unreleased — İnsan vs YZ çalışması (MBPP)

### Added
- **`quality_studio/study.py`**: MBPP üzerinde eşleştirilmiş insan/YZ karşılaştırması. `prepare` (görev seçimi,
  tekrarlanabilir tohum), `generate` (yedek modele geçmeyen, kaldığı yerden devam eden üretim; model, süre ve ham
  yanıt kaydı), `check` (çözümleri testleriyle ayrı süreçte çalıştırma, önbellekli), `analyze` (Wilcoxon işaretli
  sıra + eşleştirilmiş sıra-iki serili r, McNemar, Holm, YZ indeksi ROC AUC, ezber/benzerlik kontrolü) ve otomatik
  Markdown rapor (`docs/INSAN_VS_YZ_SONUCLARI.md`).
- LLM sağlayıcıları: **OpenAI** ve **OpenAI uyumlu (özel adres)** (okul/kurum sunucusu, vLLM, Open WebUI, Ollama).
  Adres `https://` (yerelde `http://localhost`) olmalı; arayüzde "API adresi" alanı.
- "İnsan vs YZ" sayfasında **MBPP çalışması** sekmesi: etki büyüklüğü grafiği ve tablolar (`data/study/results.json`).
- `tests/test_study.py` (15 test; sahte sağlayıcı ve elle yazılmış görevlerle).

## Unreleased — Kalite geçmişi (Git zaman çizelgesi)

### Added
- **`quality_studio/history.py`**: bir Git deposunun son N commit'ini (ana hat) tarar. Commit başına kalite skoru,
  önem/kategori dağılımı, satır ağırlıklı YZ benzerlik indeksi, **eklenen** ve **düzelen** bulgular; en çok sorun getiren
  commit'ler ve yazar özeti. İçerik Git nesnelerinden okunur, aynı blob bir kez analiz edilir. Bulgular
  (dosya, kural, satır metni) ile eşleştirildiği için satır kaymaları yeni bulgu sayılmaz.
- **Kalite geçmişi sayfası**: https adresi veya yerel klasör, commit sayısı, hariç klasörler; skor ve YZ indeksi
  grafikleri, eklenen/düzelen çubukları, önem dağılımı, commit ayrıntısı (bulgu kartları), JSON/CSV indirme.
- Ana sayfaya "Kalite ne zaman bozuldu?" tanıtım bölümü.
- Komut satırı: `python -m quality_studio.history <depo> --commits N --exclude ... --csv ... --json ...`.
- `tests/test_history.py` (geçici Git depolarıyla 10 test) ve iki arayüz duman testi.

### Changed
- `ai_detector.analyze_authorship` hazır analiz sonucunu (`result=`) kabul eder; kod ikinci kez analiz edilmez.
- Aracın kendi koduna uyguladığı incelemede çıkan uzun satırlar ve eksik docstring'ler düzeltildi
  (`landing.py`, `history.py`, `codeview.py`, `diffview.py`).

## Unreleased — Arayüz yenilemesi (Calendly esinli açık tema, kod inceleme botu görünümü)

### Changed
- **Üst menü:** sol ZIP paneli ve sağ sayfa menüsü kaldırıldı; `st.navigation(position="top")` ile altı sayfa:
  Ana sayfa, İnceleme, Proje, İnsan vs YZ, Kural değerlendirmesi, Nasıl çalışır. ZIP gezgini yalnızca Proje sayfasında.
- **Tema:** Calendly esinli açık tema (beyaz zemin, mavi `#006BFF` vurgu, lacivert `#0B3558` başlıklar, hap biçimli
  butonlar) `.streamlit/config.toml` içinde; ~215 satırlık gömülü CSS `assets/style.css` dosyasına taşındı.
  Kod görüntüleyici, diff ve bağımlılık grafiği editör görünümü için koyu kaldı.
- `use_container_width=True` → `width="stretch"` (Streamlit'in eskimiş parametresi); `streamlit>=1.50`.
- **İnceleme sayfası:** sonuçlar dört sekmede (Bulgular, Kod görünümü, LLM doğrulama, Düzelt ve ölç); üstte skor ve
  önem dağılımı kutucukları. Sayfa açılınca örnek kod hemen incelenir. Bölüm başlıklarındaki numaralar kaldırıldı.
- Uygulama adı her yerde "Code Quality Studio".

### Added
- **Ana sayfa** (`quality_studio/landing.py`): başlık, motorun örnek kodda gerçekten bulduğu bir bulgunun kartı,
  koddan hesaplanan sayılar (kural sayısı, etiketli vaka, precision/recall), dört adımlı "Nasıl çalışır",
  proje tanımındaki altı sorun sınıfı ve "İncelemeyi başlat" çağrısı.
- **İnceleme yorumu kartları** (`quality_studio/reviewcard.py`): her bulgu için tür | önem etiketi, kural ve CWE,
  satır numaralı kod parçası, "Neden sorun?", "Nasıl düzeltilir?" ve varsa otomatik düzeltmenin − / + farkı.
- `tests/test_reviewcard.py`; arayüz duman testleri yeni sayfa yapısına göre güncellendi (sayfa seçimi `page=`),
  ana sayfa için duman testi eklendi. Bütün test takımı (317 test) geçiyor.

### Fixed
- `rules/ai_patterns.py` içindeki `_redundant_bool_return` iki yardımcıya bölündü (karmaşıklık 20 → eşik altı);
  aracın kendi kodu üzerindeki öz-denetim testi yeniden geçiyor. Davranış değişmedi (değerlendirme sonuçları aynı).

## Unreleased — Adım 2 kapanışı: LLM kararı kodun üstünde, sıkı eleme gerekçesi

### Added
- **Kodun üstünde LLM kararları:** Hibrit sekmede LLM çalıştıktan sonra işaretli kod, her bulgu satırının altında LLM'in kararını ve koda özel
  açıklamasını gösterir (yeşil onay, turuncu bağlama bağlı, mavi açıklama). Elenen satır gri ve soluk görünür, silinmez.
  AST'nin kaçırdığı sorunlar mor, "doğrulanmadı" etiketli notlar olarak ilgili satırın altına eklenir (`hybrid.code_annotations`, `codeview.render_code(annotations=...)`).
- `verdict_summary`: yeni `gonderilmedi` alanı (YZ göstergeleri ve çağrı başına 12 bulgu sınırını aşanlar).

### Changed
- **Eleme gerekçesi eşiği:** `yanlis_pozitif` için en az 25 karakter; kritik/yüksek önemli bulgu için en az 60 karakter. Kısa gerekçeli eleme atılır,
  bulgu aktif kalır (düzeltmeye girer). İstem de bunu LLM'e söyler.
- "Karar gelmedi" sayacı artık yalnızca LLM'e gönderilip yanıt gelmeyen ya da atılan kararları sayar; gönderilmeyenler ayrı yazılır.
- `render_code` iki küçük işleve bölündü (proje kendi karmaşıklık kuralından geçsin diye).
- Testler: 10 yeni test (`tests/test_step2_close.py`), toplam 239.

## Unreleased — Adım 3 ve 4: sıfır toleranslı doğrulama, çok fonksiyonlu ve tam davranışlı dinamik analiz

### Changed
- **Sıfır tolerans:** `llm.verify_fix` artık düşük önemli bile olsa yeni bir bulgu doğuran düzeltmeyi reddeder ("Yeni bulgu eklenmedi").
  Tek istisna olasılıksal YZ göstergeleri (bulgu sayılmaz; yalnızca bilgi olarak yazılır). Eski "düşük önemde yeni bulgu kabul edilebilir" kuralı kalktı.
- **Çıktı eşitliği yalnızca dönüş değerine bakmıyor.** Ölçüm betiği (`benchmark.RUNNER`) artık şunları birebir karşılaştırır:
  dönüş değeri ya da hata, ekrana yazılanlar (`print`), stderr, girdi nesnelerinin çağrı sonrası hali (yerinde değiştirme) ve
  modül yüklenirken yazdırılanlar. Farkın nedeni ekranda adıyla yazılır.
- **Generator/yineleyici döndüren fonksiyonlar** artık nesne kimliğiyle değil ürettikleri değerlerle karşılaştırılır
  (aynı davranan generator yanlış yere reddedilmez). `NaN` gibi kendine eşit olmayan ama aynı görünen değerler eşit sayılır.
- Süre/bellek turlarında fonksiyonun yazdıkları çöpe gider; yineleyici sonuçlar süre ölçümünde de tüketilir.
- `MAX_CASES` 8 -> 16.

### Added
- **Çok fonksiyonlu ölçüm:** test girdisi kaydına isteğe bağlı `"fonksiyon"` alanı. Her fonksiyon kendi girdileriyle sınanır;
  sonuçta `by_function` (fonksiyon başına en yavaş girdi) ve `functions_tested` döner. LLM istemi, değiştirdiği her fonksiyon için girdi vermesini ister.
- **Test kapsamı** (`hybrid.changed_units`, `hybrid.test_coverage`): yalnızca gerçekten değişen (AST'si farklı; yorum/boşluk sayılmaz) genel
  fonksiyonlar sayılır. Değişip de test girdisi olmayan fonksiyon varsa karar **"kısmen doğrulandı"** olur, "kabul" olamaz.
  Sınıf ve özel fonksiyon değişiklikleri "doğrudan sınanamadı" uyarısı verir.
- **Hız kanıtı** (`hybrid.performance_functions`, `unproven_speedups`): statik kural bir Performans bulgusunu çözülmüş saydığı ama o fonksiyonda ölçülebilir
  hız kazancı olmayan durumlar ("kural kandırıldı", ör. iç içe döngüyü comprehension'a taşımak) uyarı verir ve yeniden düzelttirme döngüsüne geri bildirim olarak gider.
- **Fonksiyon başına hız tablosu**; genel hızlanma tek bir fonksiyondaki yavaşlamayı artık gizlemez (0,05 ms altı farklar gürültü sayılır).
- `tests/test_step34.py` (25 test); toplam 229.

## Unreleased — Adım 1 ve 2: tek akışlı sayfa, LLM doğrulama ve eleme

### Added
- **LLM doğrulama ve eleme** (`hybrid.review_and_fix`, hâlâ tek LLM çağrısı): her AST bulgusu için karar `onayla` / `yanlis_pozitif` /
  `baglama_bagli` ve gerekçe. Bilinmeyen karar değeri ya da gerekçesiz eleme/koşul atılır (açıklama yine geçerliyse korunur).
  Elenen bulgu **silinmez**: kartta gri ve gerekçeli kalır, yüksek önemli bir bulgu elenirse ayrıca uyarı çıkar.
- **AST'nin kaçırdığı anlamsal sorunlar** (`ek_sorunlar`): satır ve alıntı gerçek koda uymalıdır (uymazsa atılır; yanlış sayılmış satır
  alıntıya göre düzeltilir). Aynı kategoride AST bulgusu varsa *AST ile örtüşüyor*, yoksa *doğrulanmadı (öneri)* etiketi; skora girmez.
- `hybrid.verdict_summary`: karar sayıları ve elemenin skora etkisi (AST skoru değişmez, "LLM elemesinden sonra" skor `metrics.quality_score`
  ile aynı formülle ayrıca gösterilir). `hybrid.active_findings`: elenmeyen bulgular (yeniden düzelttirme yalnızca bunlar için çalışır).
- `llm.clean_candidates`: aday doğrulaması ortak fonksiyona çıkarıldı (eski ikinci görüş ve hibrit çağrı aynısını kullanır).
- Hibrit rapor (JSON): `llm_review` (karar özeti, ek sorunlar) ve bulgu başına `llm_verdict`.

### Changed
- Hibrit sekme **beş bölüme** indi: 1) Statik analiz, 2) LLM doğrulama ve açıklama, 3) Önerileri uygula (Önce | Sonra), 4) Dinamik analiz,
  5) Karar kartı (yeniden düzelttirme ve rapor indirme dahil). Bağlantı ayarları 2. bölüme taşındı.
- LLM istemi dört iş istiyor (doğrula/ele, kaçırılanı ekle, düzelt, test girdisi); elenen bulguya koda dokunmaması söyleniyor.
  İstem değiştiği için eski `.llm_cache` yanıtları yeni istemle eşleşmez; bir kez canlı çağrı gerekir.
- LLM kodda değişiklik önermediyse (kod aynı) bu, "bulgular azalmadı" diye reddedilmiş sahte bir düzeltme yerine açıkça söylenir.
- Düğme metni: "Hibrit incelemeyi çalıştır (LLM doğrular, açıklar, düzeltir)".

### Removed
- Hibrit sekmeden ayrı "LLM ikinci görüş" bölümü (ana çağrı artık kaçırılanları da veriyor, ek istek harcamıyor). `llm.suggest_candidates` duruyor.

### Tests
- 24 yeni test (`VerdictReviewTests`, `VerdictCardTests`, arayüz duman testleri: beş bölümün sırası, gri eleme, ek sorun tablosu); toplam 204.
  Gerçek Streamlit, gerçek Gemini ve Docker bu ortamda çalıştırılmadı.

## Unreleased — Adım 6: Hibrit sistem

### Added
- `quality_studio/hybrid.py`: üç katmanı (statik AST, LLM, dinamik ölçüm) birleştirir.
  - `review_and_fix`: **tek LLM çağrısı** ile bulgu açıklamaları + düzeltilmiş kod + fonksiyon adı + test girdileri; kural kayıtlarındaki
    resmi düzeltme önerileri isteme eklenir; her parça ayrı doğrulanır (uydurma kural/satır, geçersiz kod, olmayan fonksiyon, bozuk JSON atılır).
  - `build_cards`: her bulgu için **Statik / LLM / Dinamik rozetleri**; düzeltmeden sonra yeniden analizle "çözüldü" bilgisi.
  - `overall_verdict`: statik doğrulama + çıktı eşitliği + hız tek karara bağlanır (kabul / uyarılı kabul / kısmen / red / bekliyor).
  - `hybrid_report`: üç katmanın sonucunu tek JSON olarak indirir.
- `benchmark(..., cases=[...])`: **çoklu test girdisi**. Her girdi için çıktı eşitliği denetlenir, bir girdide fark varsa düzeltme reddedilir;
  girdi başına süre tablosu. Eski tek girdili kullanım aynen çalışır.
- Arayüz **3 sekmeye** indi: *Hibrit İnceleme* (tek sayfalık akış), *Proje ve Değerlendirme*, *Katmanlar ve Sunum Rehberi*.
  Aday öneriler ana akıştan çıkarıldı, "LLM ikinci görüş" bölümüne taşındı. Kural tabanlı hızlı yamalar korundu.
- Ölçülemeyen durumlar açıkça gösterilir (fonksiyonu olmayan script, ortak fonksiyon yok, tüm girdilerde aynı hata).
- Sonra sürümü düzenlenince statik doğrulama, rozetler ve sonuç kartı yeniden hesaplanır; kod ya da Sonra değişince eski ölçüm geçersiz sayılır.

### Changed
- Eski ayrı LLM düğmeleri (açıkla / düzelt) tek hibrit düğmeye birleşti (kota: 1 istek). `llm.propose_fix` ve `llm.explain_findings` duruyor.
- `benchmark()` iç yapısı sadeleştirildi (`_precheck`, `_execute`); `llm.strip_code_fence` eklendi.

### Tests
- `tests/test_hybrid.py` (33 test) ve yeniden yazılan arayüz duman testleri; toplam 180 test. Gerçek Gemini ve gerçek Docker çağrısı testlerde yapılmaz.

## Unreleased — Adım 5: LLM katmanı

### Added
- `quality_studio/llm.py`: sağlayıcıdan bağımsız LLM katmanı (Google Gemini ana seçenek; Groq ve OpenRouter ayardan seçilir).
  Üç görev: bulgu açıklaması, kaçırılan aday önerisi, düzeltme önerisi. Hepsi Türkçe ve kısa.
- Doğrulama zinciri: açıklamalar yalnızca gerçek (kural, satır) çiftleri için kabul edilir; adaylar satır + alıntı ile
  koda karşı kontrol edilir ve "AST ile örtüşüyor" / "doğrulanmadı" etiketi alır; düzeltmeler statik olarak doğrulanır
  (geçerli Python, adlar korundu, bulgu azaldı, yeni bulgu yok). Hız ve çıktı eşitliği Dinamik Analiz'de ölçülür.
- Kayıtlı yanıt önbelleği (`.llm_cache/`): internet kesilirse ya da kota dolarsa son başarılı yanıt "kayıtlı yanıt" etiketiyle gösterilir.
- "Modelleri listele": anahtarın kullanabildiği modelleri sağlayıcıdan sorar (model adları sık değiştiği için sabit yazılmadı).
- LLM sekmesinden "Dinamik Analiz'e gönder" düğmesi; LLM açıklamaları Kod İnceleme bulgu kartlarında da görünür.
- 17 yeni test (sahte ağ katmanıyla; gerçek sağlayıcı çağrısı testlerde yapılmaz).

- Sağlayıcı yoğunken (5xx) otomatik yeniden deneme (2 sn, 4 sn) ve yedek modellere geçiş (`gemini-2.5-flash`, `gemini-2.5-flash-lite`); gerçekte kullanılan model ekranda yazılır.

### Security
- API anahtarı yalnızca bellekte tutulur; URL'ye, istek gövdesine, önbelleğe ve `repr`'e girmez (HTTP başlığında gönderilir).
- Kod modele "veri" olarak verilir; modelin çıktısı her durumda doğrulanır. Gönderim için açık onay kutusu vardır.

## Unreleased — Adım 4: Dinamik Analiz sekmesi

### Added
- `benchmark.docker_status()`: Docker komutu / servisi / imajı için üç basamaklı durum kontrolü (arayüzde kontrol listesi).
- **Yerel yedek mod** (`BenchmarkOptions(mode="yerel")`): Docker yokken ayrı süreçte, boş ortamda, süre sınırıyla
  (Linux/macOS'ta ayrıca bellek/CPU sınırı) ölçüm. Gerçek izolasyon değildir; arayüzde açık uyarı ve onay kutusu var.
- `benchmark.summarize()`: hız ve bellek oranı, %10 gürültü eşiğiyle Türkçe karar cümlesi.
- Dinamik sekmede hazır örnek (döngüde liste birleştirme), iki modun güvenlik karşılaştırma tablosu ve
  "statik ve dinamik sonuç yan yana" tablosu.
- 12 yeni test (yerel mod, zaman aşımı, özet, Docker durumu, arayüz akışları).

- `benchmark.find_docker()`: `docker` PATH'te yoksa Docker Desktop'ın bilinen kurulum klasörlerinde arar
  (Windows'ta kurulumdan önce açılmış pencerelerde PATH güncel olmaz).

### Changed
- `benchmark.py` hata mesajları ve runner çıktıları Türkçeleştirildi; `runner.py` çalışma klasörünü argümandan alır.
- Başlıktaki Docker göstergesi artık yalnızca komutun varlığına değil servisin çalışmasına bakar.

## Önceki — Türkçe arayüz ve statik/dinamik sekmeleri

### Added
- `quality_studio/astview.py`: AST ağacı metni, bulgu-düğüm eşlemesi, kategori sayıları ve kural tablosu.
- Arayüzde **Statik Analiz** sekmesi (AST ağacı, tetiklenen kurallar, dağılım, kural kataloğu) ve **Dinamik Analiz**
  sekmesi (Docker ile önce/sonra ölçümü, statik/dinamik karşılaştırma tablosu); **LLM Açıklama** için yer tutucu sekme.
- Katman durumu satırı: statik hazır, dinamik (Docker bulundu mu), LLM bağlı değil.
- `models.py`: `CATEGORY_TR`, `SEVERITY_TR`, `CONFIDENCE_TR` görüntüleme sözlükleri (iç anahtarlar İngilizce kalır).
- `tests/test_astview.py` ve sahte `streamlit` ile `tests/test_app_smoke.py`.

### Changed
- 36 kuralın adı, "neden sorun?" ve "nasıl düzelir?" metinleri ile bulgu mesajları Türkçe ve kısa hale getirildi.
- Arayüz, CLI yardım metinleri, rapor (HTML/metin), yama açıklamaları, diff/kod görünümü ve hata mesajları Türkçeleştirildi.
- Docker benchmark paneli "Kod İnceleme" içinden çıkarılıp **Dinamik Analiz** sekmesine taşındı.
- `benchmark.py` hata mesajları henüz İngilizce (Dinamik katman adımında çevrilecek).

## Unreleased — dynamic before/after

### Added (smell / performance rules)
- `CQ109` very long line (`Config.max_line_length`, default 120), `CQ110` print-only `except Exception`,
  `PERF104` `re.compile()`/`open()` inside a loop when its arguments do not change between turns.

### Fixed
- `PERF101` missed two nested independent `for` loops (e.g. `examples/sample_target.py`) because the default
  threshold is 3; depth-2 `for`/`for` nests are now reported without flagging `while` walks, matrix
  comprehensions or loops over values derived in the outer loop.

### Added
- Side-by-side Before/After view (`quality_studio/diffview.py`): line diff, `resolved` / `new` finding chips,
  "only changed lines" toggle.
- Per-patch static effect (`impact.patch_effects`): score change shown next to every suggested patch, plus a live
  preview (score, resolved, new issues) for the currently selected patches before they are applied.
- Live analysis toggle in the Code Review tab: re-analyzes automatically when the editor content changes.
- Security rules SEC112–SEC115: `random` used for secrets (context-aware: assignment target, dict key, keyword
  argument or enclosing function name), credentials embedded in URL literals (password masked in the message),
  `requests` calls without a timeout or with `timeout=None`, and `input()` reaching `open()` within one scope
  (flow-sensitive, with basename/allow-list/prefix-check sanitizers).
- ruff `S311`/`S113` and bandit `B311`/`B113` now corroborate SEC112/SEC114.
- 40 ground-truth cases for the new rules (4 documented known limitations); evaluation set is now 179 snippets.

### Changed
- SEC109 ground-truth cases pass `timeout=10` so they test TLS verification only.

## 2.0.0 — rebuild

Replaces the earlier v3–v10 line (two apps, three READMEs) with one package and one UI.

### Added
- Rule registry (`quality_studio/rules/catalog.py`): id, category, severity, confidence, CWE mapping,
  threshold configuration (`Config`), `# noqa` / `# cqs: ignore[RULE]` suppression.
- New rules: SEC107–SEC111, CQ105–CQ108, PERF103, RED001–RED006, AIP001–AIP005, categories
  Code Smell and Redundancy.
- AI-generation indicators (probabilistic, severity `info`, excluded from the score).
- Optional ruff/bandit adapters that corroborate AST findings (`--external`).
- CLI with `text`/`json`/`sarif` output and exit codes (0 clean, 1 findings, 2 error); scans files,
  directories and ZIP archives.
- Statistical dataset comparison: Mann-Whitney U, Cliff's delta, bootstrap CI, Fisher exact test on
  syntax-error rates, Bonferroni adjustment. Rule evaluation against 139 hand-labeled snippets.
- ZIP project scan wired into the UI; technical report in `docs/TEKNIK_RAPOR.md`.

### Fixed
- Patch engine corrupted code containing non-ASCII text (ast byte offsets used as character indexes);
  line splitting now follows ast (`\n`, `\r\n`, `\r`).
- Benchmark timings were inflated ~10-16x by tracemalloc; time and memory are now separate rounds, and
  argument copying is outside the timer.
- Docker benchmark: image pull has its own timeout; containers are named and killed on timeout.
- SEC104 flags only dynamically built SQL; PERF102 no longer assumes `list`; SEC105 is word-based and covers
  attributes, annotated assignments, dict keys, defaults and keyword arguments.
- Nested-loop detection covers `for`/`while`/comprehensions and ignores linear traversals
  (`for cell in row`); long-function rule uses line span; one complexity definition; size-aware score
  that no longer saturates at 0.
- Dataset comparison reports (instead of silently dropping) syntax-error samples, validates CSV columns and
  lifts the 128 KB csv field limit.

### Removed
- Gemini/LLM code, `.env`, `ai_engine/`, legacy transformer, stub benchmark/sandbox modules, stale formatter,
  `advanced_app.py`, README_V7/V10, committed `__pycache__`.
