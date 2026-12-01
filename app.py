"""Code Quality Studio: tek Streamlit arayüzü (API anahtarı veya dış servis gerekmez).

Çalıştırma:  streamlit run app.py
Gönderilen kod ayrıştırılır, çalıştırılmaz (yalnızca isteğe bağlı Docker benchmark'ı hariç).
"""
from __future__ import annotations

import ast
import json

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from quality_studio.astview import category_counts, finding_nodes, rule_table, tree_text
from quality_studio.benchmark import BenchmarkOptions, benchmark, docker_status, summarize
from quality_studio.codeview import render_code
from quality_studio.compare import evaluate_dataset, load_dataset
from quality_studio.diffview import render_side_by_side
from quality_studio.engine import analyze
from quality_studio.evaluation import evaluate
from quality_studio import hybrid, llm, project_benchmark, project_hybrid
from quality_studio.impact import impact, patch_effects
from quality_studio.models import CATEGORY_TR, CONFIDENCE_TR, SEVERITY_TR
from quality_studio.project_graph import build_graph
from quality_studio.project_scan import analyzed, project_summary, scan_archive
from quality_studio.refactor import apply, suggest, unified_diff
from quality_studio.report import to_html, to_json, to_sarif

MAX_SOURCE_BYTES = 250_000
SEVERITIES = ["critical", "high", "medium", "low", "info"]
LAYER_LABEL = {"AST": "Statik (AST)", "ruff": "Statik (ruff)", "bandit": "Statik (bandit)"}
EFFECT_TR = {"negligible": "önemsiz", "small": "küçük", "medium": "orta", "large": "büyük"}
EXAMPLE = '''def find_user(user_id):
    query = "SELECT * FROM users WHERE id = " + user_id
    return db.execute(query)


def process(value):
    try:
        if value == None:
            return eval("1+2")
    except:
        pass
'''

st.set_page_config(page_title="Code Quality Studio", page_icon="◈", layout="wide")
st.markdown(
    """<style>
    .block-container{max-width:1240px;padding-top:2rem}
    [data-testid="stMetric"]{background:#121f2e;border:1px solid #2a3a50;border-radius:12px;padding:14px}
    </style>""",
    unsafe_allow_html=True,
)


def _severity_tr(value: str) -> str:
    return SEVERITY_TR.get(value, value)


def _category_tr(value: str) -> str:
    return CATEGORY_TR.get(value, value)


def _header() -> None:
    st.title("◈ Code Quality Studio")
    st.caption("Python kodu için hibrit kalite inceleme aracı: statik analiz (AST), dinamik analiz (izole çalıştırma) "
               "ve LLM açıklaması. Skor ve YZ göstergeleri sezgiseldir, kanıt değildir.")
    static_col, dynamic_col, llm_col = st.columns(3)
    static_col.success("**Statik katman:** hazır. Kod çalıştırılmadan AST ile incelenir.")
    status = docker_status()
    if status["daemon"]:
        dynamic_col.success("**Dinamik katman:** Docker çalışıyor. Süre ve bellek ölçümü yapılabilir.")
    elif status["cli"]:
        dynamic_col.warning("**Dinamik katman:** Docker kurulu ama çalışmıyor. Docker Desktop'ı açın.")
    else:
        dynamic_col.warning("**Dinamik katman:** Docker bulunamadı. Yerel yedek mod kullanılabilir.")
    settings = _llm_settings()
    if settings.resolved_key():
        llm_col.success(f"**LLM katmanı:** anahtar hazır ({settings.provider} · {settings.resolved_model()} · "
                        f"{settings.key_source()}).")
    else:
        llm_col.info("**LLM katmanı:** API anahtarı yok. `llm_api_key.txt` dosyasını oluşturun ya da Hibrit "
                     "İnceleme sekmesinden girin.")


def _read_upload(upload, limit: int = MAX_SOURCE_BYTES) -> str | None:
    if upload.size > limit:
        st.error(f"Dosya {limit // 1000} KB sınırını aşıyor")
        return None
    try:
        return upload.getvalue().decode("utf-8-sig")
    except UnicodeDecodeError:
        st.error("Dosya UTF-8 olmalı")
        return None


def _code_viewer(code: str, findings: list[dict]) -> None:
    lines = sorted({f["line"] for f in findings})
    focus = st.selectbox("Bir bulguya git", [None, *lines],
                         format_func=lambda n: "Tüm satırlar" if n is None else f"Satır {n}")
    height = min(650, max(220, 100 + len(code.splitlines()) * 23))
    components.html(render_code(code, findings, focus_line=focus), height=height, scrolling=True)


def _impact_metrics(effect: dict) -> None:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Kalite skoru", f"{effect['score_before']} → {effect['score_after']}", delta=effect["score_delta"])
    c2.metric("Bulgu sayısı", f"{effect['findings_before']} → {effect['findings_after']}",
              delta=effect["findings_after"] - effect["findings_before"], delta_color="inverse")
    c3.metric("Çözülen", effect["resolved"])
    c4.metric("Yeni sorun", effect["introduced"], delta=effect["introduced"], delta_color="inverse")


def _impact_tables(effect: dict) -> None:
    labels = {"nonblank_lines": "Boş olmayan satır", "branches": "Dallanma", "loops": "Döngü",
              "functions": "Fonksiyon", "complexity_total": "Karmaşıklık (toplam)", "ast_nodes": "AST düğümü"}
    frame = pd.DataFrame([{"Ölçüt": label, "Önce": effect["before"][key], "Sonra": effect["after"][key]}
                          for key, label in labels.items()]).set_index("Ölçüt")
    st.bar_chart(frame)
    st.caption("Yalnızca statik sayımlar. Daha az satır veya düğüm, daha hızlı ya da daha iyi kod demek değildir.")
    for key, title in (("resolved_rules", "Çözülen bulgular"), ("introduced_rules", "Yeni bulgular")):
        if effect[key]:
            st.markdown(f"**{title}**")
            st.dataframe(effect[key], hide_index=True)


def _impact_downloads(before: str, after: str, effect: dict) -> None:
    with st.expander("Birleşik diff"):
        st.code(unified_diff(before, after) or "Değişiklik yok", language="diff")
    st.download_button("İyileştirilmiş .py dosyasını indir", after, file_name="improved.py", mime="text/x-python")
    st.download_button("HTML raporunu indir", to_html((before, analyze(before)), (after, analyze(after))),
                       file_name="quality_report.html", mime="text/html")
    st.download_button("Etki JSON'unu indir", json.dumps(effect, indent=2, ensure_ascii=False),
                       file_name="impact.json")


def _effect_label(effect: dict | None) -> str:
    if effect is None:
        return ""
    return f" · skor {effect['score_before']} → {effect['score_after']} ({effect['score_delta']:+d})"


def _patch_preview(source: str, preview: str) -> None:
    effect = impact(source, preview)
    if not effect["valid"]:
        return
    c1, c2, c3 = st.columns(3)
    c1.metric("Uygulanırsa skor", f"{effect['score_before']} → {effect['score_after']}", delta=effect["score_delta"])
    c2.metric("Çözülen bulgu", effect["resolved"])
    c3.metric("Yeni sorun", effect["introduced"], delta=effect["introduced"], delta_color="inverse")


def _patch_panel(source: str, patches: list[dict]) -> str | None:
    if not patches:
        st.write("Güvenli otomatik yama yok. Diğer bulgular elle incelenmeli.")
        return None
    st.caption("Yamaların sözdizimi denetlenir ama davranışı doğrulanmaz. Her uyarıyı okuyun. "
               "Her yamanın yanındaki skor yalnızca o yamanın statik etkisidir.")
    effects = patch_effects(source, patches)
    chosen = []
    for index, patch in enumerate(patches):
        label = f"S{patch['line']} · {patch['rule']} · {patch['description']}{_effect_label(effects[index])}"
        if st.checkbox(label, key=f"patch_{index}_{hash(source)}"):
            chosen.append(index)
            st.caption("⚠ " + patch["caution"])
    preview = None
    if chosen:
        try:
            preview = apply(source, patches, chosen)
        except (ValueError, SyntaxError) as exc:
            st.error(str(exc))
        else:
            _patch_preview(source, preview)
    if not st.button("Seçili düzeltmeleri uygula", disabled=preview is None):
        return None
    return preview


def _load_editor() -> str:
    upload = st.file_uploader(".py dosyası yükle (isteğe bağlı)", type=["py"], key="source_upload")
    if upload is not None:
        signature = (upload.name, upload.size)
        if st.session_state.get("upload_signature") != signature:
            text = _read_upload(upload)
            if text is not None:
                st.session_state["editor"] = text
                st.session_state["upload_signature"] = signature
    st.session_state.setdefault("editor", EXAMPLE)
    return st.text_area("Python kaynak kodu", key="editor", height=280)


def _run_analysis(code: str) -> bool:
    try:
        result = analyze(code)
    except ValueError as exc:
        st.error(str(exc))
        return False
    st.session_state.update(snapshot=code, result=result, patches=suggest(code) if result.valid else [])
    st.session_state.pop("after", None)
    return True


def _summary_metrics(result) -> None:
    metrics = result.metrics
    cols = st.columns(5)
    cols[0].metric("Bulgu", len(result.findings))
    cols[1].metric("Sezgisel skor", metrics["score"])
    cols[2].metric("Karmaşıklık (en büyük fonksiyon)", metrics["complexity_max_function"])
    cols[3].metric("YZ göstergesi / 100 satır", metrics["ai_indicators_per_100_lines"])
    cols[4].metric("Bastırılan (noqa)", result.suppressed)
    st.caption("YZ göstergeleri zayıf, olasılıksal sinyallerdir (ör. kodu tekrar eden yorumlar, gereksiz geçici "
               "değişkenler). Yazarlığı kanıtlamazlar ve skoru etkilemezler.")


def _current_code() -> str:
    return st.session_state.get("snapshot") or st.session_state.get("editor", EXAMPLE)


