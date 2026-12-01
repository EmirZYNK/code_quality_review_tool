"""Code Quality Studio: tek Streamlit arayüzü (API anahtarı veya dış servis gerekmez).

Çalıştırma:  streamlit run app.py
Gönderilen kod ayrıştırılır, çalıştırılmaz (yalnızca isteğe bağlı Docker benchmark'ı hariç).
"""
from __future__ import annotations

import ast
import json
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from quality_studio import hybrid, llm, project_agent, project_index
from quality_studio.ai_detector import analyze_authorship, compare_codes, evaluate_authorship_dataset
from quality_studio.astview import category_counts, finding_nodes, rule_table, tree_text
from quality_studio.benchmark import BenchmarkOptions, benchmark, benchmark_project, docker_status, summarize
from quality_studio.codeview import render_code
from quality_studio.compare import evaluate_dataset, load_dataset
from quality_studio.diffview import render_side_by_side
from quality_studio.engine import analyze
from quality_studio.evaluation import evaluate
from quality_studio.graphview import render_dependency_graph
from quality_studio.impact import impact, patch_effects
from quality_studio.models import CATEGORY_TR, CONFIDENCE_TR, SEVERITY_TR
from quality_studio.project_scan import _analyze_source, analyzed, project_summary, scan_archive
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

DEMO_PROJECT = {
    "db.py": (
        'def get_user(conn, user_id):\n'
        '    """Kullanıcıyı id ile getirir."""\n'
        '    query = "SELECT id, name FROM users WHERE id = " + str(user_id)\n'
        '    return conn.execute(query).fetchone()\n'
    ),
    "routes.py": (
        'from db import get_user\n\n\n'
        'def handle_profile(conn, request_id):\n'
        '    if request_id == None:\n'
        '        return None\n'
        '    return get_user(conn, request_id)\n'
    ),
    "tests/test_routes.py": (
        'import sqlite3\n'
        'import unittest\n'
        'from routes import handle_profile\n\n\n'
        'class ProfileTests(unittest.TestCase):\n'
        '    def test_profile_and_none(self):\n'
        '        conn = sqlite3.connect(":memory:")\n'
        '        conn.execute("CREATE TABLE users (id INTEGER, name TEXT)")\n'
        '        conn.execute("INSERT INTO users VALUES (1, \'Ada\')")\n'
        '        self.assertIsNone(handle_profile(conn, None))\n'
        '        self.assertEqual(handle_profile(conn, 1), (1, "Ada"))\n'
    ),
}

PAIR_EXAMPLES = {
    "Palindrom Kontrolü (İnsan vs YZ)": (
        "def is_palindrome(s: str) -> bool:\n"
        "    cleaned = ''.join(c.lower() for c in s if c.isalnum())\n"
        "    return cleaned == cleaned[::-1]\n",
        "def check_if_string_is_palindrome(input_string_value: str) -> bool:\n"
        '    """Checks whether a given string is a palindrome.\n\n'
        "    Args:\n        input_string_value: The string to be checked.\n\n"
        '    Returns:\n        True if palindrome, False otherwise.\n    """\n'
        "    try:\n"
        "        # Initialize normalized list\n"
        "        normalized_list = []\n"
        "        # Iterate through characters\n"
        "        for i in range(len(input_string_value)):\n"
        "            ch = input_string_value[i]\n"
        "            if ch.isalnum():\n"
        "                normalized_list.append(ch.lower())\n"
        "        if len(normalized_list) == 0:\n"
        "            return True\n"
        "        is_palindrome_result = normalized_list == normalized_list[::-1]\n"
        "        return is_palindrome_result\n"
        "    except Exception:\n"
        "        return False\n",
    ),
    "İki Sayı Toplamı / Two Sum (İnsan vs YZ)": (
        "def two_sum(nums, target):\n"
        "    seen = {}\n"
        "    for i, x in enumerate(nums):\n"
        "        if target - x in seen:\n"
        "            return [seen[target - x], i]\n"
        "        seen[x] = i\n"
        "    return []\n",
        "def calculate_two_sum_indices(numbers_list, target_sum_value):\n"
        "    # Initialize lookup dictionary\n"
        "    lookup_dictionary = {}\n"
        "    # Loop through numbers\n"
        "    for idx, current_number in enumerate(numbers_list):\n"
        "        complement_value = target_sum_value - current_number\n"
        "        if complement_value in lookup_dictionary:\n"
        "            result_indices_pair = [lookup_dictionary[complement_value], idx]\n"
        "            return result_indices_pair\n"
        "        lookup_dictionary[current_number] = idx\n"
        "    empty_fallback_list = []\n"
        "    return empty_fallback_list\n",
    ),
    "Kelime Frekansı (İnsan vs YZ)": (
        "from collections import Counter\n\n\n"
        "def word_freq(text):\n"
        "    return dict(Counter(text.lower().split()))\n",
        "def compute_word_frequencies_from_raw_text(raw_text_input):\n"
        "    # Initialize dictionary\n"
        "    frequency_count_dictionary = {}\n"
        "    # Split text into words\n"
        "    extracted_words_list = raw_text_input.lower().split()\n"
        "    # Count words\n"
        "    for word_item in extracted_words_list:\n"
        "        if word_item in frequency_count_dictionary:\n"
        "            frequency_count_dictionary[word_item] += 1\n"
        "        else:\n"
        "            frequency_count_dictionary[word_item] = 1\n"
        "    final_output_result = frequency_count_dictionary\n"
        "    return final_output_result\n",
    ),
}

