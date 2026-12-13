# İnsan / YZ çalışması verileri

Bu klasör `python -m quality_studio.study` komutlarıyla doldurulur.

| Dosya | Ne |
|---|---|
| `mbpp.jsonl` | MBPP veri setinin değiştirilmemiş kopyası (`prepare` indirir) |
| `tasks.jsonl`, `tasks_meta.json` | çalışmaya seçilen görevler ve seçim ayarları (bölüm, sayı, tohum) |
| `ai_<sağlayıcı>__<model>.jsonl` | modelin her görev için ürettiği çözüm, ham yanıt, süre ve tarih |
| `test_results.json` | her çözümün testleri geçip geçmediği |
| `results.json` | istatistiksel analiz sonuçları (arayüzde "İnsan vs YZ → MBPP çalışması") |

Çalışmanın tekrarlanabilmesi için bu dosyaların hepsi depoya eklenir. API anahtarları hiçbir dosyaya yazılmaz.

## Kaynak ve lisans

MBPP: Austin, J., Odena, A., Nye, M. ve diğerleri (2021). *Program Synthesis with Large Language Models*.
arXiv:2108.07732. Veri: https://github.com/google-research/google-research/tree/master/mbpp,
lisansı CC BY 4.0. Görev metinleri, testler ve insan çözümleri değiştirilmeden kullanılmıştır; yalnızca satır sonları
`\r\n` → `\n` olarak normalleştirilmiştir.
