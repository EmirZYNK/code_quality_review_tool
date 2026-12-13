# Code Quality Studio 2.0

Python kaynak kodunu **çalıştırmadan** (yalnızca AST ile) analiz eden araç: güvenlik, performans, code smell, stil,
güvenilirlik, tekrar eden kod ve "yapay zekâ üretimi göstergeleri". Önce/sonra etki analizi, muhafazakâr yama önerileri,
ZIP/dizin taraması, istatistiksel veri seti karşılaştırması ve kural bazlı precision/recall ölçümü içerir.

> LLM katmanı **isteğe bağlıdır**: API anahtarı girilmezse araç yalnızca statik/dinamik katmanlarla çalışır
> (Hibrit İnceleme'de Sonra sürümünü elle yazabilir ya da kural tabanlı hızlı yamaları kullanabilirsiniz).
> Anahtar koda ya da dosyaya yazılmaz, yalnızca oturumda bellekte tutulur.
> Skor ve AI göstergeleri sezgiseldir; doğruluk, güvenlik veya yazarlık kanıtı değildir.

## Kurulum ve çalıştırma

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Arayüz tamamen Türkçedir. Üst menüde yedi sayfa vardır:

| Sayfa | Ne gösterir |
|---|---|
| **Ana sayfa** | aracın örnek kodda bulduğu gerçek bir bulgu, koddan hesaplanan sayılar, nasıl çalıştığı, sorun sınıfları |
| **İnceleme** | tek dosya: statik analiz → LLM doğrulama ve açıklama → düzeltme önerileri → dinamik ölçüm; bulgular inceleme yorumu kartlarında |
| **Proje** | ZIP projesi: dosyalar arası bağımlılık grafiği, çapraz dosya bulguları, çok dosyalı düzeltme |
| **Kalite geçmişi** | Git deposunun commit'lerini tarar: skor ve YZ indeksi zaman çizelgesi, her commit'in getirdiği / düzelttiği bulgular |
| **İnsan vs YZ** | iki kodu yan yana karşılaştırma ve etiketli veri setinde istatistiksel test (Mann-Whitney U, Cliff's delta) |
| **Kural değerlendirmesi** | etiketli kod parçalarında kural bazında precision / recall / F1 |
| **Nasıl çalışır** | statik / dinamik / LLM katmanları, AST ağacı, elle dinamik ölçüm |

### Kalite geçmişi (Git zaman çizelgesi)

Bir depoyu commit commit tarar ve "kalite ne zaman, hangi değişiklikle bozuldu?" sorusunu cevaplar.

- Dosyalar diske çıkarılmaz; içerik Git nesnelerinden okunur. Aynı içerik (aynı blob) yalnızca bir kez analiz edilir,
  değişmeyen dosyalar önbellekten gelir.
- Bulgular satır numarasıyla değil (dosya, kural, satırın metni) ile eşleştirilir; üste kod eklenince aşağı kayan eski
  bulgular "yeni" sayılmaz.
- Her commit için kalite skoru, önem dağılımı, satır ağırlıklı YZ benzerlik indeksi, eklenen ve düzelen bulgular;
  en çok sorun getiren commit'ler ve yazar özeti. Sonuçlar JSON / CSV olarak indirilebilir.
- Yalnızca `https://` adresleri kabul edilir; depo geçici bir klasöre `--bare --depth` ile indirilip sonra silinir.
- Bilinen sınırlamalar: yeniden adlandırılan dosyanın bulguları eski adda "düzeldi", yeni adda "eklendi" görünür;
  birleştirme (merge) commit'lerinde ana hat (first-parent) izlenir, birleştirilen dalın değişiklikleri merge commit'ine yazılır.

Komut satırından (rapor grafikleri için CSV üretir):

```bash
python -m quality_studio.history . --commits 30 --exclude examples,tests --csv gecmis.csv --json gecmis.json
python -m quality_studio.history https://github.com/EmirZYNK/code_quality_review_tool --commits 50
```

### İnsan vs YZ çalışması (MBPP)

Aynı programlama görevlerinin insan ve YZ çözümlerini karşılaştırır. İnsan çözümleri MBPP veri setinden gelir
(2021, kalabalık-kaynak, her görevde 3 test). YZ çözümleri aynı görev metni ve testlerle bir dil modeline ürettirilir.
Her çözüm testleriyle çalıştırılır; varsayılan olarak yalnızca iki tarafın da testleri geçtiği görevler karşılaştırılır.
Veriler eşleştirilmiş olduğu için Wilcoxon işaretli sıra testi, McNemar testi ve Holm düzeltmesi kullanılır.

```bash
# 1) Görevleri hazırla (MBPP test bölümünden 200 rastgele görev, tekrarlanabilir)
python -m quality_studio.study prepare --limit 200 --seed 42

# 2) YZ çözümlerini üret. Anahtar ortam değişkeninden okunur, dosyaya yazılmaz.
#    Okulun / kurumun OpenAI uyumlu sunucusu:
export QS_LLM_API_KEY='anahtar'
python -m quality_studio.study generate --provider "OpenAI uyumlu (özel adres)" \
    --base-url https://SUNUCU/v1 --model MODEL_ADI
#    veya: --provider "Google Gemini" (GEMINI_API_KEY), "Groq" (GROQ_API_KEY), "OpenAI" (OPENAI_API_KEY),
#          "Anthropic Claude" (ANTHROPIC_API_KEY). Yarıda kalırsa aynı komut kaldığı yerden devam eder.
#    Az istek hakkı varsa: --limit 50 ile parça parça, --delay 4 ile yavaş gönderin.

# 3) Testleri çalıştır ve analiz et → docs/INSAN_VS_YZ_SONUCLARI.md ve data/study/results.json
python -m quality_studio.study analyze
```

Birden çok model kullanılırsa (2. adımı farklı `--provider/--model` ile tekrarlayın) her biri insanla ayrı karşılaştırılır.
`check` adımı çözümleri bilgisayarınızda ayrı bir Python sürecinde, 10 saniye sınırla çalıştırır.

**Hibrit zincir:** AST bulur → LLM doğrular ya da eler → çalıştırma ölçer. LLM'in kararı ve açıklaması yalnızca gerçek (kural, satır) çiftleri için, eleme kararı yalnızca gerekçesiyle kabul edilir; elenen bulgu silinmez (gri ve gerekçeli kalır, skoru ayrıca gösterilir). AST'nin kaçırdığı sorunların satırı ve alıntısı gerçek koda uymalıdır. Düzeltme ancak statik doğrulamadan geçerse, test girdileri ancak geçerli JSON ise kabul edilir. Davranış ve hız LLM'e
sorulmaz, Docker'da (ya da uyarılı yerel yedek modda) ölçülür. Ölçüm yalnızca denenen girdiler için geçerlidir.

**Sıfır tolerans ve tam davranış karşılaştırması:** düşük önemli bile olsa yeni bulgu doğuran düzeltme reddedilir. Dinamik analizde değişen **her** genel fonksiyon kendi test girdisiyle sınanır (girdisiz kalan fonksiyon varsa karar "kısmen" olur); dönüş değeri, `print` çıktısı, hata ve girdilerin yerinde değişmesi birebir karşılaştırılır. Statik kural bir performans bulgusunu çözülmüş saydığı halde ölçümde hız kazancı yoksa uyarı verilir.

## Testler

```bash
python -m unittest discover -s tests -t .      # ya da: pip install -r requirements-dev.txt && pytest
```

Testler `unittest` ile yazıldığı için ek paket gerektirmez; pytest de aynen toplar. Testler arasında projenin
**kendi kodunu** kendi analizinden geçirme (`tests/test_self_and_safety.py`) ve ilk code review'daki her hata için regresyon
testi vardır.

## Klasörler

| Yol | İçerik |
|---|---|
| `quality_studio/` | motor, kurallar, metrikler, yama, rapor, istatistik, benchmark, LLM katmanı, hibrit birleştirme, CLI |
| `app.py` | Streamlit arayüzü (stil: `assets/style.css`, tema: `.streamlit/config.toml`) |
| `tests/` | birim ve regresyon testleri |
| `data/example_dataset.csv` | veri seti **format örneği** (bilimsel kanıt değil, bkz. teknik rapor §6) |
| `data/study/` | MBPP insan/YZ çalışmasının verileri ve sonuçları (bkz. `data/study/README.md`) |
| `examples/sample_target.py` | deneme dosyası |
| `docs/TEKNIK_RAPOR.md` | mimari, yöntem, ölçümler, sınırlamalar, review maddelerinin durumu |

## Dürüst notlar

- Gerçek Gemini çağrısı ve hibrit akışın tamamı (LLM + Docker) geliştirme ortamında uçtan uca **denenmedi**; sahte taşıma katmanı,
  sahte `streamlit` ve yerel ölçüm ile test edildi. Hibrit sekmesini kendi bilgisayarınızda bir kez elle deneyin.
- Docker benchmark, ruff/bandit adaptörleri ve Streamlit arayüzü geliştirme ortamında **gerçek bileşenlerle çalıştırılmadı**
  (ağ yok, kurulu değildi); sahte süreçler/sahte `streamlit` modülü ile test edildi. İlk kurulumda elle deneyin.
- Kural değerlendirmesi yazar etiketli, küçük ve sentetik bir kümedir (179 parça); gerçek dünya doğruluğu değildir.
- Gerçek bir "insan vs. YZ" veri seti henüz yok.

Ayrıntılar için `docs/TEKNIK_RAPOR.md`, değişiklikler için `CHANGELOG.md`.