def _static_intro() -> None:
    st.subheader("Statik Analiz: kodu çalıştırmadan inceleme")
    st.markdown(
        "Statik analiz, kodu **çalıştırmadan** yalnızca yapısına bakarak inceler. Python'un `ast` modülü kodu bir "
        "**ağaca** (AST) çevirir, kurallar bu ağaçta gezer ve sorunlu desenleri bulur.")
    with st.expander("Nasıl çalışır? (adım adım)", expanded=True):
        st.markdown(
            "1. **Kod → AST:** `ast.parse` kodu düğümlere böler (fonksiyon, atama, çağrı...).\n"
            "2. **Kurallar gezer:** 36 kural ağacı dolaşır (güvenlik, performans, kod kokusu, gereksiz kod, YZ göstergesi).\n"
            "3. **Bulgu üretilir:** her bulgu satır, kategori, önem, güven, neden ve düzeltme bilgisiyle gelir.\n"
            "4. **Skor ve metrikler:** karmaşıklık, satır ve düğüm sayıları ile sezgisel bir skor hesaplanır.\n"
            "5. **Güvenlik:** kod hiçbir zaman içe aktarılmaz veya çalıştırılmaz.")
    with st.expander("Statik analiz neyi göremez?"):
        st.markdown(
            "- **Veri akışını** izlemez: `run = eval; run(x)` gibi takma adlar kaçabilir.\n"
            "- Verinin **gerçek boyutunu** bilmez: iç içe döngü sadece bir ipucudur.\n"
            "- Kodun **gerçek hızını ve bellek kullanımını** ölçemez; bunun için **Dinamik Analiz** sekmesi vardır.")


def _static_tree(code: str, findings: list[dict]) -> None:
    st.markdown("#### 1) Kod → AST ağacı")
    st.caption("⚠ ile işaretli düğümler, bir kuralın bulgu ürettiği yerlerdir.")
    only_flagged = st.checkbox("Yalnızca bulgu çıkan düğümleri ve üst dallarını göster", value=True, key="ast_only")
    st.code(tree_text(code, findings, only_flagged=only_flagged), language=None)


def _static_findings(code: str, findings: list[dict]) -> None:
    st.markdown("#### 2) Hangi kural hangi düğümde tetiklendi?")
    if findings:
        st.dataframe(finding_nodes(code, findings), hide_index=True)
        st.markdown("#### 3) Kategorilere göre dağılım")
        st.bar_chart(pd.Series(category_counts(findings), name="Bulgu"))
    else:
        st.success("Bu kodda bulgu çıkmadı.")


def _static_catalog(findings: list[dict]) -> None:
    st.markdown("#### 4) Kural kataloğu")
    rows = rule_table(findings)
    only_hits = st.checkbox("Yalnızca bu kodda tetiklenen kurallar", value=False, key="catalog_hits")
    shown = [r for r in rows if r["Bu kodda"] > 0] if only_hits else rows
    st.dataframe(shown, hide_index=True)
    st.caption(f"Toplam {len(rows)} kural. Her kuralın kısa açıklaması ve düzeltme önerisi tabloda yer alır.")


def _static_tab() -> None:
    _static_intro()
    code = _current_code()
    st.caption(f"Analiz edilen kod: **Hibrit İnceleme** sekmesindeki editör ({len(code.splitlines())} satır).")
    try:
        result = analyze(code)
    except ValueError as exc:
        st.error(str(exc))
        return
    if not result.valid:
        st.error("Geçersiz Python sözdizimi: " + result.findings[0].why)
        return
    cols = st.columns(4)
    cols[0].metric("Bulgu", len(result.findings))
    cols[1].metric("Sezgisel skor", result.metrics["score"])
    cols[2].metric("AST düğümü", result.metrics["ast_nodes"])
    cols[3].metric("Fonksiyon", result.metrics["functions"])
    _static_tree(code, result.issues)
    _static_findings(code, result.issues)
    _static_catalog(result.issues)


MODE_DOCKER = "Docker (izole, önerilen)"
MODE_LOCAL = "Yerel yedek (izole değil, yalnızca güvendiğiniz kod)"
DEMO_BEFORE = """def build(n):
    result = []
    for i in range(n):
        result = result + [i * 2]
    return result
"""
DEMO_AFTER = """def build(n):
    return [i * 2 for i in range(n)]
"""


def _dynamic_intro() -> None:
    st.subheader("Dinamik Analiz: kodu çalıştırarak ölçme")
    st.markdown(
        "Statik analiz bir şeyi **sorun diye işaretler**. Dinamik analiz ise düzeltmenin **gerçekten işe yarayıp "
        "yaramadığını kanıtlar**: iki sürümü aynı girdiyle çalıştırır ve ölçer.")
    st.markdown(
        "**Nasıl çalışır?**\n"
        "1. **Çıktı eşitliği:** Önce ve Sonra aynı girdiyle çalıştırılır; sonuçlar farklıysa ölçüm yapılmaz "
        "(yama davranışı bozmuş demektir).\n"
        "2. **Süre:** Isınma turlarından sonra seçtiğiniz sayıda tekrar edilir, medyan alınır.\n"
        "3. **Bellek:** Süreden ayrı turlarda `tracemalloc` ile en yüksek bellek ayırma ölçülür.")
    st.table(pd.DataFrame([
        {"Kriter": "Kod çalışır mı?", "Statik analiz": "Hayır, yalnızca AST", "Dinamik analiz": "Evet, ayrı süreçte"},
        {"Kriter": "Ne bulur?", "Statik analiz": "Güvenlik, kod kokusu, desen", "Dinamik analiz": "Süre, bellek, çıktı farkı"},
        {"Kriter": "Hız", "Statik analiz": "Anında", "Dinamik analiz": "Birkaç saniye"},
        {"Kriter": "Neyi göremez?", "Statik analiz": "Gerçek hız ve çalışma davranışı",
         "Dinamik analiz": "Yalnızca verdiğiniz girdi için geçerli"},
    ]).set_index("Kriter"))
    with st.expander("Güvenlik: iki çalışma modu"):
        st.table(pd.DataFrame([
            {"Önlem": "Ağ erişimi", "Docker modu": "Kapalı", "Yerel yedek mod": "Kapatılmaz"},
            {"Önlem": "Dosya sistemi", "Docker modu": "Salt-okunur", "Yerel yedek mod": "Kapatılmaz"},
            {"Önlem": "Yetkiler / kullanıcı", "Docker modu": "Tümü kapalı, root değil", "Yerel yedek mod": "Sizin yetkiniz"},
            {"Önlem": "Süre sınırı", "Docker modu": "Var", "Yerel yedek mod": "Var"},
            {"Önlem": "Bellek / CPU sınırı", "Docker modu": "256 MB, 1 CPU", "Yerel yedek mod": "Linux/macOS'ta var, Windows'ta yok"},
        ]).set_index("Önlem"))
        st.caption("Docker mükemmel bir güvenlik sınırı değildir. Yerel yedek mod ise gerçek bir izolasyon sağlamaz: "
                   "yalnızca kendi yazdığınız ya da güvendiğiniz kodla kullanın.")


def _docker_checklist() -> None:
    status = docker_status()
    steps = (("Docker komutu kurulu", status["cli"]), ("Docker servisi çalışıyor", status["daemon"]),
             ("Python imajı indirilmiş", status["image"]))
    cols = st.columns(3)
    for col, (label, ok) in zip(cols, steps):
        (col.success if ok else col.warning)(("✓ " if ok else "✗ ") + label)
    if status["daemon"] and not status["image"]:
        st.caption("İmaj ilk ölçümde otomatik indirilir (internet gerekir, birkaç dakika sürebilir).")
    if not status["daemon"]:
        st.caption("Docker hazır değilse aşağıdan **Yerel yedek** modunu seçebilirsiniz.")


def _use_review_versions() -> None:
    st.session_state["dyn_before"] = st.session_state.get("snapshot", "")
    st.session_state["dyn_after"] = st.session_state.get("hy_after") or st.session_state.get("after_edit", "")


def _load_demo() -> None:
    st.session_state["dyn_before"] = DEMO_BEFORE
    st.session_state["dyn_after"] = DEMO_AFTER
    st.session_state["bench_args"] = "[3000]"


def _dynamic_sources() -> tuple[str, str]:
    snapshot = st.session_state.get("snapshot", _current_code())
    st.session_state.setdefault("dyn_before", snapshot)
    st.session_state.setdefault("dyn_after", st.session_state.get("after_edit") or snapshot)
    b1, b2 = st.columns(2)
    b1.button("Hibrit İnceleme sekmesindeki sürümleri al", on_click=_use_review_versions)
    b2.button("Hazır örneği yükle (döngüde liste birleştirme)", on_click=_load_demo)
    left, right = st.columns(2)
    before = left.text_area("Önce sürümü", key="dyn_before", height=220)
    after = right.text_area("Sonra sürümü", key="dyn_after", height=220)
    return before, after


def _benchmark_inputs(before: str, after: str) -> dict | None:
    try:
        ast.parse(before)
        ast.parse(after)
    except SyntaxError:
        st.error("Sürümlerden birinde sözdizimi hatası var.")
        return None
    common = hybrid.common_functions(before, after)
    if not common:
        st.info("Ölçüm için iki sürümde de aynı isimli bir üst düzey fonksiyon veya Sınıf.metot olmalı.")
        return None
    function = st.selectbox("Ölçülecek fonksiyon", common, key="bench_fn")
    args_text = st.text_input("Konumsal argümanlar (JSON dizisi)", value="[]", key="bench_args")
    kwargs_text = st.text_input("İsimli argümanlar (JSON nesnesi)", value="{}", key="bench_kwargs")
    repeats = st.slider("Tekrar sayısı", 3, 40, 15, key="bench_repeats")
    try:
        args, kwargs = json.loads(args_text), json.loads(kwargs_text)
    except ValueError as exc:
        st.error(f"Geçersiz JSON: {exc}")
        return None
    return {"function": function, "args": args, "kwargs": kwargs, "repeats": repeats}


def _static_vs_dynamic(before: str, after: str, result: dict) -> None:
    """Hocaya gösterilecek özet: statik sonuç ile dinamik sonuç yan yana."""
    st.markdown("#### Statik ve dinamik sonuç yan yana")
    summary = summarize(result)
    effect = impact(before, after)
    rows = []
    if effect["valid"]:
        rows.append({"Katman": "Statik (AST)", "Soru": "Kod kalitesi iyileşti mi?",
                     "Sonuç": f"Skor {effect['score_before']} → {effect['score_after']}, "
                              f"{effect['resolved']} bulgu çözüldü, {effect['introduced']} yeni bulgu",
                     "Kanıt gücü": "Gösterge (kural tabanlı)"})
    speed = f"{summary['speedup']:.2f}×" if summary["speedup"] else "ölçülemedi"
    rows.append({"Katman": "Dinamik (çalıştırma)", "Soru": "Davranış aynı mı, daha hızlı mı?",
                 "Sonuç": f"Çıktılar eşleşti; hız oranı {speed} ({summary['time_verdict']})",
                 "Kanıt gücü": "Ölçüm (yalnızca bu girdi için)"})
    st.table(pd.DataFrame(rows).set_index("Katman"))


