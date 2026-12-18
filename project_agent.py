def _agent_prompt(repo_map: str) -> str:
    return (
        llm.BEHAVIOR_RULE +
        "Aşağıda bir Python projesinin statik AST haritası, bağımlılıkları ve dosya bazlı bulgu özetleri var.\n"
        "Araçları (read_file, get_file_findings, find_references, get_dependents) kullanarak kritik ve bağlantılı "
        "dosyaları incele. Gereksiz dosya okuma yapma; işin bitince TEK bir JSON döndür:\n"
        "1) 'dogrulama_kararlari': Okuduğun dosyalardaki önemli AST bulgularını proje bağlamında doğrula ya da ele "
        "('onayla' | 'yanlis_pozitif' | 'baglama_bagli'). Elemek için somut gerekçe zorunludur.\n"
        "2) 'capraz_bulgular': Tek dosyalı AST'nin göremediği dosyalar arası sorunları (ör. bir dosyadan gelen "
        "kullanıcı girdisinin diğer dosyada SQLi/komut enjeksiyonuna yol açması, kırık fonksiyon sözleşmesi, "
        "ölü modül) bildir. Her kayıtta 'alinti' ilgili satırdan BİREBİR kod parçası olmalı.\n"
        "3) 'yamalar': Düzeltilmesi gereken her dosya için TAM düzeltilmiş dosya içeriğini ver. Başka dosyalardan "
        "çağrılan fonksiyonların imzalarını bozma; imza değişecekse çağıran dosyayı da aynı yamada güncelle. "
        "Davranışı ve çıktı sırasını/tipini birebir koruyarak TÜM performans bulgularını (PERF101 iç içe döngüler "
        "için set/dict, PERF102 döngüde count() için Counter/sıralı tek geçiş, PERF103 liste birleştirme için append "
        "veya comprehension), SQL/güvenlik açıklarını, `== None`/`== True`, çıplak `except`, kullanılmayan "
        "import/değişken ve ölü kodları mutlaka düzelt.\n"
        "4) 'test_girdileri': Projede test dosyası yoksa, değiştirdiğin modül ve fonksiyonlar için çalıştırılacak "
        "örnek girdiler ver ('module' noktalı modül adı, ör. 'pkg.db').\n\n"
        'JSON biçimi:\n'
        '{"ozet": "2-3 cümle Türkçe özet", '
        '"dogrulama_kararlari": [{"path": "...", "rule": "...", "line": 0, '
        '"karar": "onayla | yanlis_pozitif | baglama_bagli", "gerekce": "...", "neden": "...", "duzeltme": "..."}], '
        '"capraz_bulgular": [{"path": "...", "line": 0, "alinti": "birebir kod parçası", "ilgili_dosya": "...", '
        '"kategori": "Security | Performance | Code Smell | Reliability | Redundancy | Style", '
        '"onem": "high | medium | low", "baslik": "kısa", "neden": "1-2 cümle", "duzeltme": "1-2 cümle"}], '
        '"yamalar": [{"path": "...", "kod": "tam dosya içeriği", "degisiklikler": ["kısa madde"]}], '
        '"test_girdileri": [{"etiket": "tipik", "module": "mod", "function": "fn", "args": [], "kwargs": {}}]}\n\n'
        f"{repo_map}"
    )