st.set_page_config(page_title="Code Quality Studio", page_icon="◈", layout="wide")
st.markdown(
    """<style>
    .block-container{max-width:1240px;padding-top:2rem}
    [data-testid="stMetric"]{background:#121f2e;border:1px solid #2a3a50;border-radius:12px;padding:14px}
    [data-testid="stMetricLabel"],[data-testid="stMetricLabel"] p,[data-testid="stMetricValue"]{color:#f1f5f9 !important}
    [data-testid="stMetricDelta"]{color:#5eead4 !important}
    .qs-card{border:1px solid rgba(148,163,184,.35);border-left:4px solid #60a5fa;border-radius:10px;
             padding:12px 16px;margin:8px 0;background:rgba(148,163,184,.06)}
    .qs-card.high,.qs-card.critical{border-left-color:#ef4444;background:rgba(239,68,68,.06)}
    .qs-card.medium{border-left-color:#f59e0b;background:rgba(245,158,11,.06)}
    .qs-card.ok{border-left-color:#22c55e;background:rgba(34,197,94,.06)}
    .qs-card-head{font-weight:600;margin-bottom:6px;display:flex;gap:8px;flex-wrap:wrap;align-items:center}
    .qs-pill{font-size:11px;padding:2px 8px;border-radius:999px;font-weight:600;background:rgba(148,163,184,.2)}
    .qs-pill.high,.qs-pill.critical{background:rgba(239,68,68,.18);color:#dc2626}
    .qs-pill.medium{background:rgba(245,158,11,.18);color:#b45309}
    .qs-pill.ok{background:rgba(34,197,94,.18);color:#15803d}
    .qs-card p{margin:4px 0;font-size:14px;line-height:1.5}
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
        llm_col.success(f"**LLM katmanı:** anahtar hazır ({settings.provider} · {settings.resolved_model()}).")
    else:
        llm_col.info("**LLM katmanı:** API anahtarı girilmedi. İnceleme sekmelerinden girebilirsiniz.")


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
            st.dataframe(effect[key], hide_index=True, use_container_width=True)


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
            "2. **Kurallar gezer:** 41 kural ağacı dolaşır (güvenlik, performans, kod kokusu, gereksiz kod, YZ göstergesi).\n"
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
        st.dataframe(finding_nodes(code, findings), hide_index=True, use_container_width=True)
        st.markdown("#### 3) Kategorilere göre dağılım")
        st.bar_chart(pd.Series(category_counts(findings), name="Bulgu"))
    else:
        st.success("Bu kodda bulgu çıkmadı.")


def _static_catalog(findings: list[dict]) -> None:
    st.markdown("#### 4) Kural kataloğu")
    rows = rule_table(findings)
    only_hits = st.checkbox("Yalnızca bu kodda tetiklenen kurallar", value=False, key="catalog_hits")
    shown = [r for r in rows if r["Bu kodda"] > 0] if only_hits else rows
    st.dataframe(shown, hide_index=True, use_container_width=True)
    st.caption(f"Toplam {len(rows)} kural. Her kuralın kısa açıklaması ve düzeltme önerisi tabloda yer alır.")


def _static_tab() -> None:
    _static_intro()
    code = _current_code()
    st.caption(f"Analiz edilen kod: **Kod İnceleme** sekmesindeki editör ({len(code.splitlines())} satır).")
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
    st.session_state["dyn_after"] = st.session_state.get("after_edit") or st.session_state.get("after", "")


def _load_demo() -> None:
    st.session_state["dyn_before"] = DEMO_BEFORE
    st.session_state["dyn_after"] = DEMO_AFTER
    st.session_state["bench_args"] = "[3000]"


def _dynamic_sources() -> tuple[str, str]:
    snapshot = st.session_state.get("snapshot", _current_code())
    st.session_state.setdefault("dyn_before", snapshot)
    st.session_state.setdefault("dyn_after", st.session_state.get("after_edit") or snapshot)
    b1, b2 = st.columns(2)
    b1.button("Kod İnceleme sekmesindeki sürümleri al", on_click=_use_review_versions)
    b2.button("Hazır örneği yükle (döngüde liste birleştirme)", on_click=_load_demo)
    left, right = st.columns(2)
    before = left.text_area("Önce sürümü", key="dyn_before", height=220)
    after = right.text_area("Sonra sürümü", key="dyn_after", height=220)
    return before, after


def _benchmark_inputs(before: str, after: str) -> dict | None:
    def top_level(code: str) -> set[str]:
        return {n.name for n in ast.parse(code).body if isinstance(n, ast.FunctionDef)}

    try:
        common = sorted(top_level(before) & top_level(after))
    except SyntaxError:
        st.error("Sürümlerden birinde sözdizimi hatası var.")
        return None
    if not common:
        st.info("Ölçüm için iki sürümde de aynı isimli bir üst düzey fonksiyon olmalı.")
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
    st.caption("Çıktılar yalnızca bu girdi için eşleşti. Süre ve bellek ayrı turlarda ölçüldü. "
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
        st.text_input("API anahtarı (yalnızca bu oturumda bellekte tutulur, dosyaya yazılmaz)", type="password",
                      key="llm_key")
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
    st.caption("Geliştirme için `claude-haiku-5-5`, sunum/final için `claude-sonnet-5-5` önerilir. "
               "Aynı kodla tekrar çağrıda 'Canlı çağrı' kapalıysa kayıtlı yanıt kullanılır ve kota harcanmaz.")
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


# --------------------------------------------------------------------------- Proje Hibrit İnceleme (Çok Dosyalı)

def _demo_project_entries() -> list[dict]:
    return [_analyze_source(path, source.encode("utf-8"), None) for path, source in DEMO_PROJECT.items()]


def _set_project_files(files: list[dict]) -> None:
    st.session_state["proj_files"] = files
    st.session_state["proj_index"] = project_index.build_project_index(files)
    for key in ("proj_review", "proj_bench", "proj_cases"):
        st.session_state.pop(key, None)


def _project_loader() -> tuple[list[dict] | None, dict | None]:
    st.write("Bir Python projesinin ZIP dosyasını yükleyin veya çok dosyalı örnek projeyi kullanın. "
             "`__pycache__`, sanal ortamlar ve `.git` otomatik atlanır.")
    archive = st.file_uploader("Proje ZIP dosyası", type=["zip"], key="project_zip")
    c1, c2 = st.columns(2)
    if c1.button("Projeyi tara", disabled=archive is None, key="proj_scan_btn") and archive is not None:
        try:
            _set_project_files(scan_archive(archive.getvalue()))
        except ValueError as exc:
            st.error(str(exc))
    if c2.button("Hazır çok dosyalı örnek projeyi yükle", key="proj_demo_btn"):
        _set_project_files(_demo_project_entries())
    return st.session_state.get("proj_files"), st.session_state.get("proj_index")


def _project_map_section(files: list[dict], index: dict) -> None:
    st.markdown("#### 1) Proje Haritası ve Statik AST Özeti")
    summary = project_summary(files)
    cols = st.columns(5)
    cols[0].metric("İncelenen dosya", f"{summary['analyzed_files']}/{summary['files']}")
    cols[1].metric("AST bulgusu", summary["issues"])
    cols[2].metric("Yüksek öncelik", summary["high_priority"])
    cols[3].metric("Import bağlantısı", len(index["edges"]))
    cols[4].metric("Test dosyası", len(index["test_files"]))
    t1, t2, t3 = st.tabs(["Bağımlılık grafiği", "Dosya haritası", "AST bulguları"])
    with t1:
        components.html(render_dependency_graph(index), height=560, scrolling=False)
        if index["edges"]:
            with st.expander("Bağlantı tablosu", expanded=False):
                st.dataframe([{"Kaynak": e["from"], "Hedef": e["to"], "Semboller": ", ".join(e["symbols"])}
                              for e in index["edges"]], hide_index=True, use_container_width=True)
    with t2:
        rows = [{"Dosya": m["path"], "Satır": m["lines"], "Skor": m["score"] or "–",
                 "Bulgu": len([f for f in m["findings"] if f["category"] != "AI Pattern"]),
                 "Fonksiyon": len(m["functions"]), "Sınıf": len(m["classes"])}
                for m in index["files"].values()]
        st.dataframe(rows, hide_index=True, use_container_width=True)
    with t3:
        st.dataframe([{"Dosya": f["file"], "Satır": f["line"], "Kural": f["rule"],
                       "Kategori": _category_tr(f["category"]), "Önem": _severity_tr(f["severity"]),
                       "Bulgu": f["message"]} for f in summary["findings"]], hide_index=True, use_container_width=True)
    entries = analyzed(files)
    d1, d2 = st.columns(2)
    d1.download_button("SARIF indir", to_sarif(entries), file_name="results.sarif.json", key="proj_sarif")
    d2.download_button("JSON indir", to_json(entries), file_name="project_review.json", key="proj_json")


def _project_llm_settings() -> tuple[llm.Settings, bool, int]:
    ss = st.session_state
    with st.expander("Claude bağlantı ve bütçe ayarları", expanded=not ss.get("proj_llm_key") and not ss.get("llm_key")):
        st.selectbox("Sağlayıcı", ["Anthropic Claude"], key="proj_llm_provider")
        st.text_input("Anthropic API anahtarı (boşsa Hibrit İnceleme sekmesindeki anahtar kullanılır)",
                      type="password", key="proj_llm_key")
        st.text_input("Model adı (geliştirme: claude-haiku-5-5 · sunum: claude-sonnet-5-5)",
                      value="claude-haiku-5-5", key="proj_llm_model")
        max_turns = st.slider("Maksimum ajan turu (bütçe koruması)", 2, 8, 6, key="proj_max_turns")
    live = st.toggle("Canlı çağrı yap (kapalıysa kayıtlı yanıt kullanılır)", value=True, key="proj_llm_live")
    key = ss.get("proj_llm_key") or ss.get("llm_key", "")
    settings = llm.Settings(provider="Anthropic Claude", model=ss.get("proj_llm_model", "claude-haiku-5-5"), api_key=key)
    return settings, live, max_turns


def _cross_finding_card(item: dict) -> str:
    sev = item["severity"] if item["severity"] in ("critical", "high", "medium", "low") else "low"
    rel = f" → <code>{escape(item['related_path'])}</code>" if item.get("related_path") else ""
    return (
        f'<div class="qs-card {sev}">'
        f'<div class="qs-card-head">'
        f'<span class="qs-pill {sev}">{escape(_severity_tr(sev).upper())}</span>'
        f'<span class="qs-pill">{escape(_category_tr(item["category"]))}</span>'
        f'<span><code>{escape(item["path"])}:{item["line"]}</code>{rel} · {escape(item["title"])}</span>'
        f'</div>'
        f'<p><b>Neden:</b> {escape(item["why"])}</p>'
        f'<p><b>Öneri:</b> {escape(item["fix"])}</p>'
        f'</div>'
    )


def _verdict_card_html(item: dict) -> str:
    verdict = item.get("karar") or "karar_yok"
    style_cls = "ok" if verdict == "onayla" else ("medium" if verdict == "baglama_bagli" else "low")
    verdict_label = {"onayla": "Onaylandı", "yanlis_pozitif": "Elendi", "baglama_bagli": "Bağlama bağlı"}.get(verdict, verdict)
    fix = f'<p><b>Öneri:</b> {escape(item["duzeltme"])}</p>' if item.get("duzeltme") else ""
    return (
        f'<div class="qs-card {style_cls}">'
        f'<div class="qs-card-head">'
        f'<span class="qs-pill {style_cls}">{escape(verdict_label)}</span>'
        f'<span class="qs-pill">{escape(item["rule"])}</span>'
        f'<span><code>{escape(item["path"])}:{item["line"]}</code></span>'
        f'</div>'
        f'<p><b>Gerekçe:</b> {escape(item["gerekce"] or item.get("neden", ""))}</p>'
        f'{fix}'
        f'</div>'
    )


def _project_agent_results(review: dict) -> None:
    _llm_badge(review)
    data = review["data"]
    if data.get("ozet"):
        st.info("**Proje Özeti:** " + data["ozet"])
    usage = review.get("usage") or {}
    if usage:
        st.caption(f"Token kullanımı — Girdi: {usage.get('input_tokens', 0)} · "
                   f"Önbellek okuma: {usage.get('cache_read_input_tokens', 0)} · "
                   f"Çıktı: {usage.get('output_tokens', 0)}")
    trace = review.get("trace") or []
    with st.expander(f"Ajan izleme günlüğü ({len(trace)} araç çağrısı)", expanded=bool(trace)):
        if trace:
            st.dataframe([{"Tur": t["turn"], "Araç": t["tool"], "Parametre": json.dumps(t["input"], ensure_ascii=False),
                           "Durum": "Hata" if t["error"] else "OK"} for t in trace],
                         hide_index=True, use_container_width=True)
        else:
            st.caption("Model ek araç çağırmadan yanıt verdi.")
    cross = data.get("capraz_bulgular") or []
    st.markdown("##### Çapraz dosya ve mimari bulgular (Claude)")
    if cross:
        st.markdown("".join(_cross_finding_card(item) for item in cross), unsafe_allow_html=True)
    else:
        st.caption("Ek çapraz dosya bulgusu bildirilmedi.")
    verdicts = data.get("dogrulama_kararlari") or []
    if verdicts:
        with st.expander(f"AST bulguları hakkında Claude kararları ({len(verdicts)})", expanded=True):
            st.markdown("".join(_verdict_card_html(item) for item in verdicts), unsafe_allow_html=True)


def _project_agent_section(files: list[dict], index: dict) -> dict | None:
    st.markdown("#### 2) Claude Proje Ajanı (Dinamik İnceleme)")
    st.caption("Claude önce proje haritasını alır, ardından yalnızca ilgili dosyaları araçlarla okuyarak "
               "çapraz dosya açıklarını, AST doğrulamalarını ve çok dosyalı yamaları üretir.")
    settings, live, max_turns = _project_llm_settings()
    has_key = bool(settings.resolved_key())
    if not has_key:
        st.info("Claude API anahtarı girilmedi (ücretli katman: claude-haiku-5-5 ile ~$0.005/inceleme).")
    consent = st.checkbox("Proje kodlarının Anthropic Claude'a gönderileceğini anlıyorum", key="proj_consent")
    if st.button("Projeyi Claude ile dinamik incele", disabled=not (has_key and consent), key="proj_agent_run"):
        try:
            with st.spinner("Claude projeyi araçlarla inceliyor..."):
                outcome = project_agent.review_project(files, settings, live=live, max_turns=max_turns)
        except llm.LLMError as exc:
            st.error(str(exc))
        else:
            st.session_state["proj_review"] = outcome
            if outcome["data"].get("test_girdileri"):
                st.session_state["proj_cases"] = json.dumps(outcome["data"]["test_girdileri"], ensure_ascii=False, indent=1)
            st.rerun()
    review = st.session_state.get("proj_review")
    if review:
        _project_agent_results(review)
    return review


def _project_patches_section(index: dict, review: dict | None) -> tuple[list[dict], dict | None]:
    st.markdown("#### 3) Çok Dosyalı Öneriler ve Statik Sözleşme Kontrolü")
    patches = (review or {}).get("data", {}).get("yamalar") or []
    if not patches:
        st.caption("Henüz çok dosyalı düzeltme yaması yok. Önce Claude incelemesini çalıştırın.")
        return [], None
    selected = []
    for i, patch in enumerate(patches):
        label = f"{patch['path']} ({len(patch['degisiklikler'])} değişiklik)"
        if st.checkbox(label, value=True, key=f"proj_patch_{i}"):
            selected.append(patch)
            if patch["degisiklikler"]:
                st.caption("• " + "; ".join(patch["degisiklikler"]))
    if not selected:
        return [], None
    check = project_agent.verify_project_patches(index, selected)
    (st.success if check["verified"] else st.error)(
        "Çok dosyalı statik doğrulama geçti." if check["verified"] else "Statik doğrulama başarısız.")
    _check_table(check)
    chosen_file = st.selectbox("Farkını görmek istediğiniz dosya", [p["path"] for p in selected], key="proj_diff_file")
    patch_obj = next(p for p in selected if p["path"] == chosen_file)
    before_src = index["sources"][chosen_file]
    with st.expander("Yan yana fark (Önce → Sonra)", expanded=True):
        lines = max(len(before_src.splitlines()), len(patch_obj["kod"].splitlines()))
        components.html(render_side_by_side(before_src, patch_obj["kod"], analyze(before_src).issues,
                                            analyze(patch_obj["kod"]).issues),
                        height=min(650, max(240, 100 + lines * 23)), scrolling=True)
    return selected, check


def _parse_project_cases(cases_text: str) -> tuple[list, str | None]:
    try:
        parsed = json.loads(cases_text)
    except ValueError as exc:
        return [], f"Geçersiz JSON: {exc}"
    if not isinstance(parsed, list):
        return [], "Senaryo listesi JSON dizisi olmalı."
    return parsed, None


def _show_project_dyn_result(dyn: dict | None) -> None:
    if not dyn:
        return
    if dyn.get("ok"):
        st.success(dyn.get("summary_text", "Dinamik doğrulama başarılı."))
    else:
        st.error(dyn.get("error", "Dinamik doğrulama başarısız."))
    if dyn.get("ok") and dyn.get("before") and dyn.get("after"):
        info = summarize(dyn)
        b, a = dyn["before"], dyn["after"]
        c1, c2, c3 = st.columns(3)
        c1.metric("Senaryo Önce (medyan)", f"{b['median_ms']:.4f} ms")
        c2.metric("Senaryo Sonra (medyan)", f"{a['median_ms']:.4f} ms")
        c3.metric("Hız oranı", f"{info['speedup']:.2f}×" if info.get("speedup") else "–")
    if dyn.get("coverage"):
        st.caption("Çalışma zamanı satır kapsamı (testlerin dokunduğu satır sayısı):")
        st.dataframe([{"Dosya": k, "Çalışan satır": v} for k, v in dyn["coverage"].items()],
                     hide_index=True, use_container_width=True)


def _project_dynamic_section(index: dict, selected: list[dict], check: dict | None) -> None:
    st.markdown("#### 4) Dinamik Proje Doğrulaması ve Karar Kartı")
    if not selected:
        st.caption("Çalıştırmak için önce en az bir dosya yaması seçin.")
        return
    if index["test_files"]:
        st.success(f"Projede {len(index['test_files'])} test dosyası bulundu ({', '.join(index['test_files'])}). "
                   "Önce ve Sonra sürümlerinde otomatik koşturulacak.")
    st.session_state.setdefault("proj_cases", "[]")
    cases, cases_err = _parse_project_cases(st.text_area("Ek çok dosyalı test senaryoları (JSON)",
                                                         key="proj_cases", height=180))
    if cases_err:
        st.error(cases_err)
    default_idx = 0 if docker_status()["daemon"] else 1
    mode_label = st.selectbox("Çalışma modu", [MODE_DOCKER, MODE_LOCAL], index=default_idx, key="proj_bench_mode")
    mode = "docker" if mode_label == MODE_DOCKER else "yerel"
    consent = st.checkbox("Tüm projenin seçilen ortamda çalıştırılacağını onaylıyorum", key="proj_bench_consent")
    if st.button("Projeyi çalıştırarak doğrula", disabled=not consent or bool(cases_err), key="proj_bench_run"):
        after_sources = project_agent.apply_project_patches(index["sources"], selected)
        with st.spinner(SPINNER_TEXT):
            res = benchmark_project(index["sources"], after_sources, cases=cases or None,
                                    run_tests=bool(index["test_files"]), options=BenchmarkOptions(mode=mode, timeout=60))
        st.session_state["proj_bench"] = res
    dyn = st.session_state.get("proj_bench")
    _show_project_dyn_result(dyn)
    allow_change = st.checkbox("Güvenlik/düzeltme nedeniyle davranış değişikliği bekleniyor", key="proj_allow_change")
    verdict = project_agent.project_verdict(check, dyn, allow_change)
    box = {"kabul": st.success, "kabul_uyari": st.warning, "kismen": st.info,
           "bekliyor": st.info, "red": st.error}[verdict["decision"]]
    box(verdict["title"])
    if verdict["rows"]:
        st.table(pd.DataFrame([{"Katman": r["layer"], "Durum": BADGE_MARK[r["status"]], "Sonuç": r["text"]}
                               for r in verdict["rows"]]).set_index("Katman"))
    report = {"verdict": verdict, "static_verification": check, "dynamic": dyn}
    st.download_button("Proje karar raporunu indir (JSON)", json.dumps(report, indent=2, ensure_ascii=False),
                       file_name="project_hybrid_report.json", key="proj_report_dl")


def _project_tab() -> None:
    files, index = _project_loader()
    if not files or not index:
        return
    _project_map_section(files, index)
    review = _project_agent_section(files, index)
    selected, check = _project_patches_section(index, review)
    _project_dynamic_section(index, selected, check)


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
                  for k, s in result["labels"].items()], hide_index=True, use_container_width=True)


def _load_pair_example() -> None:
    choice = st.session_state.get("cmp_preset", next(iter(PAIR_EXAMPLES)))
    human_code, ai_code = PAIR_EXAMPLES[choice]
    st.session_state["cmp_left"] = human_code
    st.session_state["cmp_right"] = ai_code


def _render_authorship_signals(title: str, info: dict) -> None:
    st.markdown(f"**{title}** — {info['verdict_tr']} (YZ: **%{info['ai_score']}** · İnsan: **%{info['human_score']}**)")
    if info["ai_signals"]:
        for sig in info["ai_signals"]:
            st.markdown(f":orange[• YZ sinyali:] {sig}")
    if info["human_signals"]:
        for sig in info["human_signals"]:
            st.markdown(f":green[• İnsan sinyali:] {sig}")
    if not info["ai_signals"] and not info["human_signals"]:
        st.caption("Belirgin baskın stil sinyali saptanmadı.")
    if info["aip_findings"]:
        with st.expander(f"Tetiklenen AIP kuralları ({len(info['aip_findings'])})"):
            st.dataframe([{"Satır": f["line"], "Kural": f["rule"], "Açıklama": f["message"]}
                          for f in info["aip_findings"]], hide_index=True, use_container_width=True)


def _pair_compare_result(cmp: dict) -> None:
    m1, m2, m3 = st.columns(3)
    m1.metric("Kod A · YZ Olasılığı", f"%{cmp['first']['ai_score']}", delta=cmp["first"]["verdict_tr"])
    m2.metric("Kod B · YZ Olasılığı", f"%{cmp['second']['ai_score']}", delta=cmp["second"]["verdict_tr"])
    m3.metric("Fark (Kod B - Kod A)", f"{cmp['score_diff']:+d} puan")
    st.info(cmp["summary"])
    chart_df = pd.DataFrame([
        {"Ölçüt": "YZ Olasılığı (%)", "Kod A": cmp["first"]["ai_score"], "Kod B": cmp["second"]["ai_score"]},
        {"Ölçüt": "100 satırda AIP yoğunluğu", "Kod A": cmp["first"]["features"]["aip_density"],
         "Kod B": cmp["second"]["features"]["aip_density"]},
        {"Ölçüt": "Ort. değişken uzunluğu", "Kod A": cmp["first"]["features"]["avg_identifier_length"],
         "Kod B": cmp["second"]["features"]["avg_identifier_length"]},
    ]).set_index("Ölçüt")
    st.bar_chart(chart_df)
    st.dataframe(cmp["feature_rows"], hide_index=True, use_container_width=True)
    sig_left, sig_right = st.columns(2)
    with sig_left:
        _render_authorship_signals("Kod A Sinyalleri", cmp["first"])
    with sig_right:
        _render_authorship_signals("Kod B Sinyalleri", cmp["second"])


def _pair_compare_tab() -> None:
    st.write("Bir **İnsan yazımı** ve bir **Yapay Zekâ yazımı** kodu yan yana koyun; genişletilmiş AIP001–AIP010 "
             "kuralları ve stilometrik ölçütlerle hangisinin ne kadar YZ sinyali taşıdığını karşılaştırın.")
    default_pair = next(iter(PAIR_EXAMPLES.values()))
    st.session_state.setdefault("cmp_left", default_pair[0])
    st.session_state.setdefault("cmp_right", default_pair[1])
    c1, c2 = st.columns([3, 1])
    c1.selectbox("Hazır örnek çifti", list(PAIR_EXAMPLES), key="cmp_preset")
    c2.button("Seçili örneği yükle", on_click=_load_pair_example, key="cmp_load_btn")
    left_col, right_col = st.columns(2)
    code_a = left_col.text_area("Kod A (ör. İnsan yazımı)", key="cmp_left", height=270)
    code_b = right_col.text_area("Kod B (ör. Yapay Zekâ yazımı)", key="cmp_right", height=270)
    cmp = compare_codes(code_a, code_b, "Kod A", "Kod B")
    if not cmp["valid"]:
        st.error(cmp["error"])
        return
    _pair_compare_result(cmp)


def _show_csv_results(samples) -> None:
    try:
        result = evaluate_dataset(samples)
    except ValueError as exc:
        st.error(str(exc))
        return
    for warning in result["warnings"]:
        st.warning(warning)
    _label_summary(result)
    for pair in result["comparisons"]:
        st.markdown(f"**{pair['a']} ve {pair['b']}** (n = {pair['n_a']} / {pair['n_b']})")
        st.dataframe(_comparison_rows(pair), hide_index=True, use_container_width=True)
        st.caption(f"Sözdizimi hata oranı farkı (Fisher exact p): {pair['syntax_error_fisher_p']}")
    det_eval = evaluate_authorship_dataset(samples)
    bm = det_eval["binary_metrics"]
    if bm["total"]:
        st.markdown("**YZ Dedektörü Sınıflandırma Başarımı (eşik: %50)**")
        d1, d2, d3, d4 = st.columns(4)
        d1.metric("Doğruluk (Accuracy)", bm["accuracy"] or 0)
        d2.metric("Kesinlik (Precision)", bm["precision"] or 0)
        d3.metric("Duyarlılık (Recall)", bm["recall"] or 0)
        d4.metric("F1", bm["f1"] or 0)
        if det_eval["separation"] is not None:
            st.caption(f"Ortalama YZ skoru — human: %{det_eval['mean_ai_score_by_label'].get('human', '-')}"
                       f" · ai: %{det_eval['mean_ai_score_by_label'].get('ai', '-')}"
                       f" (ayrım farkı: +{det_eval['separation']} puan).")
    st.download_button("Değerlendirme JSON'unu indir", json.dumps(result, indent=2, ensure_ascii=False),
                       file_name="evaluation.json")


def _dataset_tab() -> None:
    t1, t2 = st.tabs(["İki Kodu Karşılaştır (İnsan vs YZ)", "Toplu Veri Seti (CSV)"])
    with t1:
        _pair_compare_tab()
    with t2:
        st.write("`label,code` sütunlu bir CSV yükleyin; her satır bir örnektir (`data/example_dataset.csv` gibi). "
                 "`human` ve `ai` gibi kaynağı belgelenmiş etiketler kullanın; yazarlık asla kesin iddia edilmez.")
        upload = st.file_uploader("Veri seti CSV", type=["csv"], key="dataset")
        c1, c2 = st.columns(2)
        run_uploaded = c1.button("Veri setini değerlendir", disabled=upload is None)
        run_demo = c2.button("Örnek veri setini değerlendir (data/example_dataset.csv)")
        if run_uploaded and upload is not None:
            if upload.size > 5_000_000:
                st.error("CSV en fazla 5 MB olabilir")
                return
            try:
                _show_csv_results(load_dataset(upload.getvalue()))
            except ValueError as exc:
                st.error(str(exc))
        elif run_demo:
            demo_path = Path(__file__).resolve().parent / "data" / "example_dataset.csv"
            if not demo_path.is_file():
                st.error("data/example_dataset.csv bulunamadı.")
                return
            _show_csv_results(load_dataset(demo_path.read_bytes()))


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
    st.dataframe([{"kural": rule, **row} for rule, row in report["rules"].items()],
                 hide_index=True, use_container_width=True)
    if report["mismatches"]:
        st.markdown("**Etiketler ile motor arasındaki farklar**")
        st.dataframe(report["mismatches"], hide_index=True, use_container_width=True)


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
                       "Örtüşen kural": ", ".join(r["ast_rules"])} for r in extras],
                     hide_index=True, use_container_width=True)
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
    authorship = analyze_authorship(snapshot)
    if authorship["valid"]:
        st.caption(f"YZ Benzerlik İndeksi (stilometrik): **%{authorship['ai_score']}** — "
                   f"{authorship['verdict_tr']} (güven: {authorship['confidence']}). "
                   "Olasılıksal göstergedir, kesin kanıt değildir.")
    _code_viewer(snapshot, result.issues)
    if result.findings:
        st.dataframe([{"Satır": f["line"], "Kural": f["rule"], "Kategori": _category_tr(f["category"]),
                       "Önem": _severity_tr(f["severity"]), "Bulgu": f["message"]} for f in result.issues],
                     hide_index=True, use_container_width=True)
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
        st.info("LLM için API anahtarınızı aşağıdaki **Bağlantı ayarları** bölümüne yapıştırın.")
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
        st.dataframe(_case_rows(result), hide_index=True, use_container_width=True)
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
                      for f in speeds], hide_index=True, use_container_width=True)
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
    report = hybrid.hybrid_report(code, after or None, cards, check, dyn, meta, extras)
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
            "- **Çok dosyalı proje ajanı:** *Proje ve Değerlendirme → Proje (ZIP)* sekmesi (Claude Tool-Use + Bağımlılık Grafiği + Docker Test).\n"
            "- **Sorun sınıflandırması:** her bulgunun kategorisi (güvenlik, performans, kod kokusu, stil...) kartlarda ve grafikte.\n"
            "- **Karşılaştırmalı değerlendirme:** *Proje ve Değerlendirme* sekmesi (İnsan vs YZ, kural kesinliği/duyarlılığı).")
    with st.expander("Hocaya doğru ve yanlış söylemek"):
        st.markdown(
            "- Doğru: \"Claude önce AST haritasını gördü, araçlarla ilgili dosyaları okuyup çapraz sorunları buldu; "
            "AST imzaları ve kuralları doğruladı; Docker proje testlerini koşup kapsamı ve davranışı ölçtü.\"\n"
            "- Yanlış: \"Araç kodu otomatik düzeltti ve doğruluğu kanıtladı.\" Düzeltmeyi LLM önerir; kanıt yalnızca "
            "denenen girdiler ve mevcut testler içindir.\n"
            "- Dinamik ölçüm bir bulgunun *giderildiğini* kanıtlamaz (ör. SQL enjeksiyonu); davranışın korunduğunu "
            "ve hızı gösterir.")
    with st.expander("Önerilen canlı gösterim akışı"):
        st.markdown(
            "1. *Hibrit İnceleme* sekmesinde tek dosya örneğiyle AST + LLM + dinamik akışı gösterin.\n"
            "2. *Proje ve Değerlendirme → Proje (ZIP)* sekmesinde **Hazır çok dosyalı örnek projeyi yükle** düğmesine basın.\n"
            "3. Bağımlılık grafiğini gösterin (`routes.py → db.py`), ardından **Projeyi Claude ile dinamik incele** deyin.\n"
            "4. Ajanın adım adım hangi dosyaları okuduğunu (Trace), çok dosyalı statik sözleşme doğrulamasını ve "
            "Docker/yerel test + satır kapsamı sonucunu **Karar Kartı** ile sunun.")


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