def _benchmark_result(result: dict, before: str = "", after: str = "") -> None:
    if not result.get("ok"):
        st.error(result.get("error", "Ölçüm başarısız"))
        if "before_outcome" in result:
            st.caption(f"Önce çıktısı: {result['before_outcome']} · Sonra çıktısı: {result['after_outcome']}")
        return
    summary = summarize(result)
    b, a = result["before"], result["after"]
    mode_text = "Docker (izole)" if result.get("mode", "docker") == "docker" else "Yerel yedek (izole değil)"
    st.success(f"Çıktılar eşleşti. Çalışma modu: {mode_text}.")
    c1, c2, c3 = st.columns(3)
    c1.metric("Önce (medyan)", f"{b['median_ms']:.4f} ms")
    c2.metric("Sonra (medyan)", f"{a['median_ms']:.4f} ms")
    c3.metric("Hız oranı (önce/sonra)", f"{summary['speedup']:.2f}×" if summary["speedup"] else "yok")
    m1, m2 = st.columns(2)
    m1.metric("Önce en yüksek bellek ayırma", f"{b['median_peak_bytes'] / 1024:.1f} KiB")
    m2.metric("Sonra en yüksek bellek ayırma", f"{a['median_peak_bytes'] / 1024:.1f} KiB")
    st.info(f"**Süre:** {summary['time_verdict']}. **Bellek:** {summary['memory_verdict']}. "
            "(%10'dan küçük farklar ölçüm gürültüsü sayılır.)")
    st.caption("Çıktılar yalnızca bu girdi için eşleşti. Süre ve bellek ayrı turlarda ölçülür. "
               "tracemalloc Python ayırmalarını sayar, işlem RSS'ini değil.")
    if before and after:
        _static_vs_dynamic(before, after, result)
    st.download_button("Ölçüm JSON'unu indir", json.dumps(result, indent=2, ensure_ascii=False),
                       file_name="benchmark.json")


def _dynamic_tab() -> None:
    _dynamic_intro()
    _docker_checklist()
    before, after = _dynamic_sources()
    settings = _benchmark_inputs(before, after)
    if settings is None:
        return
    mode_label = st.selectbox("Çalışma modu", [MODE_DOCKER, MODE_LOCAL], key="bench_mode")
    mode = "docker" if mode_label == MODE_DOCKER else "yerel"
    if mode == "docker":
        consent_text, button_text = "Kodun Docker içinde çalıştırılacağını anlıyorum", "İzole ölçümü başlat"
    else:
        st.warning("Yerel yedek mod kodu bu bilgisayarda **izole olmadan** çalıştırır (ağ ve dosya erişimi açıktır). "
                   "Yalnızca kendi yazdığınız ya da tamamen güvendiğiniz kodla kullanın.")
        consent_text = "Kodun bu bilgisayarda izole olmadan çalışacağını ve güvendiğim bir kod olduğunu anlıyorum"
        button_text = "Yerel ölçümü başlat"
    consent = st.checkbox(consent_text, key="bench_consent")
    if st.button(button_text, disabled=not consent, key="bench_run"):
        with st.spinner("Çalışıyor (Docker modunda ilk çalıştırmada imaj indirilebilir)..."):
            st.session_state["bench_result"] = benchmark(
                before, after, settings["function"], settings["args"], settings["kwargs"],
                BenchmarkOptions(repeats=settings["repeats"], mode=mode))
            st.session_state["bench_sources"] = (before, after)
    if st.session_state.get("bench_result"):
        pair = st.session_state.get("bench_sources", ("", ""))
        _benchmark_result(st.session_state["bench_result"], *pair)


def _llm_settings() -> llm.Settings:
    ss = st.session_state
    return llm.Settings(provider=ss.get("llm_provider", "Anthropic Claude"), model=ss.get("llm_model_name", ""),
                        api_key=ss.get("llm_key", ""))


def _llm_intro() -> None:
    st.subheader("LLM katmanı: yapay zekâ ile anlama")
    st.markdown(
        "Statik analiz kuralları bilir ama **kodun ne yapmaya çalıştığını anlamaz**. LLM katmanı, **tek bir çağrıda** "
        "dört iş yapar:\n\n"
        "1. **AST bulgularını doğrular ya da eler** (onayla / yanlış pozitif / bağlama bağlı, gerekçesiyle). "
        "Elenen bulgu silinmez, gri ve gerekçeli kalır.\n"
        "2. **Bulguları bu koda özgü açıklar** (kısa Türkçe, neden + nasıl düzelir) ve **AST'nin kaçırdığı anlamsal "
        "sorunları** *doğrulanmadı* etiketiyle ekler.\n"
        "3. **Düzeltilmiş kod önerir** (kuralların resmi düzeltme önerilerine uymaya çalışır).\n"
        "4. **Test girdileri önerir** (sınır, tipik ve orta büyüklükte girdi); dinamik ölçüm bunları kullanır.")
    with st.expander("Güvence zinciri: LLM'e neden körü körüne güvenmiyoruz?", expanded=True):
        st.markdown(
            "LLM hata yapabilir ve uydurabilir. Bu yüzden **söylediği her şey doğrulanır**:\n\n"
            "- **Doğrulama/eleme ve açıklama:** yalnızca motorun gerçekten bulduğu (kural, satır) çiftleri için kabul edilir; "
            "uydurmalar atılır. Eleme kararı gerekçesiz kabul edilmez; elenen bulgu silinmez.\n"
            "- **Ek (kaçırılan) sorun:** satır ve alıntı gerçek koda uymalıdır; uymazsa atılır. Kabul edilen ek sorun "
            "*doğrulanmadı* etiketiyle kalır, kesin bulgu sayılmaz.\n"
            "- **Düzeltme:** geçerli Python olmalı, adlar korunmalı, bulgular azalmalı, yeni bulgu doğmamalı (**statik doğrulama**).\n"
            "- **Test girdisi ve fonksiyon adı:** JSON olarak geçerli olmalı, fonksiyon iki sürümde de bulunmalı. "
            "Doğru çıktıyı LLM'in bilmesi gerekmez: **Önce sürümü referanstır**, Sonra'nın çıktısı onunla karşılaştırılır.\n"
            "- **Davranış ve hız:** LLM'e sorulmaz, **çalıştırılarak ölçülür** (Docker ya da yerel yedek mod).\n\n"
            "Zincir: **LLM önerir → AST doğrular → çalıştırma ölçer.**")


def _llm_connection() -> tuple[llm.Settings, bool]:
    with st.expander("Bağlantı ayarları", expanded=not _llm_settings().resolved_key()):
        names = list(llm.PROVIDERS)
        st.selectbox("Sağlayıcı", names, key="llm_provider")
        st.text_input("API anahtarı (boşsa llm_api_key.txt veya ortam değişkeni kullanılır)", type="password",
                      key="llm_key")
        source = _llm_settings().key_source()
        if source != "yok":
            st.caption(f"Etkin anahtar kaynağı: **{source}**.")
        st.text_input("Model adı (boşsa varsayılan)", key="llm_model_name",
                      help="Model adları sık değişir. Çalışmazsa 'Modelleri listele' ile geçerli bir ad seçin.")
        if st.button("Modelleri listele", key="llm_list_btn"):
            try:
                st.session_state["llm_models"] = llm.list_models(_llm_settings())
            except llm.LLMError as exc:
                st.error(str(exc))
        models = st.session_state.get("llm_models")
        if models:
            st.caption("Anahtarınızın kullanabildiği modeller (birini yukarıdaki kutuya yazın):")
            st.code(", ".join(models), language=None)
    live = st.toggle("Canlı çağrı yap (kapalıysa önce kayıtlı yanıt kullanılır)", value=True, key="llm_live")
    st.caption("Ücretsiz katmanda gönderilen kod Google tarafından ürün geliştirmede kullanılabilir. "
               "Gizli ya da özel kod göndermeyin; örnek veya kendi proje kodunuzla kullanın.")
    st.caption("**Kota:** ücretsiz katmanda model başına yaklaşık dakikada 5, günde 20 istek vardır. Hibrit inceleme düğmesi 1 istektir. "
               "Sunumdan önce örnek kodla bir kez çalıştırın; aynı kodla tekrar çağrıda 'Canlı çağrı' kapalıysa "
               "kayıtlı yanıt kullanılır ve kota harcanmaz.")
    return _llm_settings(), live


def _llm_badge(outcome: dict) -> None:
    if outcome["source"] == "canlı":
        st.caption(f"Canlı yanıt · model: {outcome['model']}")
        if outcome.get("requested") and outcome["requested"] != outcome["model"]:
            st.info(f"Seçilen model ({outcome['requested']}) yoğundu; yedek model kullanıldı: {outcome['model']}.")
    else:
        st.warning(f"Kayıtlı yanıt gösteriliyor (canlı çağrı yapılmadı). Model: {outcome['model']}")


def _llm_run(name: str, func, code: str, findings: list[dict], settings: llm.Settings, live: bool) -> bool:
    """LLM görevini çalıştırır, sonucu oturuma yazar. Başarılıysa True, hata ekrana yazılırsa False."""
    try:
        with st.spinner("LLM çalışıyor..."):
            outcome = func(code, findings, settings, live=live)
    except llm.LLMError as exc:
        st.error(str(exc))
        return False
    st.session_state[name] = {"data": outcome.data, "source": outcome.source, "model": outcome.model, "code": code,
                              "requested": settings.resolved_model()}
    return True


def _llm_fresh(name: str, code: str) -> dict | None:
    stored = st.session_state.get(name)
    if not stored:
        return None
    if stored["code"] != code:
        st.warning("Kod değişti; bu sonuç eski kod içindi. Yeniden çalıştırın.")
        return None
    return stored


STATUS_TR = {"ast_overlap": "AST ile örtüşüyor", "unverified": "Doğrulanmadı (öneri)"}


def _project_opt_controls(files: list[dict], sources: dict[str, str]) -> None:
    st.markdown("#### Proje Çapında Hibrit Optimizasyon (AST + LLM)")
    graph = build_graph(sources)
    plan = project_hybrid.select_targets(files, graph)
    if not plan["targets"]:
        st.info("Optimize edilecek düzeltilebilir bulgu içeren uygun dosya bulunamadı.")
        return
    default_paths = [t["path"] for t in plan["targets"]]
    chosen = st.multiselect("Optimize edilecek dosyalar (bağımlılık sırasıyla işlenir)",
                            default_paths, default=default_paths, key="proj_targets")
    if plan["skipped"]:
        with st.expander(f"Atlanan / temiz dosyalar ({len(plan['skipped'])})"):
            st.dataframe(plan["skipped"], hide_index=True)
    settings = _llm_settings()
    if not settings.resolved_key():
        st.info("Proje optimizasyonu için proje köküne `llm_api_key.txt` koyun veya Hibrit İnceleme sekmesinden "
                "API anahtarı girin.")
    c1, c2 = st.columns(2)
    live = c1.toggle("Canlı çağrı yap", value=True, key="proj_live")
    rounds = c2.slider("Hata durumunda yeniden deneme turu", 0, 2, 1, key="proj_rounds")
    consent = st.checkbox("Seçili dosyaların ve bağımlılık özetlerinin LLM'e gönderileceğini anlıyorum",
                          key="proj_consent")
    ready = bool(settings.resolved_key()) and consent and bool(chosen)
    if st.button("Seçili Dosyaları İlişkileri Bozmadan Optimize Et", type="primary",
                 disabled=not ready, key="proj_opt_btn"):
        bar = st.progress(0.0, text="Başlıyor...")
        opts = project_hybrid.OptimizeOptions(live=live, refine_rounds=rounds)

        def step(idx: int, total: int, path: str) -> None:
            bar.progress(idx / total, text=f"{idx}/{total}: {path}")

        outcome = project_hybrid.optimize_project(sources, chosen, settings, options=opts, on_progress=step)
        bar.empty()
        st.session_state["proj_opt"] = outcome


def _project_opt_file_card(res: dict) -> None:
    badge = {"optimize_edildi": "✓ Optimize edildi", "degisiklik_yok": "• Değişiklik yok",
             "reddedildi": "✗ Reddedildi (orijinal korundu)", "hata": "! Hata"}[res["status"]]
    with st.expander(f"{badge} · {res['path']} ({res['source']} · {res['model']})"):
        if res["error"]:
            st.error(res["error"])
            return
        if res["changes"]:
            st.write("**Değişiklikler:** " + "; ".join(res["changes"]))
        if res["explanations"]:
            with st.expander(f"LLM bulgu kararları ({len(res['explanations'])})"):
                for key, note in res["explanations"].items():
                    verdict = note.get("karar") or "açıklama"
                    st.markdown(f"- **{key}** (`{verdict}`): {note.get('gerekce') or note.get('neden', '')}")
        if res["verification"]:
            _check_table(res["verification"])
        if res["candidate"] and res["candidate"].strip() != res["before"].strip():
            before_issues = analyze(res["before"]).issues
            cand_res = analyze(res["candidate"])
            cand_issues = cand_res.issues if cand_res.valid else []
            lines = max(len(res["before"].splitlines()), len(res["candidate"].splitlines()))
            components.html(render_side_by_side(res["before"], res["candidate"], before_issues, cand_issues),
                            height=min(600, max(220, 100 + lines * 23)), scrolling=True)


def _project_dynamic_summary(dyn: dict) -> None:
    if not dyn.get("measurable"):
        st.info(dyn.get("reason") or dyn.get("error", "Ölçüm yapılamadı."))
        return
    if dyn.get("error"):
        st.error(dyn["error"])
        return
    (st.success if dyn["ok"] else st.error)(dyn["verdict"])
    b, a = dyn["before"], dyn["after"]
    c1, c2, c3 = st.columns(3)
    c1.metric("Önce testler", f"{b['tests_run'] - b['failures'] - b['errors']}/{b['tests_run']}",
              f"{b['duration_ms']:.1f} ms")
    c2.metric("Sonra testler", f"{a['tests_run'] - a['failures'] - a['errors']}/{a['tests_run']}",
              f"{a['duration_ms']:.1f} ms")
    c3.metric("Hız oranı", f"{dyn['speedup']:.2f}×" if dyn.get("speedup") else "–")
    if dyn.get("regression") and a.get("output"):
        with st.expander("Kırılan test çıktısı"):
            st.code(a["output"], language=None)


def _project_dynamic_panel(outcome: dict, raw_zip: bytes) -> None:
    st.markdown("#### Proje Düzeyinde Dinamik Doğrulama (Test Koşucusu)")
    test_files = project_benchmark.has_project_tests(outcome["before_sources"])
    if not test_files:
        st.info("Bu ZIP projesinde `test_*.py` / `*_test.py` test dosyası yok; proje düzeyinde davranış testi "
                "koşturulamadı. Tek sınıf/fonksiyon ölçümü için **Hibrit İnceleme** sekmesini kullanabilirsiniz.")
        return
    st.caption(f"Bulunan test dosyaları ({len(test_files)}): " + ", ".join(test_files[:6]))
    status = docker_status()
    mode_label = st.selectbox("Test koşum modu", [MODE_DOCKER, MODE_LOCAL], index=0 if status["daemon"] else 1,
                              key="proj_dyn_mode")
    mode = "docker" if mode_label == MODE_DOCKER else "yerel"
    if mode == "yerel":
        st.warning("Yerel yedek mod proje testlerini izole olmadan çalıştırır.")
    consent = st.checkbox("Proje testlerinin Önce ve Sonra sürümlerinde çalıştırılacağını anlıyorum",
                          key="proj_dyn_consent")
    if st.button("Proje Testleriyle Dinamik Doğrula", disabled=not consent, key="proj_dyn_btn"):
        with st.spinner("Proje testleri Önce ve Sonra sürümlerinde çalıştırılıyor..."):
            st.session_state["proj_dyn"] = project_benchmark.benchmark_project_tests(
                outcome["before_sources"], outcome["after_sources"],
                original_zip=raw_zip, options=BenchmarkOptions(mode=mode, timeout=60))
    dyn = st.session_state.get("proj_dyn")
    if dyn:
        _project_dynamic_summary(dyn)


def _project_opt_results(raw_zip: bytes) -> None:
    outcome = st.session_state.get("proj_opt")
    if not outcome:
        return
    s = outcome["summary"]
    cols = st.columns(4)
    cols[0].metric("Optimize edilen", f"{s['optimize_edildi']}/{s['targeted']}")
    cols[1].metric("Toplam bulgu", f"{s['findings_before']} → {s['findings_after']}",
                   delta=-s["resolved"], delta_color="inverse")
    cols[2].metric("Reddedilen (korundu)", s["reddedildi"])
    cols[3].metric("Kırık referans", f"{s['broken_refs_before']} → {s['broken_refs_after']}")
    for res in outcome["results"]:
        _project_opt_file_card(res)
    zip_bytes = project_hybrid.build_optimized_zip(raw_zip, outcome["after_sources"])
    st.download_button("Optimize Edilmiş Projeyi İndir (.zip)", zip_bytes,
                       file_name="optimized_project.zip", mime="application/zip")
    st.download_button("Proje Hibrit Raporunu İndir (.json)", project_hybrid.project_hybrid_report(outcome),
                       file_name="project_hybrid_report.json", mime="application/json")
    _project_dynamic_panel(outcome, raw_zip)


def _project_tab() -> None:
    st.write("Bir Python projesinin ZIP dosyasını yükleyin. Dosyalar statik olarak incelenir; "
             "`__pycache__`, sanal ortamlar ve `.git` atlanır.")
    archive = st.file_uploader("Proje ZIP dosyası", type=["zip"], key="project_zip")
    if archive is not None and st.button("Projeyi tara", key="proj_scan_btn"):
        try:
            raw = archive.getvalue()
            files = scan_archive(raw)
        except ValueError as exc:
            st.error(str(exc))
            return
        st.session_state["proj_scan"] = {"name": archive.name, "bytes": raw, "files": files}
        st.session_state.pop("proj_opt", None)
        st.session_state.pop("proj_dyn", None)
    scan = st.session_state.get("proj_scan")
    if not scan:
        return
    files = scan["files"]
    summary = project_summary(files)
    cols = st.columns(4)
    cols[0].metric("İncelenen dosya", f"{summary['analyzed_files']}/{summary['files']}")
    cols[1].metric("Bulgu", summary["issues"])
    cols[2].metric("Yüksek öncelik", summary["high_priority"])
    cols[3].metric("Sözdizimi hatalı dosya", summary["syntax_error_files"])
    st.dataframe([{k: v for k, v in f.items() if k in ("file", "line", "rule", "severity", "category", "message")}
                  for f in summary["findings"]], hide_index=True)
    entries = analyzed(files)
    st.download_button("SARIF indir", to_sarif(entries), file_name="results.sarif.json")
    st.download_button("JSON indir", to_json(entries), file_name="project_review.json")
    _project_graph_view(files)
    sources = {f["path"]: f["source"] for f in files if f.get("source") and f.get("error") is None}
    if sources:
        _project_opt_controls(files, sources)
        _project_opt_results(scan["bytes"])


def _project_graph_view(files: list[dict]) -> None:
    sources = {f["path"]: f["source"] for f in files if f.get("source") and f.get("error") is None}
    if not sources:
        return
    graph = build_graph(sources)
    st.markdown("#### Proje Bağımlılık ve Sözleşme Haritası")
    c1, c2, c3 = st.columns(3)
    c1.metric("İç bağımlılık", sum(len(v) for v in graph["dependencies"].values()))
    c2.metric("Döngüsel bağımlılık", len(graph["cycles"]))
    c3.metric("Kırık referans / imza", len(graph["broken_refs"]))
    if graph["cycles"]:
        st.warning("Döngüsel bağımlılıklar: " + " | ".join(" → ".join(c) for c in graph["cycles"]))
    if graph["broken_refs"]:
        st.error("Dosyalar arası kırık import veya imza uyuşmazlığı bulundu:")
        st.dataframe(graph["broken_refs"], hide_index=True)
    with st.expander("Bağımlılık haritası ve optimizasyon sırası"):
        rows = []
        for idx, path in enumerate(graph["order"], 1):
            c = graph["contracts"][path]
            rows.append({
                "Sıra": idx, "Dosya": path,
                "İçe aktardıkları": ", ".join(graph["dependencies"][path]) or "–",
                "Kullanan dosyalar": ", ".join(graph["dependents"][path]) or "–",
                "Fonksiyon / Sınıf": f"{len(c['functions'])} / {len(c['classes'])}",
            })
        st.dataframe(rows, hide_index=True)


def _comparison_rows(pair: dict) -> list[dict]:
    rows = []
    for key, name in (("defect_density", "Kusur yoğunluğu"), ("ai_indicator_density", "YZ göstergesi yoğunluğu")):
        stat = pair[key]
        if stat["computable"]:
            rows.append({"Ölçüt": name, "Ortalama fark (a-b)": stat["mean_difference"], "%95 GA": str(stat["ci95"]),
                         "Mann-Whitney p": stat["p_value"], "Bonferroni p": stat["p_adjusted_bonferroni"],
                         "Cliff's delta": stat["cliffs_delta"],
                         "Etki büyüklüğü": EFFECT_TR.get(stat["effect_size"], stat["effect_size"])})
        else:
            rows.append({"Ölçüt": name, "Ortalama fark (a-b)": stat["reason"]})
    return rows


def _label_summary(result: dict) -> None:
    names = {"samples": "Örnek", "valid_samples": "Geçerli örnek", "syntax_errors": "Sözdizimi hatası",
             "syntax_error_rate": "Hata oranı", "nonblank_lines": "Boş olmayan satır", "findings": "Bulgu",
             "pooled_findings_per_100_lines": "100 satırda bulgu", "mean_defect_density": "Ort. kusur yoğunluğu",
             "mean_ai_indicator_density": "Ort. YZ göstergesi yoğunluğu"}
    st.markdown("**Etiket özeti**")
    st.dataframe([{"Etiket": k, **{names.get(n, n): v for n, v in s.items() if n != "category_counts"}}
                  for k, s in result["labels"].items()], hide_index=True)


def _dataset_tab() -> None:
    st.write("`label,code` (veya `etiket,kod`) sütunlu bir CSV yükleyin; her satır bir örnektir (bkz. "
             "`data/example_dataset.csv`). `human` ve `ai` gibi kaynağı belgelenmiş etiketler kullanın.")
    upload = st.file_uploader("Veri seti CSV", type=["csv"], key="dataset")
    if upload is None or not st.button("Veri setini değerlendir"):
        return
    if upload.size > 5_000_000:
        st.error("CSV en fazla 5 MB olabilir")
        return
    try:
        result = evaluate_dataset(load_dataset(upload.getvalue()))
    except ValueError as exc:
        st.error(str(exc))
        return
    for warning in result["warnings"]:
        st.warning(warning)
    _label_summary(result)
    for pair in result["comparisons"]:
        st.markdown(f"**{pair['a']} ve {pair['b']}** (n = {pair['n_a']} / {pair['n_b']})")
        st.dataframe(_comparison_rows(pair), hide_index=True)
        st.caption(f"Sözdizimi hata oranı farkı (Fisher exact p): {pair['syntax_error_fisher_p']}")
    st.download_button("Değerlendirme JSON'unu indir", json.dumps(result, indent=2, ensure_ascii=False),
                       file_name="evaluation.json")


def _evaluation_tab() -> None:
    st.write("Her kuralın kesinlik (precision) ve duyarlılık (recall) değeri, "
             "`quality_studio/ground_truth.py` içindeki elle etiketli kod parçalarına göre ölçülür.")
    if not st.button("Kural değerlendirmesini çalıştır"):
        return
    report = evaluate()
    micro = report["micro"]
    cols = st.columns(4)
    cols[0].metric("Vaka", report["cases"])
    cols[1].metric("Kesinlik (precision)", micro["precision"])
    cols[2].metric("Duyarlılık (recall)", micro["recall"])
    cols[3].metric("F1", micro["f1"])
    st.caption(f"%95 GA: kesinlik {micro['precision_ci95']}, duyarlılık {micro['recall_ci95']}. " + report["caveat"])
    st.dataframe([{"kural": rule, **row} for rule, row in report["rules"].items()], hide_index=True)
    if report["mismatches"]:
        st.markdown("**Etiketler ile motor arasındaki farklar**")
        st.dataframe(report["mismatches"], hide_index=True)


BADGE_COLOR = {"ok": "green", "warn": "orange", "fail": "red", "na": "gray"}
BADGE_MARK = {"ok": "✓", "warn": "!", "fail": "✗", "na": "–"}
DEFAULT_CASES = '[{"etiket": "tipik", "args": [10], "kwargs": {}}]'
SPINNER_TEXT = "Çalışıyor (Docker modunda ilk çalıştırmada imaj indirilebilir)..."


BADGE_LEGEND = (
    "- **Statik:** AST kuralı bulguyu kodu çalıştırmadan buldu. Düzeltmeden sonra kod yeniden analiz edilir; "
    "bulgu artık yoksa *çözüldü* sayılır.\n"
    "- **LLM:** bulguyu bu kod bağlamında *onayladı*, *eledi (yanlış pozitif)* ya da *bağlama bağlı* dedi ve koda özgü "
    "açıkladı. Yalnızca motorun gerçekten bulduğu (kural, satır) çiftleri kabul edilir; eleme gerekçesizse atılır.\n"
    "- **Dinamik:** iki sürüm aynı girdilerle çalıştırıldı. Bir bulgunun *giderildiğini* kanıtlamaz; "
    "**davranışın korunduğunu** ve **hızın değiştiğini** gösterir, yalnızca denenen girdiler için.\n"
    "- ✓ çözüldü/doğrulandı · ⊘ LLM eledi (silinmez, gerekçesiyle durur) · • açık · ✗ reddedildi · "
    "! dikkat · – yapılmadı ya da yapılamadı"
)
# Bu bölümdeki widget'lar, kod geçici olarak geçersizken (ör. yazım sırasında sözdizimi hatası) çizilmez.
# Anahtar, sağlayıcı ve onay kutuları o turlarda silinmesin diye durumları her turda yeniden yazılır.
HYBRID_KEPT_STATE = ("hy_after", "hy_cases", "llm_key", "llm_provider", "llm_model_name", "llm_live", "llm_consent",
                     "hy_show_elim", "hy_mode", "hy_consent", "hy_repeats", "hy_allow_change", "hy_rounds")
VERDICT_TAG = {"onayla": "LLM onayladı", "yanlis_pozitif": "LLM eledi", "baglama_bagli": "bağlama bağlı"}


def _hybrid_intro() -> None:
    st.subheader("Hibrit İnceleme: AST bulur, LLM doğrular, çalıştırma ölçer")
    st.markdown("Yukarıdan aşağıya beş bölüm: **1) AST bulguları → 2) LLM doğrulama ve açıklama → "
                "3) Önerileri uygula (Önce | Sonra) → 4) Dinamik analiz → 5) Karar kartı.** "
                "Her bulgu kartında hangi katmanın neyi doğruladığı rozetle gösterilir.")
    with st.expander("Rozetler ve işaretler ne anlama gelir?"):
        st.markdown(BADGE_LEGEND)


def _badge_lines(badges: list[dict]) -> None:
    for badge in badges:
        color, mark = BADGE_COLOR[badge["status"]], BADGE_MARK[badge["status"]]
        st.markdown(f":{color}[**{badge['layer']} {mark}**] {badge['text']}")


def _md_safe(text: str) -> str:
    """Renkli metin yönergesini (:renk[...]) bozmasın diye köşeli parantezleri kaçırır."""
    return str(text).replace("[", "\\[").replace("]", "\\]")


def _llm_note_block(card: dict) -> None:
    """Kartta LLM'in kararı ve koda özel açıklaması. Elenen bulgu gri ve gerekçeli gösterilir."""
    note, verdict = card["note"], card["verdict"]
    if not note:
        return
    if verdict == "yanlis_pozitif":
        st.markdown(f":gray[**LLM bu bulguyu eledi (yanlış pozitif):** {_md_safe(note['gerekce'])}]")
        st.caption("Bulgu silinmedi: AST sonucu ve skoru aynen duruyor; eleme yalnızca LLM görüşüdür.")
        if card["risky_elimination"]:
            st.warning("Yüksek önemli bir bulgu elendi. Gerekçeyi kendiniz kontrol edin; yanlış eleme gerçek bir "
                       "açığı gizleyebilir.")
        return
    if verdict == "baglama_bagli":
        st.markdown(f":orange[**Bağlama bağlı:** {_md_safe(note['gerekce'])}]")
    elif verdict == "onayla" and note.get("gerekce"):
        st.markdown(f":green[**LLM onayladı:** {_md_safe(note['gerekce'])}]")
    text = f"**LLM açıklaması (bu koda özgü)**\n\n{note['neden']}"
    if note.get("duzeltme"):
        text += f"\n\n**Öneri:** {note['duzeltme']}"
    st.info(text)


def _hybrid_card(card: dict) -> None:
    f = card["finding"]
    tag = f" · {VERDICT_TAG[card['verdict']]}" if card["verdict"] else ""
    title = (f"{hybrid.card_marker(card)} {_severity_tr(f['severity']).upper()} · {f['rule']} · S{f['line']} · "
             f"{f['message']}{tag}")
    with st.expander(title):
        cwe = f" · {f['cwe']}" if f.get("cwe") else ""
        st.write(f"**{_category_tr(f['category'])}** · güven: {CONFIDENCE_TR.get(f['confidence'], f['confidence'])}{cwe}")
        st.write("**Neden sorun?**", f["why"])
        st.write("**Nasıl düzelir?**", f["fix"])
        _llm_note_block(card)
        _badge_lines(card["badges"])


def _llm_code_view(code: str, findings: list[dict], cards: list[dict], review: dict) -> None:
    """Kodun üstünde LLM'in kararları: onay, eleme (gri), bağlama bağlı ve kaçırılan sorunlar satırın altında."""
    st.markdown("##### Kodun üstünde LLM kararları")
    notes = hybrid.code_annotations(cards, review["data"].get("ek_sorunlar"))
    if not notes:
        st.caption("LLM'den koda iliştirilecek bir not gelmedi.")
        return
    st.caption("Her bulgunun altında LLM'in kararı ve koda özel açıklaması görünür. Elenen satır gri ve soluk gösterilir "
               "(silinmez). Mor notlar AST'nin kaçırdığı, doğrulanmamış LLM önerileridir.")
    height = min(900, max(260, 110 + len(code.splitlines()) * 23 + len(notes) * 62))
    components.html(render_code(code, findings, annotations=notes), height=height, scrolling=True)


def _hybrid_cards(cards: list[dict]) -> None:
    if not cards:
        st.success("Açık kurallardan bulgu çıkmadı. Bu, kodun güvenli veya doğru olduğunu garanti etmez.")
        return
    categories = sorted({c["finding"]["category"] for c in cards})
    left, right = st.columns(2)
    chosen_categories = left.multiselect("Kategoriler", categories, default=categories, format_func=_category_tr)
    chosen_severities = right.multiselect("Önem", SEVERITIES, default=SEVERITIES, format_func=_severity_tr)
    show_eliminated = st.checkbox("LLM'in elediği bulguları da göster (gri, gerekçeli)", value=True, key="hy_show_elim")
    st.caption("İşaretler: ✓ düzeltmede çözüldü · ⊘ LLM eledi · • açık · ✗ dinamik ölçüm düzeltmeyi reddetti.")
    visible = [c for c in cards if c["finding"]["category"] in chosen_categories
               and c["finding"]["severity"] in chosen_severities]
    for card in visible:
        if card["verdict"] != "yanlis_pozitif":
            _hybrid_card(card)
    eliminated = [c for c in visible if c["verdict"] == "yanlis_pozitif"]
    if eliminated and show_eliminated:
        st.markdown("##### Elenen bulgular (LLM yanlış pozitif dedi; silinmedi)")
        for card in eliminated:
            _hybrid_card(card)


def _verdict_overview(cards: list[dict], result) -> None:
    """LLM kararlarının özeti ve elemenin skora etkisi (AST skoru değişmez, 'elemeden sonra' ayrı gösterilir)."""
    summary = hybrid.verdict_summary(cards, result.metrics["nonblank_lines"])
    cols = st.columns(5)
    cols[0].metric("AST bulgusu", summary["toplam"])
    cols[1].metric("LLM onayladı", summary["onayla"])
    cols[2].metric("Bağlama bağlı", summary["baglama_bagli"])
    cols[3].metric("LLM eledi", summary["yanlis_pozitif"])
    cols[4].metric("Karar gelmedi", summary["karar_yok"])
    if summary["gonderilmedi"]:
        st.caption(f"{summary['gonderilmedi']} bulgu LLM'e gönderilmedi (YZ göstergeleri ya da çağrı başına "
                   f"{llm.MAX_FINDINGS_PER_CALL} bulgu sınırı); bunlar 'Karar gelmedi' sayısına girmez.")
    st.caption(f"Sezgisel skor: AST sonucu **{summary['skor_ast']}** · LLM elemesinden sonra **{summary['skor_llm_sonrasi']}**. "
               "Eleme LLM görüşüdür; AST skoru ve bulgular değiştirilmez. 'Karar gelmedi': YZ göstergeleri LLM'e "
               "gönderilmez, ayrıca modelin yanıtlamadığı ya da gerekçesiz bulduğumuz kararlar.")
    if summary["riskli_eleme"]:
        st.warning(f"{summary['riskli_eleme']} yüksek önemli bulgu elendi: gerekçelerini kendiniz kontrol edin.")


def _hybrid_extra_issues(review: dict) -> None:
    """AST'nin kaçırdığı, LLM'in eklediği anlamsal sorunlar. Kesin bulgu sayılmaz."""
    data = review["data"]
    extras = data.get("ek_sorunlar") or []
    st.markdown("##### AST'nin kaçırdığı anlamsal sorunlar (LLM)")
    if extras:
        st.dataframe([{"Satır": r["line"], "Kategori": _category_tr(r["category"]), "Başlık": r["title"],
                       "Neden": r["why"], "Öneri": r["fix"], "Durum": STATUS_TR[r["status"]],
                       "Örtüşen kural": ", ".join(r["ast_rules"])} for r in extras], hide_index=True)
        st.caption("**Doğrulanmadı (öneri):** LLM'in görüşü; statik kurallar teyit edemedi. Kesin bulgu sayılmaz, skora "
                   "girmez. Satır ve alıntı gerçek koda uyduğu için listelendi.")
    else:
        st.caption("LLM ek bir sorun eklemedi (ya da eklediği kayıtlar gerçek koda uymadığı için atıldı).")
    if data.get("reddedilen_ek"):
        st.caption(f"{data['reddedilen_ek']} ek sorun atıldı: alıntı gerçek koda uymuyordu.")


def _hybrid_analysis():
    """Bölüm 1: kod girişi ve statik analiz. (kod, sonuç) döndürür; sonuç yoksa None."""
    st.markdown("#### 1) Statik analiz: AST bulguları")
    code = _load_editor()
    live = st.toggle("Canlı analiz (düzenledikçe yeniden analiz et)", value=True, key="live_analysis")
    stale = "snapshot" in st.session_state and st.session_state["snapshot"] != code
    if (st.button("Kodu analiz et", type="primary") or (live and stale)) and not _run_analysis(code):
        return code, None
    result = st.session_state.get("result")
    if result is None:
        st.info("Başlamak için **Kodu analiz et** düğmesine basın.")
        return code, None
    snapshot = st.session_state["snapshot"]
    if snapshot != code:
        st.warning("Editör son analizden sonra değişti; yenilemek için tekrar analiz edin.")
    if not result.valid:
        st.error("Geçersiz Python sözdizimi: " + result.findings[0].why)
        return snapshot, None
    return snapshot, result


def _ast_section(snapshot: str, result) -> None:
    """Bölüm 1'in devamı: metrikler, işaretli kod ve AST bulgu tablosu (karar ve açıklama 2. bölümde)."""
    _summary_metrics(result)
    _code_viewer(snapshot, result.issues)
    if result.findings:
        st.dataframe([{"Satır": f["line"], "Kural": f["rule"], "Kategori": _category_tr(f["category"]),
                       "Önem": _severity_tr(f["severity"]), "Bulgu": f["message"]} for f in result.issues],
                     hide_index=True)
        st.caption("Bu tablo yalnızca AST'nin bulduklarıdır. Aşağıda LLM her birini doğrular ya da eler.")


def _hybrid_run(code: str, findings: list[dict], settings: llm.Settings, live: bool) -> bool:
    """Tek LLM çağrısı; başarılıysa Sonra sürümünü ve test girdilerini düzenleme kutularına yazar."""
    if not _llm_run("hy_review", hybrid.review_and_fix, code, findings, settings, live):
        return False
    data = st.session_state["hy_review"]["data"]
    if data.get("kod"):
        st.session_state["hy_after"] = data["kod"]
        st.session_state["hy_after_for"] = code
    if data["test_girdileri"]:
        st.session_state["hy_cases"] = hybrid.cases_to_text(data["test_girdileri"])
    return True


def _hybrid_review_notes(review: dict) -> None:
    _llm_badge(review)
    data = review["data"]
    rejected, rejected_verdicts, rejected_tests = (data.get("reddedilen", 0), data.get("reddedilen_karar", 0),
                                                   data.get("reddedilen_test", 0))
    if rejected or rejected_verdicts or rejected_tests:
        st.caption(f"Doğrulamadan geçemeyen {rejected} açıklama, {rejected_verdicts} karar (geçersiz ya da gerekçesiz) "
                   f"ve {rejected_tests} test girdisi atıldı (modelin uydurduğu kural/satır, gerekçesiz eleme ya da "
                   "geçersiz JSON).")
    if data.get("degisiklik_yok"):
        st.info("LLM kodda değişiklik önermedi (bulguların tümü elenmiş ya da kod aynı kalmış olabilir). "
                "Elenen bulgulara dokunulmaz.")
    elif data["kod"] is None:
        st.warning("Model bu kez düzeltilmiş kod döndürmedi; karar ve açıklamalar yine de bulgu kartlarında görünür.")


def _quick_patches(snapshot: str) -> None:
    with st.expander("Kural tabanlı hızlı yamalar (LLM'siz, üç basit dönüşüm)"):
        patched = _patch_panel(snapshot, st.session_state["patches"])
        if patched is not None:
            st.session_state["hy_after"] = patched
            st.session_state["hy_after_for"] = snapshot
            st.rerun()


def _hybrid_llm_step(snapshot: str, findings: list[dict], settings: llm.Settings, live: bool, review) -> bool:
    """Bölüm 2'nin düğmesi. Düğme kullanılabilir durumdaysa True döndürür."""
    st.caption("Tek çağrı (1 istek): LLM her AST bulgusunu bu kod bağlamında **doğrular ya da eler**, koda özel açıklar, "
               "AST'nin kaçırdığı anlamsal sorunları ekler; ayrıca düzeltilmiş kod ve test girdisi önerir. "
               "Anahtarsız da statik ve dinamik katmanlar çalışır.")
    has_key = bool(settings.resolved_key())
    if not has_key:
        st.info("LLM için proje köküne `llm_api_key.txt` dosyası koyun veya aşağıdaki **Bağlantı ayarları**ndan API "
                "anahtarınızı yapıştırın.")
    consent = st.checkbox("Bu kodun seçili sağlayıcıya gönderileceğini anlıyorum", key="llm_consent")
    ready = has_key and consent
    if st.button("Hibrit incelemeyi çalıştır (LLM doğrular, açıklar, düzeltir)", key="hy_run",
                 disabled=not ready) and _hybrid_run(snapshot, findings, settings, live):
        st.rerun()
    if review:
        _hybrid_review_notes(review)
    return ready


def _check_table(check: dict) -> None:
    st.table(pd.DataFrame([{"Kontrol": c["kontrol"], "Sonuç": "Geçti" if c["gecti"] else "Kaldı", "Ayrıntı": c["ayrinti"]}
                           for c in check["checks"]]).set_index("Kontrol"))


def _hybrid_compare(snapshot: str, after: str, check: dict | None, review) -> None:
    st.markdown("#### 3) Önerileri uygula: Önce | Sonra")
    st.caption("Sonra sürümü LLM düzeltmesi, kural tabanlı hızlı yama ya da elle yazılmış olabilir. "
               "Elenen (yanlış pozitif) bulgulara dokunulmaz.")
    _quick_patches(snapshot)
    st.session_state.setdefault("hy_after", "")
    left, right = st.columns(2)
    left.caption(f"Önce · {len(analyze(snapshot).findings)} bulgu")
    left.code(snapshot, language="python")
    right.text_area("Sonra sürümü (düzenleyebilirsiniz; düzenleyince her şey yeniden hesaplanır)", key="hy_after",
                    height=260)
    if check is None:
        st.info("Henüz Sonra sürümü yok. LLM düzeltmesi isteyin, hızlı yama uygulayın ya da sağ kutuya elle yazın.")
        return
    stale_for = st.session_state.get("hy_after_for")
    if stale_for is not None and stale_for != snapshot:
        st.warning("Sonra sürümü, editördeki şu anki koddan farklı bir kod için hazırlanmıştı. Yeniden üretin.")
    (st.success if check["verified"] else st.error)(
        "Statik doğrulama geçti." if check["verified"] else "Statik doğrulama başarısız: bu öneriye güvenmeyin.")
    _check_table(check)
    if check["effect"]:
        _impact_metrics(check["effect"])
    edited = bool(review) and review["data"].get("kod") is not None and review["data"]["kod"].strip() != after.strip()
    if review and review["data"]["degisiklikler"]:
        note = "elle düzenlediğiniz için artık geçerli olmayabilir" if edited else "LLM'in anlattığı değişiklikler"
        st.markdown(f"**{note}:** " + "; ".join(review["data"]["degisiklikler"]))
    _hybrid_compare_details(snapshot, after, check)


def _hybrid_compare_details(snapshot: str, after: str, check: dict) -> None:
    if not check["effect"]:
        return
    with st.expander("Yan yana fark, yapısal metrikler ve indirmeler"):
        lines = max(len(snapshot.splitlines()), len(after.splitlines()))
        components.html(render_side_by_side(snapshot, after, analyze(snapshot).issues, analyze(after).issues),
                        height=min(700, max(240, 110 + lines * 23)), scrolling=True)
        _impact_tables(check["effect"])
        _impact_downloads(snapshot, after, check["effect"])
    st.session_state["after_edit"] = after


def _hybrid_dynamic(snapshot: str, after: str) -> dict | None:
    """Dinamik katmanın şu anki durumu: ölçülemez nedeni, güncel ölçüm ya da None."""
    if not after.strip():
        return None
    info = hybrid.measurability(snapshot, after)
    if info["reason"]:
        return {"reason": info["reason"]}
    stored = st.session_state.get("hy_bench")
    if stored and stored["sources"][:2] == (snapshot, after):
        return stored
    return None


def _case_rows(result: dict) -> list[dict]:
    rows = []
    for case in result.get("cases", []):
        row = {"Fonksiyon": case.get("function") or "–", "Girdi": case["label"],
               "Davranış aynı mı?": "Evet" if case["same"] else "HAYIR"}
        if not case["same"]:
            row["Fark"] = ", ".join(case.get("diff") or []) or "çıktı"
        if case.get("timed"):
            b, a = case["before"]["median_ms"], case["after"]["median_ms"]
            row.update({"Önce (ms)": round(b, 4), "Sonra (ms)": round(a, 4), "Hız oranı": f"{b / a:.2f}×" if a else "–"})
        elif not case["same"]:
            row.update({"Önce çıktısı": case["before_outcome"][:70], "Sonra çıktısı": case["after_outcome"][:70]})
        rows.append(row)
    return rows


def _hybrid_bench_result(stored: dict) -> None:
    result = stored["result"]
    mode_text = "Docker (izole)" if stored["mode"] == "docker" else "Yerel yedek (izole değil)"
    if result.get("cases"):
        st.dataframe(_case_rows(result), hide_index=True)
    if not result.get("ok"):
        st.error(result.get("error", "Ölçüm başarısız"))
        return
    summary = summarize(result)
    speeds = hybrid.function_speeds(result)
    if speeds:
        st.markdown("**Fonksiyon başına hız** (her fonksiyonun Önce sürümünde en yavaş kaldığı girdi)")
        st.dataframe([{"Fonksiyon": f["function"], "Girdi": f["case"], "Önce (ms)": round(f["before_ms"], 4),
                       "Sonra (ms)": round(f["after_ms"], 4),
                       "Hız oranı": f"{f['speedup']:.2f}×" if f["speedup"] else "–",
                       "Sonuç": "daha hızlı" if f["faster"] else ("YAVAŞ" if f["slower"] else "belirgin fark yok")}
                      for f in speeds], hide_index=True)
        st.caption(f"{hybrid.MIN_MEANINGFUL_MS} ms'den küçük süre farkları gürültü sayılır.")
    st.caption(f"Çalışma modu: {mode_text}. Süre ve bellek, Önce sürümünün en yavaş kaldığı girdi "
               f"({result.get('headline_case', '–')}) için raporlanır. Süre ve bellek ayrı turlarda ölçülür; "
               f"tracemalloc Python ayırmalarını sayar. Süre: {summary['time_verdict']} · "
               f"bellek: {summary['memory_verdict']}. (%10'dan küçük farklar gürültü sayılır.)")


def _hybrid_mode_and_consent() -> tuple[str, bool]:
    status = docker_status()
    mode_label = st.selectbox("Çalışma modu", [MODE_DOCKER, MODE_LOCAL], index=0 if status["daemon"] else 1,
                              key="hy_mode")
    mode = "docker" if mode_label == MODE_DOCKER else "yerel"
    if mode == "docker":
        text = "Kodun Docker içinde çalıştırılacağını anlıyorum"
    else:
        st.warning("Yerel yedek mod kodu bu bilgisayarda **izole olmadan** çalıştırır. Docker kurulu değilse bu "
                   "yedek kullanılır; yalnızca kendi yazdığınız ya da tamamen güvendiğiniz kodla kullanın. "
                   "LLM'in ürettiği kod da dışarıdan gelen kod sayılır.")
        text = "Kodun bu bilgisayarda izole olmadan çalışacağını ve güvendiğim bir kod olduğunu anlıyorum"
    return mode, st.checkbox(text, key="hy_consent")


def _coverage_box(snapshot: str, after: str, cases: list[dict], default_function: str) -> None:
    """Değişen genel fonksiyonlardan hangileri test girdisiyle sınanıyor? Sınanmayan, kabul almayı engeller."""
    coverage = hybrid.test_coverage(snapshot, after, cases, default_function)
    if coverage["untested"]:
        st.warning(f"Test kapsamı eksik: {hybrid.coverage_text(coverage)} Bu fonksiyonlar için girdi eklemeden "
                   "karar 'kabul' olamaz.")
    elif coverage["changed"]:
        st.success(hybrid.coverage_text(coverage))
    if coverage["indirect"]:
        st.caption("Doğrudan sınanamayan değişiklikler (sınıf ya da özel fonksiyon): " + ", ".join(coverage["indirect"])
                   + ". Bunlar yalnızca onları çağıran genel fonksiyonlar üzerinden dolaylı sınanır.")


def _hybrid_measure(snapshot: str, after: str, review) -> None:
    st.markdown("#### 4) Dinamik analiz: çalıştırarak ölç")
    if not after.strip():
        st.info("Ölçmek için önce bir Sonra sürümü gerekir.")
        return
    info = hybrid.measurability(snapshot, after)
    if info["reason"]:
        st.warning("Dinamik ölçüm yapılamıyor: " + info["reason"])
        return
    suggested = (review or {}).get("data", {}).get("fonksiyon")
    functions = info["functions"]
    function = st.selectbox("Varsayılan fonksiyon (kaydında \"fonksiyon\" yazmayan girdiler için)", functions,
                            index=functions.index(suggested) if suggested in functions else 0)
    st.session_state.setdefault("hy_cases", DEFAULT_CASES)
    text = st.text_area("Test girdileri (JSON). LLM önerdiyse burada görünür; düzenleyebilirsiniz", key="hy_cases",
                        height=200)
    st.caption('Her kayıt: {"etiket": ..., "fonksiyon": "ad", "args": [...], "kwargs": {...}}. Doğru çıktıyı bilmeniz '
               "gerekmez: Önce sürümü referanstır. Değişen HER fonksiyon için en az bir girdi gerekir. Dönüş değeri, "
               "ekrana yazılanlar (print), hata ve girdi listesinin yerinde değişmesi birebir karşılaştırılır.")
    cases, error = hybrid.parse_cases(text)
    if not error:
        _coverage_box(snapshot, after, cases, function)
    mode, consent = _hybrid_mode_and_consent()
    repeats = st.slider("Tekrar sayısı", 3, 40, 10, key="hy_repeats")
    if error:
        st.error(error)
    if st.button("Önerilen düzeltmeyi ölçerek doğrula", key="hy_bench_run", disabled=not consent or bool(error)):
        with st.spinner(SPINNER_TEXT):
            result = benchmark(snapshot, after, function, cases[0]["args"], cases[0]["kwargs"],
                               BenchmarkOptions(repeats=repeats, mode=mode, timeout=60), cases=cases)
        st.session_state["hy_bench"] = {"result": result, "sources": (snapshot, after, function), "mode": mode}
        st.rerun()
    stored = st.session_state.get("hy_bench")
    if stored and stored["sources"][:2] == (snapshot, after):
        _hybrid_bench_result(stored)
    elif stored:
        st.warning("Kod ya da Sonra sürümü değişti; önceki ölçüm geçersiz. Yeniden ölçün.")


def _hybrid_verdict(code: str, after: str, cards: list[dict], check: dict | None, dyn: dict | None,
                    review=None) -> None:
    st.markdown("#### 5) Karar kartı")
    allow_change = st.checkbox("Bu düzeltmenin çıktıyı değiştirmesi beklenir (ör. md5 yerine sha256 gibi güvenlik düzeltmeleri)",
                               key="hy_allow_change")
    perf = hybrid.performance_functions(code, [c["finding"] for c in cards])
    verdict = hybrid.overall_verdict(check, dyn, allow_change, sources=(code, after) if after.strip() else None,
                                     perf_functions=perf)
    box = {"kabul": st.success, "kabul_uyari": st.warning, "kismen": st.info, "bekliyor": st.info,
           "red": st.error}[verdict["decision"]]
    box(verdict["title"])
    rows = [{"Katman": r["layer"], "Durum": BADGE_MARK[r["status"]], "Sonuç": r["text"]} for r in verdict["rows"]]
    if review:
        summary = hybrid.verdict_summary(cards, sum(bool(x.strip()) for x in code.splitlines()))
        rows.append({"Katman": "LLM doğrulama", "Durum": BADGE_MARK["ok"],
                     "Sonuç": f"{summary['onayla']} onaylandı · {summary['baglama_bagli']} bağlama bağlı · "
                              f"{summary['yanlis_pozitif']} elendi · {len(review['data'].get('ek_sorunlar') or [])} ek sorun "
                              "(doğrulanmadı)"})
    st.table(pd.DataFrame(rows).set_index("Katman"))
    st.caption("Kabul, yalnızca denenen girdiler için geçerlidir; kodun her durumda aynı işi yaptığının kanıtı değildir. "
               "Güvenlik ya da kalite iyileşmesi statik kurallara dayanan bir göstergedir; LLM'in eleme ve ek sorun "
               "kararları görüştür, kanıt değildir.")
    stored = st.session_state.get("hy_review") or {}
    meta = {"source": stored.get("source"), "model": stored.get("model")}
    extras = (review or {}).get("data", {}).get("ek_sorunlar")
    report = hybrid.hybrid_report(code, after or None, cards, check, dyn, meta, extras,
                                  allow_behavior_change=allow_change)
    st.download_button("Hibrit raporu indir (JSON)", json.dumps(report, indent=2, ensure_ascii=False),
                       file_name="hybrid_report.json")


def _hybrid_dynamic_runner(snapshot: str):
    """Daha önce elle ölçüm yapıldıysa aynı işlev, girdi ve mod ile her aday için ölçen bir işlev döndürür; yoksa None."""
    stored = st.session_state.get("hy_bench")
    cases, error = hybrid.parse_cases(st.session_state.get("hy_cases", ""))
    if not stored or error or not cases:
        return None
    function, mode = stored["sources"][2], stored["mode"]
    repeats = st.session_state.get("hy_repeats", 10)

    def run(after: str) -> dict | None:
        common = hybrid.common_functions(snapshot, after)
        needed = {c.get("function") or function for c in cases}
        if hybrid.measurability(snapshot, after)["reason"] or not needed <= set(common):
            return None
        result = benchmark(snapshot, after, function, cases[0]["args"], cases[0]["kwargs"],
                           BenchmarkOptions(repeats=repeats, mode=mode, timeout=60), cases=cases)
        return {"result": result, "sources": (snapshot, after, function), "mode": mode}
    return run


def _hybrid_refine(snapshot: str, after: str, findings: list[dict], settings: llm.Settings, ready: bool,
                   check: dict | None) -> None:
    """Karar kartının devamı. `findings`: LLM'in elemediği bulgular (elenenler yeniden düzelttirilmez)."""
    st.markdown("##### Reddedildiyse: LLM'e geri bildirim ver, yeniden düzelttir")
    st.caption("Doğrulamanın bulduğu somut nedenler (kalan bulgular, farklı çıktılar, yavaşlık) LLM'e geri verilir; "
               "yeni öneri yine statik (ve ölçüm yapıldıysa dinamik) olarak doğrulanır. Her tur 1 LLM isteği harcar.")
    if not after.strip() or check is None:
        st.info("Önce bir Sonra sürümü gerekir.")
        return
    if not findings:
        st.info("Düzeltilecek (LLM'in elemediği) bulgu kalmadı.")
        return
    runner = _hybrid_dynamic_runner(snapshot)
    st.caption("Dinamik doğrulama: " + ("her turda aynı girdilerle yeniden ölçülür." if runner else
               "kapalı (önce 4. bölümde bir kez ölçerseniz döngü her adayı da çalıştırarak doğrular)."))
    rounds = st.slider("En çok kaç tur denensin?", 1, hybrid.MAX_REFINE_ROUNDS, hybrid.MAX_REFINE_ROUNDS, key="hy_rounds")
    if not st.button("Kabul edilene kadar geri bildirimle düzelttir", key="hy_refine_btn", disabled=not ready):
        if not ready:
            st.caption("API anahtarı ve gönderim onayı gerekir (2. bölüm).")
        return
    with st.spinner("LLM geri bildirimle düzeltiyor ve doğrulanıyor..."):
        outcome = hybrid.auto_refine(snapshot, after, findings, settings, run_dynamic=runner, rounds=rounds,
                                     allow_behavior_change=st.session_state.get("hy_allow_change", False))
    if outcome["dyn"] and outcome["dyn"].get("sources"):
        st.session_state["hy_bench"] = outcome["dyn"]
    st.session_state["hy_refine_history"] = outcome["history"]
    if outcome["kod"] != after:
        st.session_state["hy_pending_after"] = (outcome["kod"], snapshot)
    st.rerun()


def _hybrid_refine_history() -> None:
    history = st.session_state.get("hy_refine_history")
    if not history:
        return
    with st.expander("Son düzelttirme denemesinin geçmişi", expanded=True):
        st.table(pd.DataFrame([{"Tur": h["tur"], "Karar": h["baslik"],
                                "LLM'e söylenen nedenler": " | ".join(h["nedenler"]) or "—",
                                "Hata": h.get("hata", "")} for h in history]).set_index("Tur"))


def _hybrid_tab() -> None:
    pending = st.session_state.pop("hy_pending_after", None)  # widget çizilmeden önce yazılabilir
    if pending is not None:
        st.session_state["hy_after"], st.session_state["hy_after_for"] = pending
    for key in HYBRID_KEPT_STATE:  # Streamlit, çizilmeyen bir turda widget durumunu siler; burada korunur
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]
    _hybrid_intro()
    snapshot, result = _hybrid_analysis()                                   # 1) AST bulguları
    if result is None:
        return
    _ast_section(snapshot, result)
    findings = result.issues
    st.markdown("#### 2) LLM doğrulama ve açıklama")                        # 2) LLM doğrula / ele / açıkla
    settings, live = _llm_connection()
    review = _llm_fresh("hy_review", snapshot)
    ready = _hybrid_llm_step(snapshot, findings, settings, live, review)
    st.session_state.setdefault("hy_after", "")
    after = st.session_state["hy_after"]
    check = llm.verify_fix(snapshot, after) if after.strip() else None
    dyn = _hybrid_dynamic(snapshot, after)
    after_findings = hybrid.after_findings_of(after) if check else None
    cards = hybrid.build_cards(findings, review["data"]["aciklamalar"] if review else None, after_findings, dyn,
                               llm_ran=review is not None)
    if review:
        _verdict_overview(cards, result)
        _llm_code_view(snapshot, findings, cards, review)
    _hybrid_cards(cards)
    if review:
        _hybrid_extra_issues(review)
    _hybrid_compare(snapshot, after, check, review)                         # 3) Önerileri uygula: Önce | Sonra
    _hybrid_measure(snapshot, after, review)                                # 4) Dinamik analiz
    _hybrid_verdict(snapshot, after, cards, check, dyn, review)             # 5) Karar kartı
    _hybrid_refine(snapshot, after, hybrid.active_findings(cards), settings, ready, check)
    _hybrid_refine_history()


def _guide_tab() -> None:
    st.subheader("Katmanlar ve sunum rehberi")
    names = ["Sunum rehberi", "Statik katman", "Dinamik katman (elle ölçüm)", "LLM katmanı"]
    for tab, render in zip(st.tabs(names), (_guide_text, _static_tab, _dynamic_tab, _llm_intro)):
        with tab:
            render()


def _guide_text() -> None:
    st.markdown("#### Üç katman, tek zincir")
    st.table(pd.DataFrame([
        {"Katman": "Statik (AST)", "Rolü": "Bulur ve doğrular", "Kanıt gücü": "Gösterge: kural tabanlı, kodu çalıştırmaz"},
        {"Katman": "LLM", "Rolü": "Bulguyu doğrular/eler, koda özel açıklar, kaçırılanı ekler, düzeltme ve test girdisi önerir",
         "Kanıt gücü": "Kanıt değil: her çıktısı doğrulanır"},
        {"Katman": "Dinamik (çalıştırma)", "Rolü": "Davranışı ve hızı ölçer", "Kanıt gücü": "Ölçüm: yalnızca denenen girdiler için"},
    ]).set_index("Katman"))
    st.markdown(
        "**Anlatım cümlesi:** *LLM önerir → AST doğrular → çalıştırma ölçer.* Bir öneri ancak statik doğrulamadan "
        "geçer ve denenen girdilerde çıktısı Önce sürümüyle aynı kalırsa **kabul edilebilir** sayılır.")
    with st.expander("Slayttaki maddeler araçta nerede?", expanded=True):
        st.markdown(
            "- **Hibrit inceleme motoru:** *Hibrit İnceleme* sekmesi (AST + LLM + çalıştırma, tek ekranda).\n"
            "- **Sorun sınıflandırması:** her bulgunun kategorisi (güvenlik, performans, kod kokusu, stil...) kartlarda ve grafikte.\n"
            "- **Açıklanmış öneriler:** her bulguda kuralın neden/nasıl metni, LLM'den gelen bu koda özgü açıklama.\n"
            "- **Karşılaştırmalı değerlendirme:** *Proje ve Değerlendirme* sekmesi (İnsan vs YZ, kural kesinliği/duyarlılığı).")
    with st.expander("Hocaya doğru ve yanlış söylemek"):
        st.markdown(
            "- Doğru: \"LLM düzeltmeyi önerdi; AST bulgunun gittiğini ve yeni bulgu çıkmadığını doğruladı; "
            "çalıştırma denenen girdilerde çıktının aynı kaldığını ve hızı ölçtü.\"\n"
            "- Yanlış: \"Araç kodu otomatik düzeltti ve doğruluğu kanıtladı.\" Düzeltmeyi LLM önerir; kanıt yalnızca "
            "denenen girdiler içindir.\n"
            "- Dinamik ölçüm bir bulgunun *giderildiğini* kanıtlamaz (ör. SQL enjeksiyonu); davranışın korunduğunu "
            "ve hızı gösterir.\n"
            "- Fonksiyonu olmayan düz script ölçülemez; araç bunu açıkça söyler.")
    with st.expander("Önerilen canlı gösterim akışı"):
        st.markdown(
            "1. Hazır örnek kodla **Kodu analiz et**: statik bulgular ve rozetler.\n"
            "2. **Hibrit incelemeyi çalıştır**: LLM her bulguyu doğrular ya da eler, açıklar, düzeltir, test girdisi önerir (kota: 1 istek).\n"
            "3. **Önce | Sonra** statik doğrulamasını göster; Sonra kutusunu düzenleyip her şeyin yeniden hesaplandığını göster.\n"
            "4. **Ölçerek doğrula**: girdi başına çıktı aynı mı, hız oranı.\n"
            "5. **Karar kartı**: üç katmanın tek kararı. İnternet kesilirse son başarılı yanıt *kayıtlı yanıt* uyarısıyla gelir.")


def _evaluation_group() -> None:
    names = ["Proje (ZIP)", "İnsan vs YZ", "Kural Değerlendirmesi"]
    for tab, render in zip(st.tabs(names), (_project_tab, _dataset_tab, _evaluation_tab)):
        with tab:
            render()


_header()
TAB_NAMES = ["Hibrit İnceleme", "Proje ve Değerlendirme", "Katmanlar ve Sunum Rehberi"]
RENDERERS = (_hybrid_tab, _evaluation_group, _guide_tab)
for tab, render in zip(st.tabs(TAB_NAMES), RENDERERS):
    with tab:
        render()