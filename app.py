"""Code Quality Studio: Streamlit arayüzü (statik analiz anahtarsız çalışır; LLM katmanı isteğe bağlıdır).

Çalıştırma:  streamlit run app.py
Gönderilen kod ayrıştırılır, çalıştırılmaz (yalnızca isteğe bağlı Docker benchmark'ı hariç).
"""
from __future__ import annotations

import ast
import json
from html import escape
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from quality_studio import history, hybrid, landing, llm, project_agent, project_index, reviewcard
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

APP_NAME = "Code Quality Studio"
ASSETS = Path(__file__).resolve().parent / "assets"

KEPT_STATE = (
    "hy_after", "hy_cases", "llm_key", "llm_base_url", "llm_provider", "llm_model_name", "llm_live", "llm_consent",
    "hy_show_elim", "hy_mode", "hy_consent", "hy_repeats", "hy_allow_change", "hy_rounds",
    "proj_cases", "proj_llm_key", "proj_llm_model", "proj_max_turns", "proj_llm_live",
    "proj_consent", "proj_allow_change", "proj_bench_mode", "proj_bench_consent",
    "cmp_left", "cmp_right", "cmp_preset", "dyn_before", "dyn_after",
    "bench_args", "bench_kwargs", "bench_repeats", "bench_mode", "bench_consent",
    "hist_source", "hist_url", "hist_path", "hist_commits", "hist_exclude",
)

BADGE_COLOR = {"ok": "green", "warn": "orange", "fail": "red", "na": "gray"}
BADGE_MARK = {"ok": "✓", "warn": "!", "fail": "✗", "na": "–"}
DEFAULT_CASES = '[{"etiket": "tipik", "args": [10], "kwargs": {}}]'
SPINNER_TEXT = "Çalışıyor (Docker modunda ilk çalıştırmada imaj indirilebilir)..."
STATUS_TR = {"ast_overlap": "AST ile örtüşüyor", "unverified": "Doğrulanmadı (öneri)"}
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


def _severity_tr(value: str) -> str:
    return SEVERITY_TR.get(value, value)


def _category_tr(value: str) -> str:
    return CATEGORY_TR.get(value, value)


def _read_upload(upload, limit: int = MAX_SOURCE_BYTES) -> str | None:
    if upload.size > limit:
        st.error(f"Dosya {limit // 1000} KB sınırını aşıyor")
        return None
    try:
        return upload.getvalue().decode("utf-8-sig")
    except UnicodeDecodeError:
        st.error("Dosya UTF-8 olmalı")
        return None


def _code_viewer(code: str, findings: list[dict], key_prefix: str = "cv") -> None:
    lines = sorted({f["line"] for f in findings})
    focus = st.selectbox("Bir bulguya git", [None, *lines], key=f"{key_prefix}_focus",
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
    for key, title in (("resolved_rules", "Çözülen bulgular"), ("introduced_rules", "Yeni bulgular")):
        if effect[key]:
            st.markdown(f"**{title}**")
            st.dataframe(effect[key], hide_index=True, width="stretch")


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
        st.write("Güvenli otomatik yama yok.")
        return None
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
    upload = st.file_uploader(".py dosyası yükle (en fazla 250 KB) veya kodu aşağıya yapıştır", type=["py"],
                              key="source_upload")
    if upload is not None:
        signature = (upload.name, upload.size)
        if st.session_state.get("upload_signature") != signature:
            text = _read_upload(upload)
            if text is not None:
                st.session_state["editor"] = text
                st.session_state["upload_signature"] = signature
    st.session_state.setdefault("editor", EXAMPLE)
    return st.text_area("Python kaynak kodu", key="editor", height=300)


def _run_analysis(code: str) -> bool:
    try:
        result = analyze(code)
    except ValueError as exc:
        st.error(str(exc))
        return False
    st.session_state.update(snapshot=code, result=result, patches=suggest(code) if result.valid else [])
    st.session_state.pop("after", None)
    return True


def _current_code() -> str:
    return st.session_state.get("snapshot") or st.session_state.get("editor", EXAMPLE)


def _static_tree(code: str, findings: list[dict]) -> None:
    st.markdown("##### Kod → AST ağacı")
    only_flagged = st.checkbox("Yalnızca bulgu çıkan düğümler", value=True, key="ast_only")
    st.code(tree_text(code, findings, only_flagged=only_flagged), language=None)


def _static_findings(code: str, findings: list[dict]) -> None:
    st.markdown("##### Düğüm eşleşmeleri")
    if findings:
        st.dataframe(finding_nodes(code, findings), hide_index=True, width="stretch")
        st.markdown("##### Kategori dağılımı")
        st.bar_chart(pd.Series(category_counts(findings), name="Bulgu"))
    else:
        st.success("Bu kodda bulgu çıkmadı.")


def _static_catalog(findings: list[dict]) -> None:
    st.markdown("##### Kural kataloğu")
    rows = rule_table(findings)
    only_hits = st.checkbox("Yalnızca tetiklenen kurallar", value=False, key="catalog_hits")
    shown = [r for r in rows if r["Bu kodda"] > 0] if only_hits else rows
    st.dataframe(shown, hide_index=True, width="stretch")


def _static_tab() -> None:
    st.subheader("Statik Analiz")
    code = _current_code()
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


def _docker_checklist() -> None:
    status = docker_status()
    steps = (("Docker CLI", status["cli"]), ("Docker servisi", status["daemon"]), ("Python imajı", status["image"]))
    cols = st.columns(3)
    for col, (label, ok) in zip(cols, steps):
        (col.success if ok else col.warning)(("✓ " if ok else "✗ ") + label)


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
    b1.button("Hibrit İnceleme sürümlerini al", on_click=_use_review_versions)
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
        st.info("İki sürümde de aynı isimli bir üst düzey fonksiyon olmalı.")
        return None
    function = st.selectbox("Ölçülecek fonksiyon", common, key="bench_fn")
    st.session_state.setdefault("bench_args", "[]")
    st.session_state.setdefault("bench_kwargs", "{}")
    st.session_state.setdefault("bench_repeats", 15)
    args_text = st.text_input("Konumsal argümanlar (JSON)", key="bench_args")
    kwargs_text = st.text_input("İsimli argümanlar (JSON)", key="bench_kwargs")
    repeats = st.slider("Tekrar sayısı", 3, 40, key="bench_repeats")
    try:
        args, kwargs = json.loads(args_text), json.loads(kwargs_text)
    except ValueError as exc:
        st.error(f"Geçersiz JSON: {exc}")
        return None
    return {"function": function, "args": args, "kwargs": kwargs, "repeats": repeats}


def _static_vs_dynamic(before: str, after: str, result: dict) -> None:
    summary = summarize(result)
    effect = impact(before, after)
    rows = []
    if effect["valid"]:
        rows.append({"Katman": "Statik (AST)",
                     "Sonuç": f"Skor {effect['score_before']} → {effect['score_after']}, "
                              f"{effect['resolved']} çözüldü, {effect['introduced']} yeni"})
    speed = f"{summary['speedup']:.2f}×" if summary["speedup"] else "ölçülemedi"
    rows.append({"Katman": "Dinamik (çalıştırma)",
                 "Sonuç": f"Çıktılar eşleşti · hız oranı {speed} ({summary['time_verdict']})"})
    st.table(pd.DataFrame(rows).set_index("Katman"))


def _benchmark_result(result: dict, before: str = "", after: str = "") -> None:
    if not result.get("ok"):
        st.error(result.get("error", "Ölçüm başarısız"))
        if "before_outcome" in result:
            st.caption(f"Önce: {result['before_outcome']} · Sonra: {result['after_outcome']}")
        return
    summary = summarize(result)
    b, a = result["before"], result["after"]
    st.success("Çıktılar eşleşti.")
    c1, c2, c3 = st.columns(3)
    c1.metric("Önce (medyan)", f"{b['median_ms']:.4f} ms")
    c2.metric("Sonra (medyan)", f"{a['median_ms']:.4f} ms")
    c3.metric("Hız oranı", f"{summary['speedup']:.2f}×" if summary["speedup"] else "yok")
    m1, m2 = st.columns(2)
    m1.metric("Önce bellek", f"{b['median_peak_bytes'] / 1024:.1f} KiB")
    m2.metric("Sonra bellek", f"{a['median_peak_bytes'] / 1024:.1f} KiB")
    st.info(f"**Süre:** {summary['time_verdict']} · **Bellek:** {summary['memory_verdict']}")
    if before and after:
        _static_vs_dynamic(before, after, result)
    st.download_button("Ölçüm JSON'unu indir", json.dumps(result, indent=2, ensure_ascii=False),
                       file_name="benchmark.json")


def _dynamic_tab() -> None:
    st.subheader("Dinamik Analiz")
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
        st.warning("Yerel mod kodu izole olmadan çalıştırır.")
        consent_text = "Kodun yerel ortamda çalıştırılacağını onaylıyorum"
        button_text = "Yerel ölçümü başlat"
    consent = st.checkbox(consent_text, key="bench_consent")
    if st.button(button_text, disabled=not consent, key="bench_run"):
        with st.spinner(SPINNER_TEXT):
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
                        api_key=ss.get("llm_key", ""), base_url=ss.get("llm_base_url", ""))


def _llm_intro() -> None:
    st.subheader("LLM Katmanı")
    st.markdown(
        "**Zincir:** `LLM önerir → AST doğrular → çalıştırma ölçer.`\n\n"
        "- Yalnızca motorun bulduğu `(kural, satır)` çiftleri için karar ve açıklama kabul edilir.\n"
        "- Düzeltmeler sözdizimi, imza korunumu ve yeni bulgu kontrolünden geçer.\n"
        "- Davranış eşitliği ve hız Docker/yerel çalıştırma ile ölçülür.")


def _llm_connection() -> tuple[llm.Settings, bool]:
    with st.expander("Bağlantı ayarları", expanded=not _llm_settings().resolved_key()):
        provider = st.selectbox("Sağlayıcı", list(llm.PROVIDERS), key="llm_provider")
        if llm.PROVIDERS.get(provider, {}).get("base_env"):
            st.text_input("API adresi (base URL)", key="llm_base_url", placeholder="https://llm.okul.edu.tr/v1",
                          help="OpenAI biçiminde /chat/completions sunan sunucunun adresi.")
        st.text_input("API anahtarı", type="password", key="llm_key")
        st.text_input("Model adı", key="llm_model_name")
        if st.button("Modelleri listele", key="llm_list_btn"):
            try:
                st.session_state["llm_models"] = llm.list_models(_llm_settings())
            except llm.LLMError as exc:
                st.error(str(exc))
        models = st.session_state.get("llm_models")
        if models:
            st.code(", ".join(models), language=None)
    st.session_state.setdefault("llm_live", True)
    live = st.toggle("Canlı çağrı yap", key="llm_live")
    return _llm_settings(), live


def _llm_badge(outcome: dict) -> None:
    if outcome["source"] == "canlı":
        st.caption(f"Canlı · {outcome['model']}")
        if outcome.get("requested") and outcome["requested"] != outcome["model"]:
            st.info(f"Yedek model kullanıldı: {outcome['model']}")
    else:
        st.warning(f"Kayıtlı yanıt · {outcome['model']}")


def _llm_run(name: str, func, code: str, findings: list[dict], settings: llm.Settings, live: bool) -> bool:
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
        st.warning("Kod değişti; yeniden çalıştırın.")
        return None
    return stored


# --------------------------------------------------------------------------- Sol Bar & VS Code Sekmeleri

def _demo_project_entries() -> list[dict]:
    return [_analyze_source(path, source.encode("utf-8"), None) for path, source in DEMO_PROJECT.items()]


def _set_project_files(files: list[dict]) -> None:
    st.session_state["proj_files"] = files
    st.session_state["proj_index"] = project_index.build_project_index(files)
    for key in ("proj_review", "proj_bench", "proj_cases", "open_code_tabs"):
        st.session_state.pop(key, None)
    st.session_state["active_center_tab"] = "__home__"


def _insert_tree_path(root: dict, parts: list[str], full_path: str) -> None:
    node = root
    for folder in parts[:-1]:
        node = node["dirs"].setdefault(folder, {"dirs": {}, "files": []})
    node["files"].append((parts[-1], full_path))


def _build_file_tree(paths: list[str]) -> dict:
    root: dict = {"dirs": {}, "files": []}
    for path in sorted(paths):
        _insert_tree_path(root, path.split("/"), path)
    return root


def _open_code_tab(path: str) -> None:
    tabs = list(st.session_state.get("open_code_tabs", []))
    if path not in tabs:
        tabs.append(path)
    st.session_state["open_code_tabs"] = tabs
    st.session_state["active_center_tab"] = path


def _close_code_tab(path: str) -> None:
    tabs = [t for t in st.session_state.get("open_code_tabs", []) if t != path]
    st.session_state["open_code_tabs"] = tabs
    if st.session_state.get("active_center_tab") == path:
        st.session_state["active_center_tab"] = tabs[-1] if tabs else "__home__"


def _tree_container(depth: int):
    if depth <= 0:
        return st
    pad = min(depth, 3) * 0.12
    _, col = st.columns([pad, 1.0 - pad])
    return col


def _render_tree_file(name: str, full_path: str, index: dict, depth: int) -> None:
    meta = index["files"][full_path]
    non_ai = sum(1 for f in meta["findings"] if f["category"] != "AI Pattern")
    badge = f" · {non_ai}" if non_ai else ""
    is_active = st.session_state.get("active_center_tab") == full_path
    box = _tree_container(depth)
    if box.button(f"🐍 {name}{badge}", key=f"tree_f_{full_path}",
                  type="primary" if is_active else "secondary", width="stretch"):
        _open_code_tab(full_path)
        st.rerun()


def _render_tree_dir(folder: str, sub: dict, index: dict, depth: int, prefix: str) -> None:
    key = f"{prefix}{folder}"
    collapsed = set(st.session_state.get("proj_collapsed_dirs", set()))
    expanded = key not in collapsed
    box = _tree_container(depth)
    if box.button(f"{'▾' if expanded else '▸'} 📁 {folder}", key=f"tree_d_{key}", width="stretch"):
        if expanded:
            collapsed.add(key)
        else:
            collapsed.discard(key)
        st.session_state["proj_collapsed_dirs"] = collapsed
        st.rerun()
    if expanded:
        _render_tree_node(sub, index, depth + 1, f"{key}/")


def _render_tree_node(node: dict, index: dict, depth: int = 0, prefix: str = "") -> None:
    for folder, sub in sorted(node["dirs"].items()):
        _render_tree_dir(folder, sub, index, depth, prefix)
    for name, full_path in node["files"]:
        _render_tree_file(name, full_path, index, depth)


def _project_explorer() -> None:
    st.markdown('<div class="qs-rail-title">Proje (ZIP)</div>', unsafe_allow_html=True)
    archive = st.file_uploader("Proje ZIP dosyası", type=["zip"], key="project_zip", label_visibility="collapsed")
    if archive is not None:
        sig = (archive.name, archive.size)
        if st.session_state.get("proj_zip_sig") != sig:
            try:
                _set_project_files(scan_archive(archive.getvalue()))
                st.session_state["proj_zip_sig"] = sig
            except ValueError as exc:
                st.error(str(exc))
    if st.button("Örnek projeyi yükle", key="proj_demo_btn", width="stretch"):
        _set_project_files(_demo_project_entries())
        st.rerun()
    index = st.session_state.get("proj_index")
    if not index:
        return
    st.markdown('<div class="qs-rail-title" style="margin-top:18px">Dosyalar</div>', unsafe_allow_html=True)
    _render_tree_node(_build_file_tree(list(index["files"])), index)


# --------------------------------------------------------------------------- Sayfa başlığı ve durum rozetleri

def _status_chips() -> str:
    status = docker_status()
    if status["daemon"]:
        dyn = ("ok", "Docker hazır")
    else:
        dyn = ("warn", "Docker kapalı") if status["cli"] else ("off", "Docker yok · yerel mod")
    settings = _llm_settings()
    llm_chip = ("ok", f"LLM: {settings.provider}") if settings.resolved_key() else ("off", "LLM anahtarı yok")
    chips = [("ok", "Statik analiz hazır"), dyn, llm_chip]
    return "".join(f'<span class="qs-chip {cls}">{escape(text)}</span>' for cls, text in chips)


def _page_header(eyebrow: str, title: str, text: str) -> None:
    st.markdown(f'<div class="qs-hero"><div><div class="qs-eyebrow">{escape(eyebrow)}</div>'
                f'<h1>{escape(title)}</h1><p>{escape(text)}</p></div>'
                f'<div class="qs-status">{_status_chips()}</div></div>', unsafe_allow_html=True)


# --------------------------------------------------------------------------- Proje Hibrit İnceleme (Çok Dosyalı)

def _project_map_section(files: list[dict], index: dict) -> None:
    st.markdown("##### Proje Haritası ve Statik AST Özeti")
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
                              for e in index["edges"]], hide_index=True, width="stretch")
    with t2:
        rows = [{"Dosya": m["path"], "Satır": m["lines"], "Skor": m["score"] or "–",
                 "Bulgu": len([f for f in m["findings"] if f["category"] != "AI Pattern"]),
                 "Fonksiyon": len(m["functions"]), "Sınıf": len(m["classes"])}
                for m in index["files"].values()]
        st.dataframe(rows, hide_index=True, width="stretch")
    with t3:
        st.dataframe([{"Dosya": f["file"], "Satır": f["line"], "Kural": f["rule"],
                       "Kategori": _category_tr(f["category"]), "Önem": _severity_tr(f["severity"]),
                       "Bulgu": f["message"]} for f in summary["findings"]], hide_index=True, width="stretch")
    entries = analyzed(files)
    d1, d2, _ = st.columns([1, 1, 3])
    d1.download_button("SARIF indir", to_sarif(entries), file_name="results.sarif.json", key="proj_sarif")
    d2.download_button("JSON indir", to_json(entries), file_name="project_review.json", key="proj_json")


def _project_llm_settings() -> tuple[llm.Settings, bool, int]:
    ss = st.session_state
    ss.setdefault("proj_llm_model", "claude-haiku-5-5")
    ss.setdefault("proj_max_turns", 6)
    ss.setdefault("proj_llm_live", True)
    with st.expander("Claude bağlantı ayarları", expanded=not ss.get("proj_llm_key") and not ss.get("llm_key")):
        st.selectbox("Sağlayıcı", ["Anthropic Claude"], key="proj_llm_provider")
        st.text_input("Anthropic API anahtarı", type="password", key="proj_llm_key")
        st.text_input("Model adı", key="proj_llm_model")
        max_turns = st.slider("Maksimum ajan turu", 2, 8, key="proj_max_turns")
    live = st.toggle("Canlı çağrı yap", key="proj_llm_live")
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
        st.caption(f"Token — Girdi: {usage.get('input_tokens', 0)} · "
                   f"Önbellek: {usage.get('cache_read_input_tokens', 0)} · "
                   f"Çıktı: {usage.get('output_tokens', 0)}")
    trace = review.get("trace") or []
    with st.expander(f"Ajan izleme günlüğü ({len(trace)})", expanded=bool(trace)):
        if trace:
            st.dataframe([{"Tur": t["turn"], "Araç": t["tool"], "Parametre": json.dumps(t["input"], ensure_ascii=False),
                           "Durum": "Hata" if t["error"] else "OK"} for t in trace],
                         hide_index=True, width="stretch")
    cross = data.get("capraz_bulgular") or []
    if cross:
        st.markdown("##### Çapraz dosya bulguları")
        st.markdown("".join(_cross_finding_card(item) for item in cross), unsafe_allow_html=True)
    verdicts = data.get("dogrulama_kararlari") or []
    if verdicts:
        with st.expander(f"AST kararları ({len(verdicts)})", expanded=True):
            st.markdown("".join(_verdict_card_html(item) for item in verdicts), unsafe_allow_html=True)


def _project_agent_section(files: list[dict], index: dict) -> dict | None:
    st.markdown("##### Claude Proje Ajanı (Dinamik İnceleme)")
    settings, live, max_turns = _project_llm_settings()
    has_key = bool(settings.resolved_key())
    if not has_key:
        st.info("Claude API anahtarı girilmedi.")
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
    patches = (review or {}).get("data", {}).get("yamalar") or []
    if not patches:
        return [], None
    st.markdown("##### Çok Dosyalı Öneriler ve Statik Sözleşme Kontrolü")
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
        c1.metric("Senaryo Önce", f"{b['median_ms']:.4f} ms")
        c2.metric("Senaryo Sonra", f"{a['median_ms']:.4f} ms")
        c3.metric("Hız oranı", f"{info['speedup']:.2f}×" if info.get("speedup") else "–")
    if dyn.get("coverage"):
        st.dataframe([{"Dosya": k, "Çalışan satır": v} for k, v in dyn["coverage"].items()],
                     hide_index=True, width="stretch")


def _project_dynamic_section(index: dict, selected: list[dict], check: dict | None) -> None:
    if not selected:
        return
    st.markdown("##### Dinamik Proje Doğrulaması ve Karar Kartı")
    if index["test_files"]:
        st.success(f"Test dosyaları: {', '.join(index['test_files'])}")
    st.session_state.setdefault("proj_cases", "[]")
    cases, cases_err = _parse_project_cases(st.text_area("Ek çok dosyalı test senaryoları (JSON)",
                                                         key="proj_cases", height=160))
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
    allow_change = st.checkbox("Davranış değişikliği bekleniyor", key="proj_allow_change")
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


def _render_tab_row(chunk: list[str], active_tab: str, include_home: bool) -> None:
    widths = ([1.9] if include_home else []) + [w for _ in chunk for w in (1.9, 0.45)]
    used = sum(widths)
    if used < 12.0:
        widths.append(12.0 - used)
    cols = st.columns(widths, gap="small")
    idx = 0
    if include_home:
        cols[0].markdown('<div class="qs-tabbar"></div>', unsafe_allow_html=True)
        if cols[0].button("◈ Proje Özeti", key="vstab_home",
                          type="primary" if active_tab == "__home__" else "secondary", width="stretch"):
            st.session_state["active_center_tab"] = "__home__"
            st.rerun()
        idx = 1
    for path in chunk:
        name = path.rsplit("/", 1)[-1]
        is_active = active_tab == path
        if cols[idx].button(f"🐍 {name}", key=f"vstab_open_{path}",
                            type="primary" if is_active else "secondary", width="stretch"):
            st.session_state["active_center_tab"] = path
            st.rerun()
        if cols[idx + 1].button("✕", key=f"vstab_close_{path}", width="stretch"):
            _close_code_tab(path)
            st.rerun()
        idx += 2


def _render_vscode_tabs(index: dict) -> str:
    open_tabs = [p for p in st.session_state.get("open_code_tabs", []) if p in index["sources"]]
    st.session_state["open_code_tabs"] = open_tabs
    active = st.session_state.get("active_center_tab", "__home__")
    if active != "__home__" and active not in open_tabs:
        active = "__home__"
        st.session_state["active_center_tab"] = active
    _render_tab_row(open_tabs[:4], active, include_home=True)
    for start in range(4, len(open_tabs), 5):
        _render_tab_row(open_tabs[start:start + 5], active, include_home=False)
    return active


def _render_open_file_view(path: str, index: dict) -> None:
    source = index["sources"][path]
    meta = index["files"][path]
    findings = meta["findings"]
    st.markdown(f'<div class="qs-file-bar"><span>📄 {escape(path)}</span>'
                f'<span>{meta["lines"]} satır · Skor {meta["score"] or "–"}</span></div>',
                unsafe_allow_html=True)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Satır", meta["lines"])
    c2.metric("Skor", meta["score"] if meta["score"] is not None else "–")
    c3.metric("Bulgu", len([f for f in findings if f["category"] != "AI Pattern"]))
    c4.metric("Fonksiyon", len(meta["functions"]))
    _code_viewer(source, findings, key_prefix=f"file_{hash(path)}")
    if findings:
        with st.expander(f"Dosya bulguları ({len(findings)})", expanded=False):
            st.dataframe([{"Satır": f["line"], "Kural": f["rule"], "Kategori": _category_tr(f["category"]),
                           "Önem": _severity_tr(f["severity"]), "Bulgu": f["message"]} for f in findings],
                         hide_index=True, width="stretch")


def _project_tab() -> None:
    _page_header("Çok dosyalı inceleme", "Proje incelemesi",
                 "Bir .zip projesi yükleyin: dosyalar arası bağımlılıklar, çapraz dosya bulguları ve "
                 "çok dosyalı düzeltme önerileri tek ekranda.")
    explorer, content = st.columns([1, 3.2], gap="large")
    with explorer:
        _project_explorer()
    with content:
        _project_content()


def _project_content() -> None:
    files = st.session_state.get("proj_files")
    index = st.session_state.get("proj_index")
    if not files or not index:
        st.markdown('<div class="qs-empty"><h3>Henüz proje yok</h3>'
                    '<p>Soldan bir .zip yükleyin veya örnek projeyi açın.</p></div>', unsafe_allow_html=True)
        return
    active = _render_vscode_tabs(index)
    if active != "__home__":
        _render_open_file_view(active, index)
        return
    _project_map_section(files, index)
    review = _project_agent_section(files, index)
    selected, check = _project_patches_section(index, review)
    _project_dynamic_section(index, selected, check)


# --------------------------------------------------------------------------- İnsan vs YZ & Kural Değerlendirmesi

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
                  for k, s in result["labels"].items()], hide_index=True, width="stretch")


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
    if info["aip_findings"]:
        with st.expander(f"Tetiklenen AIP kuralları ({len(info['aip_findings'])})"):
            st.dataframe([{"Satır": f["line"], "Kural": f["rule"], "Açıklama": f["message"]}
                          for f in info["aip_findings"]], hide_index=True, width="stretch")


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
    st.dataframe(cmp["feature_rows"], hide_index=True, width="stretch")
    sig_left, sig_right = st.columns(2)
    with sig_left:
        _render_authorship_signals("Kod A Sinyalleri", cmp["first"])
    with sig_right:
        _render_authorship_signals("Kod B Sinyalleri", cmp["second"])


def _pair_compare_tab() -> None:
    default_pair = next(iter(PAIR_EXAMPLES.values()))
    st.session_state.setdefault("cmp_left", default_pair[0])
    st.session_state.setdefault("cmp_right", default_pair[1])
    c1, c2 = st.columns([3, 1])
    c1.selectbox("Hazır örnek çifti", list(PAIR_EXAMPLES), key="cmp_preset")
    c2.button("Seçili örneği yükle", on_click=_load_pair_example, key="cmp_load_btn")
    left_col, right_col = st.columns(2)
    code_a = left_col.text_area("Kod A", key="cmp_left", height=270)
    code_b = right_col.text_area("Kod B", key="cmp_right", height=270)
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
        st.dataframe(_comparison_rows(pair), hide_index=True, width="stretch")
        st.caption(f"Fisher exact p: {pair['syntax_error_fisher_p']}")
    det_eval = evaluate_authorship_dataset(samples)
    bm = det_eval["binary_metrics"]
    if bm["total"]:
        d1, d2, d3, d4 = st.columns(4)
        d1.metric("Accuracy", bm["accuracy"] or 0)
        d2.metric("Precision", bm["precision"] or 0)
        d3.metric("Recall", bm["recall"] or 0)
        d4.metric("F1", bm["f1"] or 0)
    st.download_button("Değerlendirme JSON'unu indir", json.dumps(result, indent=2, ensure_ascii=False),
                       file_name="evaluation.json")


def _dataset_tab() -> None:
    _page_header("Karşılaştırmalı değerlendirme", "İnsan ve YZ kodu",
                 "Aynı görevlerin insan ve YZ çözümlerini eşleştirilmiş olarak karşılaştırın (MBPP çalışması: "
                 "Wilcoxon, McNemar, Holm), iki kodu yan yana inceleyin ya da kendi CSV veri setinizi sınayın.")
    t0, t1, t2 = st.tabs(["MBPP çalışması", "İki Kodu Karşılaştır (İnsan vs YZ)", "Toplu Veri Seti (CSV)"])
    with t0:
        _study_tab()
    with t1:
        _pair_compare_tab()
    with t2:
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


STUDY_RESULTS = Path(__file__).resolve().parent / "data" / "study" / "results.json"


def _study_empty() -> None:
    st.html('<div class="qs-empty"><h3>Henüz çalışma sonucu yok</h3>'
            '<p>Aynı MBPP görevlerinin insan ve YZ çözümleri testlerle doğrulanıp eşleştirilmiş olarak karşılaştırılır. '
            'Sonuç üretmek için README\'deki "İnsan vs YZ çalışması" adımlarını uygulayın.</p></div>')
    st.code("python -m quality_studio.study prepare --limit 200\n"
            "export QS_LLM_API_KEY='...'   # anahtar dosyaya yazılmaz\n"
            "python -m quality_studio.study generate --provider \"OpenAI uyumlu (özel adres)\" "
            "--base-url https://... --model ...\n"
            "python -m quality_studio.study analyze", language="bash")


def _study_metric_chart(model: dict) -> None:
    rows = [{"Ölçüt": r["name"], "r": r["rank_biserial"],
             "Sonuç": "anlamlı (p<0.05)" if r["p_holm"] < 0.05 else "anlamlı değil"} for r in model["metrics"]]
    chart = alt.Chart(pd.DataFrame(rows)).mark_bar().encode(
        x=alt.X("r:Q", title="Etki büyüklüğü r  (−: insan yüksek, +: YZ yüksek)", scale=alt.Scale(domain=[-1, 1])),
        y=alt.Y("Ölçüt:N", sort=None, title=None),
        color=alt.Color("Sonuç:N", scale=alt.Scale(domain=["anlamlı (p<0.05)", "anlamlı değil"],
                                                   range=["#006BFF", "#C9D6E6"]),
                        legend=alt.Legend(orient="top", title=None)),
        tooltip=["Ölçüt", "r", "Sonuç"]).properties(height=34 * len(rows))
    st.altair_chart(chart, width="stretch")


def _study_tab() -> None:
    if not STUDY_RESULTS.is_file():
        _study_empty()
        return
    result = json.loads(STUDY_RESULTS.read_text(encoding="utf-8"))
    meta = result.get("meta", {})
    st.caption(f"MBPP {meta.get('split', '')} bölümü · {meta.get('tasks', '?')} görev · analiz "
               f"{result.get('analyzed_at', '')[:10]} · insan çözümlerinin test geçme oranı "
               f"%{result['human_pass_rate'] * 100:.1f}")
    for model in result["models"]:
        st.markdown(f"##### {model['label']}")
        cols = st.columns(4)
        cols[0].metric("Eşleşmiş çift", model["pairs"])
        cols[1].metric("YZ test geçme oranı", f"%{model['pass_rate_ai'] * 100:.1f}")
        cols[2].metric("YZ indeksi ROC AUC", model["detector_auc"])
        cols[3].metric("İnsana neredeyse aynı çözüm", model["near_copies"])
        _study_metric_chart(model)
        st.dataframe([{"Ölçüt": r["name"], "Ortanca insan": r["median_human"], "Ortanca YZ": r["median_ai"],
                       "r": r["rank_biserial"], "Etki": r["effect"], "p (Holm)": round(r["p_holm"], 4)}
                      for r in model["metrics"]], hide_index=True, width="stretch")
        st.dataframe([{"Kategori": c["category"], "İnsan": f"%{c['human_rate'] * 100:.1f}",
                       "YZ": f"%{c['ai_rate'] * 100:.1f}", "p (Holm)": round(c["p_holm"], 4)}
                      for c in model["categories"]], hide_index=True, width="stretch")
    st.caption("Ayrıntılı tablo ve yöntem: docs/INSAN_VS_YZ_SONUCLARI.md")


def _evaluation_tab() -> None:
    _page_header("Ölçülebilir doğruluk", "Kural değerlendirmesi",
                 "Elle etiketlenmiş kod parçaları üzerinde her kuralın precision, recall ve F1 değerleri.")
    if not st.button("Değerlendirmeyi çalıştır", type="primary"):
        return
    report = evaluate()
    micro = report["micro"]
    cols = st.columns(4)
    cols[0].metric("Vaka", report["cases"])
    cols[1].metric("Precision", micro["precision"])
    cols[2].metric("Recall", micro["recall"])
    cols[3].metric("F1", micro["f1"])
    st.dataframe([{"kural": rule, **row} for rule, row in report["rules"].items()],
                 hide_index=True, width="stretch")
    if report["mismatches"]:
        st.dataframe(report["mismatches"], hide_index=True, width="stretch")


# --------------------------------------------------------------------------- Hibrit İnceleme (Tek Dosya)

def _badge_lines(badges: list[dict]) -> None:
    for badge in badges:
        color, mark = BADGE_COLOR[badge["status"]], BADGE_MARK[badge["status"]]
        st.markdown(f":{color}[**{badge['layer']} {mark}**] {badge['text']}")


def _md_safe(text: str) -> str:
    return str(text).replace("[", "\\[").replace("]", "\\]")


def _llm_note_block(card: dict) -> None:
    note, verdict = card["note"], card["verdict"]
    if not note:
        return
    if verdict == "yanlis_pozitif":
        st.markdown(f":gray[**LLM bu bulguyu eledi (yanlış pozitif):** {_md_safe(note['gerekce'])}]")
        if card["risky_elimination"]:
            st.warning("Yüksek önemli bir bulgu elendi.")
        return
    if verdict == "baglama_bagli":
        st.markdown(f":orange[**Bağlama bağlı:** {_md_safe(note['gerekce'])}]")
    elif verdict == "onayla" and note.get("gerekce"):
        st.markdown(f":green[**LLM onayladı:** {_md_safe(note['gerekce'])}]")
    text = f"**LLM açıklaması**\n\n{note['neden']}"
    if note.get("duzeltme"):
        text += f"\n\n**Öneri:** {note['duzeltme']}"
    st.info(text)


def _hybrid_card(card: dict, code: str, patches: list[dict]) -> None:
    f = card["finding"]
    with st.container(border=True):
        st.html(reviewcard.card(code, f, card["verdict"], reviewcard.patch_for(f, patches)))
        if card["note"] or card["badges"]:
            with st.expander("Doğrulama kanıtları ve LLM notu"):
                st.caption(f"Güven: {CONFIDENCE_TR.get(f['confidence'], f['confidence'])} · kaynak: "
                           f"{LAYER_LABEL.get(f.get('source', 'AST'), f.get('source', 'AST'))}")
                _llm_note_block(card)
                _badge_lines(card["badges"])


def _llm_code_view(code: str, findings: list[dict], cards: list[dict], review: dict) -> None:
    notes = hybrid.code_annotations(cards, review["data"].get("ek_sorunlar"))
    if not notes:
        return
    st.markdown("##### Kodun üstünde LLM kararları")
    height = min(900, max(260, 110 + len(code.splitlines()) * 23 + len(notes) * 62))
    components.html(render_code(code, findings, annotations=notes), height=height, scrolling=True)


def _hybrid_cards(cards: list[dict], code: str) -> None:
    if not cards:
        st.success("Bulgu çıkmadı. Kod, kural kataloğundaki hiçbir sorunu tetiklemedi.")
        return
    patches = st.session_state.get("patches") or []
    categories = sorted({c["finding"]["category"] for c in cards})
    left, right = st.columns(2)
    chosen_categories = left.multiselect("Kategoriler", categories, default=categories, format_func=_category_tr)
    chosen_severities = right.multiselect("Önem", SEVERITIES, default=SEVERITIES, format_func=_severity_tr)
    st.session_state.setdefault("hy_show_elim", True)
    show_eliminated = st.checkbox("Elenen bulguları göster", key="hy_show_elim")
    visible = [c for c in cards if c["finding"]["category"] in chosen_categories
               and c["finding"]["severity"] in chosen_severities]
    order = {s: i for i, s in enumerate(SEVERITIES)}
    visible.sort(key=lambda c: (order.get(c["finding"]["severity"], 9), c["finding"]["line"]))
    for card in visible:
        if card["verdict"] != "yanlis_pozitif":
            _hybrid_card(card, code, patches)
    eliminated = [c for c in visible if c["verdict"] == "yanlis_pozitif"]
    if eliminated and show_eliminated:
        st.markdown("##### Elenen bulgular")
        for card in eliminated:
            _hybrid_card(card, code, patches)


def _verdict_overview(cards: list[dict], result) -> None:
    summary = hybrid.verdict_summary(cards, result.metrics["nonblank_lines"])
    cols = st.columns(5)
    cols[0].metric("AST bulgusu", summary["toplam"])
    cols[1].metric("LLM onayladı", summary["onayla"])
    cols[2].metric("Bağlama bağlı", summary["baglama_bagli"])
    cols[3].metric("LLM eledi", summary["yanlis_pozitif"])
    cols[4].metric("Karar gelmedi", summary["karar_yok"])
    st.caption(f"Skor: AST **{summary['skor_ast']}** · LLM elemesinden sonra **{summary['skor_llm_sonrasi']}**")
    if summary["riskli_eleme"]:
        st.warning(f"{summary['riskli_eleme']} yüksek önemli bulgu elendi.")


def _hybrid_extra_issues(review: dict) -> None:
    extras = review["data"].get("ek_sorunlar") or []
    if not extras:
        return
    st.markdown("##### AST'nin kaçırdığı anlamsal sorunlar (LLM)")
    st.dataframe([{"Satır": r["line"], "Kategori": _category_tr(r["category"]), "Başlık": r["title"],
                   "Neden": r["why"], "Öneri": r["fix"], "Durum": STATUS_TR[r["status"]],
                   "Örtüşen kural": ", ".join(r["ast_rules"])} for r in extras],
                 hide_index=True, width="stretch")


def _hybrid_analysis():
    code = _load_editor()
    left, right = st.columns([1, 3])
    clicked = left.button("İncelemeyi başlat", type="primary", width="stretch")
    live = right.toggle("Kod değiştikçe yeniden incele", value=True, key="live_analysis")
    stale = "snapshot" in st.session_state and st.session_state["snapshot"] != code
    first = "snapshot" not in st.session_state
    if (clicked or first or (live and stale)) and not _run_analysis(code):
        return code, None
    result = st.session_state.get("result")
    if result is None:
        return code, None
    snapshot = st.session_state["snapshot"]
    if not result.valid:
        st.error("Geçersiz Python sözdizimi: " + result.findings[0].why)
        return snapshot, None
    return snapshot, result


def _review_summary(snapshot: str, result) -> None:
    defects = [f for f in result.issues if f["category"] != "AI Pattern"]
    st.html(reviewcard.stats(defects, result.metrics["score"]))
    authorship = analyze_authorship(snapshot)
    ai_count = len(result.issues) - len(defects)
    note = (f"YZ benzerlik indeksi <b>%{authorship['ai_score']}</b> ({escape(authorship['verdict_tr'])}) · "
            if authorship["valid"] else "")
    st.markdown(f'<div class="qs-note">{note}YZ kalıbı göstergesi <b>{ai_count}</b> · '
                f'en yüksek karmaşıklık <b>{result.metrics["complexity_max_function"]}</b> · '
                f'noqa ile bastırılan <b>{result.suppressed}</b></div>', unsafe_allow_html=True)


def _ast_section(snapshot: str, result) -> None:
    _code_viewer(snapshot, result.issues, key_prefix="hy")
    if result.findings:
        st.dataframe([{"Satır": f["line"], "Kural": f["rule"], "Kategori": _category_tr(f["category"]),
                       "Önem": _severity_tr(f["severity"]), "Bulgu": f["message"]} for f in result.issues],
                     hide_index=True, width="stretch")


def _hybrid_run(code: str, findings: list[dict], settings: llm.Settings, live: bool) -> bool:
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
    if data.get("degisiklik_yok"):
        st.info("LLM kodda değişiklik önermedi.")
    elif data["kod"] is None:
        st.warning("Model düzeltilmiş kod döndürmedi.")


def _quick_patches(snapshot: str) -> None:
    with st.expander("Kural tabanlı hızlı yamalar"):
        patched = _patch_panel(snapshot, st.session_state["patches"])
        if patched is not None:
            st.session_state["hy_after"] = patched
            st.session_state["hy_after_for"] = snapshot
            st.rerun()


def _hybrid_llm_step(snapshot: str, findings: list[dict], settings: llm.Settings, live: bool, review) -> bool:
    has_key = bool(settings.resolved_key())
    if not has_key:
        st.info("LLM için API anahtarınızı bağlantı ayarlarına girin.")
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
    st.markdown("##### Önerileri uygula: Önce | Sonra")
    _quick_patches(snapshot)
    st.session_state.setdefault("hy_after", "")
    left, right = st.columns(2)
    left.caption(f"Önce · {len(analyze(snapshot).findings)} bulgu")
    left.code(snapshot, language="python")
    right.text_area("Sonra sürümü", key="hy_after", height=260)
    if check is None:
        return
    (st.success if check["verified"] else st.error)(
        "Statik doğrulama geçti." if check["verified"] else "Statik doğrulama başarısız.")
    _check_table(check)
    if check["effect"]:
        _impact_metrics(check["effect"])
    if review and review["data"]["degisiklikler"]:
        st.markdown("**Değişiklikler:** " + "; ".join(review["data"]["degisiklikler"]))
    _hybrid_compare_details(snapshot, after, check)


def _hybrid_compare_details(snapshot: str, after: str, check: dict) -> None:
    if not check["effect"]:
        return
    with st.expander("Yan yana fark, metrikler ve indirmeler"):
        lines = max(len(snapshot.splitlines()), len(after.splitlines()))
        components.html(render_side_by_side(snapshot, after, analyze(snapshot).issues, analyze(after).issues),
                        height=min(700, max(240, 110 + lines * 23)), scrolling=True)
        _impact_tables(check["effect"])
        _impact_downloads(snapshot, after, check["effect"])
    st.session_state["after_edit"] = after


def _hybrid_dynamic(snapshot: str, after: str) -> dict | None:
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
    if result.get("cases"):
        st.dataframe(_case_rows(result), hide_index=True, width="stretch")
    if not result.get("ok"):
        st.error(result.get("error", "Ölçüm başarısız"))
        return
    speeds = hybrid.function_speeds(result)
    if speeds:
        st.dataframe([{"Fonksiyon": f["function"], "Girdi": f["case"], "Önce (ms)": round(f["before_ms"], 4),
                       "Sonra (ms)": round(f["after_ms"], 4),
                       "Hız oranı": f"{f['speedup']:.2f}×" if f["speedup"] else "–",
                       "Sonuç": "daha hızlı" if f["faster"] else ("YAVAŞ" if f["slower"] else "benzer")}
                      for f in speeds], hide_index=True, width="stretch")


def _hybrid_mode_and_consent() -> tuple[str, bool]:
    status = docker_status()
    mode_label = st.selectbox("Çalışma modu", [MODE_DOCKER, MODE_LOCAL], index=0 if status["daemon"] else 1,
                              key="hy_mode")
    mode = "docker" if mode_label == MODE_DOCKER else "yerel"
    if mode == "docker":
        text = "Kodun Docker içinde çalıştırılacağını anlıyorum"
    else:
        st.warning("Yerel yedek mod kodu izole olmadan çalıştırır.")
        text = "Kodun yerel ortamda çalıştırılacağını onaylıyorum"
    return mode, st.checkbox(text, key="hy_consent")


def _coverage_box(snapshot: str, after: str, cases: list[dict], default_function: str) -> None:
    coverage = hybrid.test_coverage(snapshot, after, cases, default_function)
    if coverage["untested"]:
        st.warning(hybrid.coverage_text(coverage))
    elif coverage["changed"]:
        st.success(hybrid.coverage_text(coverage))


def _hybrid_measure(snapshot: str, after: str, review) -> None:
    st.markdown("##### Dinamik analiz: çalıştırarak ölç")
    if not after.strip():
        return
    info = hybrid.measurability(snapshot, after)
    if info["reason"]:
        st.warning("Dinamik ölçüm yapılamıyor: " + info["reason"])
        return
    suggested = (review or {}).get("data", {}).get("fonksiyon")
    functions = info["functions"]
    function = st.selectbox("Varsayılan fonksiyon", functions,
                            index=functions.index(suggested) if suggested in functions else 0)
    st.session_state.setdefault("hy_cases", DEFAULT_CASES)
    text = st.text_area("Test girdileri (JSON)", key="hy_cases", height=180)
    cases, error = hybrid.parse_cases(text)
    if not error:
        _coverage_box(snapshot, after, cases, function)
    mode, consent = _hybrid_mode_and_consent()
    st.session_state.setdefault("hy_repeats", 10)
    repeats = st.slider("Tekrar sayısı", 3, 40, key="hy_repeats")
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


def _hybrid_verdict(code: str, after: str, cards: list[dict], check: dict | None, dyn: dict | None,
                    review=None) -> None:
    st.markdown("##### Karar kartı")
    allow_change = st.checkbox("Çıktı değişikliği bekleniyor", key="hy_allow_change")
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
                              f"{summary['yanlis_pozitif']} elendi"})
    st.table(pd.DataFrame(rows).set_index("Katman"))
    stored = st.session_state.get("hy_review") or {}
    meta = {"source": stored.get("source"), "model": stored.get("model")}
    extras = (review or {}).get("data", {}).get("ek_sorunlar")
    report = hybrid.hybrid_report(code, after or None, cards, check, dyn, meta, extras)
    st.download_button("Hibrit raporu indir (JSON)", json.dumps(report, indent=2, ensure_ascii=False),
                       file_name="hybrid_report.json")


def _hybrid_dynamic_runner(snapshot: str):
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
    if not after.strip() or check is None or not findings:
        return
    st.markdown("##### Geri bildirimle yeniden düzelttir")
    runner = _hybrid_dynamic_runner(snapshot)
    st.session_state.setdefault("hy_rounds", hybrid.MAX_REFINE_ROUNDS)
    rounds = st.slider("Maksimum tur", 1, hybrid.MAX_REFINE_ROUNDS, key="hy_rounds")
    if not st.button("Kabul edilene kadar geri bildirimle düzelttir", key="hy_refine_btn", disabled=not ready):
        return
    with st.spinner("LLM geri bildirimle düzeltiyor..."):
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
    with st.expander("Düzelttirme geçmişi", expanded=True):
        st.table(pd.DataFrame([{"Tur": h["tur"], "Karar": h["baslik"],
                                "Nedenler": " | ".join(h["nedenler"]) or "—",
                                "Hata": h.get("hata", "")} for h in history]).set_index("Tur"))


def _hybrid_tab() -> None:
    pending = st.session_state.pop("hy_pending_after", None)
    if pending is not None:
        st.session_state["hy_after"], st.session_state["hy_after_for"] = pending
    _page_header("Kod incelemesi", "Kodunu incele",
                 "Python kodunu yapıştır veya yükle. Statik analiz (AST) sorunları bulur, isteğe bağlı LLM katmanı "
                 "doğrular ve açıklar; her bulgu neden sorun olduğu ve nasıl düzeltileceğiyle gelir.")
    snapshot, result = _hybrid_analysis()
    if result is None:
        return
    _review_summary(snapshot, result)
    findings = result.issues
    t_findings, t_code, t_llm, t_fix = st.tabs(["Bulgular", "Kod görünümü", "LLM doğrulama", "Düzelt ve ölç"])
    with t_llm:
        settings, live = _llm_connection()
        review = _llm_fresh("hy_review", snapshot)
        ready = _hybrid_llm_step(snapshot, findings, settings, live, review)
        if review:
            _hybrid_extra_issues(review)
    st.session_state.setdefault("hy_after", "")
    after = st.session_state["hy_after"]
    check = llm.verify_fix(snapshot, after) if after.strip() else None
    with t_fix:
        dyn = _hybrid_dynamic(snapshot, after)
    after_findings = hybrid.after_findings_of(after) if check else None
    cards = hybrid.build_cards(findings, review["data"]["aciklamalar"] if review else None, after_findings, dyn,
                               llm_ran=review is not None)
    with t_findings:
        if review:
            _verdict_overview(cards, result)
        _hybrid_cards(cards, snapshot)
    with t_code:
        if review:
            _llm_code_view(snapshot, findings, cards, review)
        _ast_section(snapshot, result)
    with t_fix:
        _hybrid_compare(snapshot, after, check, review)
        _hybrid_measure(snapshot, after, review)
        _hybrid_verdict(snapshot, after, cards, check, dyn, review)
        _hybrid_refine(snapshot, after, hybrid.active_findings(cards), settings, ready, check)
        _hybrid_refine_history()


# --------------------------------------------------------------------------- Kalite geçmişi (Git zaman çizelgesi)

HIST_URL = "GitHub / https adresi"
HIST_LOCAL = "Bu bilgisayardaki klasör"
SEVERITY_COLORS = {"critical": "#C8102E", "high": "#E5484D", "medium": "#B7791F", "low": "#006BFF", "info": "#9AAABD"}


def _hist_run() -> None:
    source = st.session_state.get("hist_source", HIST_URL)
    commits = int(st.session_state.get("hist_commits", history.DEFAULT_COMMITS))
    exclude = history.parse_exclude(st.session_state.get("hist_exclude", ""))
    bar = st.progress(0.0, text="Commit'ler taranıyor...")

    def tick(done: int, total: int) -> None:
        bar.progress(done / total, text=f"Commit'ler taranıyor: {done}/{total}")

    try:
        if source == HIST_URL:
            result = history.timeline_from_url(st.session_state.get("hist_url", ""), commits, progress=tick,
                                               exclude=exclude)
        else:
            result = history.build_timeline(Path(st.session_state.get("hist_path", "")).expanduser(), commits,
                                            progress=tick, exclude=exclude)
    except history.HistoryError as exc:
        bar.empty()
        st.session_state.pop("hist_result", None)
        st.error(str(exc))
        return
    bar.empty()
    st.session_state["hist_result"] = result


def _hist_finding_cards(rows: list[dict], empty: str) -> None:
    if not rows:
        st.caption(empty)
        return
    for f in rows[:60]:
        sev = f["severity"]
        st.markdown(
            f'<div class="qs-card {sev}"><div class="qs-card-head">'
            f'<span class="qs-pill {sev}">{escape(_severity_tr(sev))}</span>'
            f'<span class="qs-pill">{escape(f["rule"])}</span>'
            f'<span>{escape(f["message"])}</span>'
            f'<span class="qs-loc">{escape(f["file"])}:{f["line"]}</span></div>'
            f'<p><b>Neden sorun?</b> {escape(f["why"])}</p><p><b>Nasıl düzeltilir?</b> {escape(f["fix"])}</p></div>',
            unsafe_allow_html=True)
    if len(rows) > 60:
        st.caption(f"İlk 60 bulgu gösteriliyor (toplam {len(rows)}). Tamamı JSON çıktısında.")


def _hist_line(points: list[dict], field: str, title: str, color: str, domain: tuple[int, int] | None = None):
    rows = [{"commit": p["short"], "sıra": i, "değer": p[field], "mesaj": p["subject"][:60], "tarih": p["date"][:10]}
            for i, p in enumerate(points) if p[field] is not None]
    scale = alt.Scale(domain=list(domain)) if domain else alt.Scale(zero=False, nice=True)
    base = alt.Chart(pd.DataFrame(rows)).encode(
        x=alt.X("commit:N", sort=None, title=None, axis=alt.Axis(labelAngle=-45)),
        y=alt.Y("değer:Q", title=title, scale=scale),
        tooltip=["commit", "tarih", "mesaj", alt.Tooltip("değer:Q", title=title)])
    line = base.mark_line(color=color, strokeWidth=2.5)
    return (line + base.mark_circle(color=color, size=55)).properties(height=260)


def _hist_charts(points: list[dict]) -> None:
    t1, t2, t3 = st.tabs(["Kalite skoru ve YZ indeksi", "Eklenen / düzelen bulgular", "Önem dağılımı"])
    with t1:
        left, right = st.columns(2, gap="large")
        with left:
            st.altair_chart(_hist_line(points, "score", "Kalite skoru", "#006BFF"), width="stretch")
        with right:
            st.altair_chart(_hist_line(points, "ai_score", "YZ benzerlik indeksi (%)", "#B7791F", (0, 100)),
                            width="stretch")
        st.caption("Kalite skoru 1-100 (yüksek iyi); ölçek, değişim görünsün diye veriye göre daraltılır. "
                   "YZ benzerlik indeksi stilometrik bir tahmindir, kesin yazar tespiti değildir.")
    with t2:
        rows = [{"commit": p["short"], "tür": kind, "adet": sign * len(p[key]), "mesaj": p["subject"][:60]}
                for p in points for kind, key, sign in (("Eklenen", "introduced", 1), ("Düzelen", "fixed", -1))]
        chart = alt.Chart(pd.DataFrame(rows)).mark_bar().encode(
            x=alt.X("commit:N", sort=None, title=None, axis=alt.Axis(labelAngle=-45)),
            y=alt.Y("adet:Q", title="Bulgu"),
            color=alt.Color("tür:N", scale=alt.Scale(domain=["Eklenen", "Düzelen"], range=["#E5484D", "#0F9D58"]),
                            legend=alt.Legend(orient="top", title=None)),
            tooltip=["commit", "mesaj", "tür", alt.Tooltip("adet:Q", title="adet")]).properties(height=300)
        st.altair_chart(chart, width="stretch")
        st.caption("Çubuk yukarıda: o commit'in getirdiği bulgu. Aşağıda: düzelttiği bulgu.")
    with t3:
        order = ["critical", "high", "medium", "low", "info"]
        rows = [{"commit": p["short"], "önem": _severity_tr(s), "sıra": i, "adet": p["severity"][s]}
                for p in points for i, s in enumerate(order)]
        chart = alt.Chart(pd.DataFrame(rows)).mark_bar().encode(
            x=alt.X("commit:N", sort=None, title=None, axis=alt.Axis(labelAngle=-45)),
            y=alt.Y("adet:Q", title="Bulgu"),
            color=alt.Color("önem:N", sort=[_severity_tr(s) for s in order],
                            scale=alt.Scale(domain=[_severity_tr(s) for s in order],
                                            range=[SEVERITY_COLORS[s] for s in order]),
                            legend=alt.Legend(orient="top", title=None)),
            order=alt.Order("sıra:Q"), tooltip=["commit", "önem", "adet"]).properties(height=300)
        st.altair_chart(chart, width="stretch")


def _hist_detail(points: list[dict]) -> None:
    st.markdown("##### Commit ayrıntısı")
    options = list(range(len(points)))[::-1]
    pick = st.selectbox("Commit seç", options, key="hist_pick",
                        format_func=lambda i: f"{points[i]['short']} · {points[i]['date'][:10]} · "
                                              f"{points[i]['author']} · {points[i]['subject'][:60]}")
    p = points[pick]
    if p["baseline"]:
        st.info("Bu, taranan ilk commit: önceki durum bilinmediği için bulguları 'eklendi' sayılmaz.")
    cols = st.columns(4)
    previous = points[pick - 1]["score"] if pick else None
    cols[0].metric("Kalite skoru", p["score"], None if previous is None else p["score"] - previous)
    cols[1].metric("Toplam bulgu", p["issues"])
    cols[2].metric("Eklenen", len(p["introduced"]))
    cols[3].metric("Düzelen", len(p["fixed"]))
    a, b = st.tabs([f"Eklenen bulgular ({len(p['introduced'])})", f"Düzelen bulgular ({len(p['fixed'])})"])
    with a:
        _hist_finding_cards(p["introduced"], "Bu commit yeni bir bulgu getirmedi.")
    with b:
        _hist_finding_cards(p["fixed"], "Bu commit bir bulguyu düzeltmedi.")


def _hist_form() -> None:
    with st.container(border=True):
        source = st.radio("Depo kaynağı", [HIST_URL, HIST_LOCAL], key="hist_source", horizontal=True)
        if source == HIST_URL:
            st.text_input("Depo adresi", key="hist_url",
                          placeholder="https://github.com/EmirZYNK/code_quality_review_tool")
        else:
            st.text_input("Klasör yolu", key="hist_path", placeholder="~/code_quality_review_tool",
                          help="Uygulamanın çalıştığı bilgisayardaki bir Git deposu.")
        c1, c2 = st.columns([1, 2])
        with c1:
            st.slider("Son kaç commit", 5, 100, history.DEFAULT_COMMITS, step=5, key="hist_commits")
        with c2:
            st.text_input("Hariç tutulacak klasörler (isteğe bağlı)", key="hist_exclude",
                          placeholder="examples, tests",
                          help="Bilerek hatalı yazılmış örnekler gibi klasörleri sayımdan çıkarır.")
        st.button("Geçmişi tara", type="primary", key="hist_go")


def _hist_summary(result: dict) -> None:
    points = result["commits"]
    t = history.trend(points)
    ai_last = "–" if t["ai_last"] is None else f"%{t['ai_last']}"
    tiles = [("score", "Son kalite skoru", f'{t["score_last"]}<small> / 100 ({t["score_change"]:+d})</small>'),
             ("", "Taranan commit", len(points)), ("high", "Eklenen bulgu", t["introduced_total"]),
             ("ok", "Düzelen bulgu", t["fixed_total"]), ("", "Son YZ indeksi", ai_last)]
    st.html('<div class="qs-stats">' + "".join(f'<div class="qs-stat {c}"><div class="k">{k}</div>'
                                               f'<div class="v">{v}</div></div>' for c, k, v in tiles) + '</div>')
    st.html(f'<div class="qs-note">En iyi skor <b>{t["best"]}</b>, en düşük skor <b>{t["worst"]}</b> commit\'inde. '
            f'Değişmeyen dosyalar tekrar analiz edilmedi; toplam {result["unique_files_analyzed"]} dosya sürümü '
            f'incelendi.</div>')


def _hist_tables(result: dict) -> None:
    left, right = st.columns([3, 2], gap="large")
    with left:
        st.markdown("##### En çok sorun getiren commit'ler")
        if result["hotspots"]:
            st.dataframe([{"Commit": h["short"], "Tarih": h["date"][:10], "Yazar": h["author"],
                           "Mesaj": h["subject"], "Eklenen": h["introduced"], "Düzelen": h["fixed"],
                           "Ağırlık": h["weight"]} for h in result["hotspots"]], hide_index=True, width="stretch")
        else:
            st.caption("Taranan aralıkta yeni bulgu getiren commit yok.")
    with right:
        st.markdown("##### Yazarlara göre")
        st.dataframe([{"Yazar": a["author"], "Commit": a["commits"], "Eklenen": a["introduced"],
                       "Düzelen": a["fixed"]} for a in result["authors"]], hide_index=True, width="stretch")
        st.caption("Bulgu sayısı değişen kod miktarıyla birlikte artar; bir kişinin performans ölçütü değildir.")


def _history_page() -> None:
    _page_header("Git zaman çizelgesi", "Kalite geçmişi",
                 "Bir deponun commit'lerini tarar: kalite skorunun ve YZ benzerlik indeksinin zaman içindeki "
                 "değişimini, her commit'in hangi sorunu getirdiğini ve hangisini düzelttiğini gösterir.")
    _hist_form()
    if st.session_state.get("hist_go"):
        _hist_run()
    result = st.session_state.get("hist_result")
    if not result:
        st.html('<div class="qs-empty"><h3>Henüz tarama yok</h3>'
                '<p>Bir depo adresi ya da klasör verip "Geçmişi tara"ya basın.</p></div>')
        return
    _hist_summary(result)
    _hist_charts(result["commits"])
    _hist_tables(result)
    _hist_detail(result["commits"])
    d1, d2 = st.columns(2)
    with d1:
        st.download_button("JSON olarak indir", json.dumps(result, ensure_ascii=False, indent=2),
                           file_name="kalite_gecmisi.json", mime="application/json", width="stretch")
    with d2:
        st.download_button("CSV olarak indir", pd.DataFrame(history.csv_rows(result["commits"])).to_csv(index=False),
                           file_name="kalite_gecmisi.csv", mime="text/csv", width="stretch")


# --------------------------------------------------------------------------- Ana sayfa (tanıtım)

@st.cache_data(show_spinner=False)
def _landing_numbers() -> list[tuple[str, str]]:
    return landing.metrics()


def _home_actions() -> None:
    with st.container(key="lp_actions", horizontal=True):
        with st.container(key="lp_go_review", width="content"):
            st.page_link(_review_page(), label="Kodunu incele")
        with st.container(key="lp_go_project", width="content"):
            st.page_link(_project_page(), label="Proje (ZIP) yükle")


def _home_page() -> None:
    code, finding = landing.hero_example()
    text_col, visual_col = st.columns([1, 1.05], gap="large", vertical_alignment="center")
    with visual_col:
        st.html(landing.hero_visual(code, finding))
    with text_col:
        st.html(landing.hero_text())
        _home_actions()
    st.html(landing.metric_strip(_landing_numbers()))
    st.html(landing.steps())
    st.html(landing.issue_classes())
    with st.container(key="lp_feature"):
        st.html(landing.history_teaser())
        with st.container(key="lp_feature_go", width="content"):
            st.page_link(_history_nav(), label="Geçmişi tara")
    with st.container(key="lp_cta"):
        st.html(landing.closing())
        with st.container(key="lp_cta_actions", horizontal=True, horizontal_alignment="center"):
            with st.container(key="lp_cta_go", width="content"):
                st.page_link(_review_page(), label="İncelemeyi başlat")


# --------------------------------------------------------------------------- Sunum Rehberi & Ana Yönlendirici

def _guide_page() -> None:
    _page_header("Nasıl çalışır", "Üç katmanlı inceleme",
                 "Statik analiz bulur, LLM doğrular ve açıklar, dinamik ölçüm düzeltmenin davranışı bozmadığını "
                 "ve hızını sınar.")
    st.table(pd.DataFrame([
        {"Katman": "Statik (AST)", "Rolü": "Bulur ve doğrular", "Kanıt gücü": "Kural tabanlı"},
        {"Katman": "LLM", "Rolü": "Doğrular/eler, açıklar, düzeltme önerir", "Kanıt gücü": "Doğrulanmaya tabi"},
        {"Katman": "Dinamik (çalıştırma)", "Rolü": "Davranışı ve hızı ölçer",
         "Kanıt gücü": "Denenen girdiler için ölçüm"},
    ]).set_index("Katman"))
    t_static, t_dynamic, t_llm = st.tabs(["Statik katman", "Dinamik katman", "LLM katmanı"])
    with t_static:
        _static_tab()
    with t_dynamic:
        _dynamic_tab()
    with t_llm:
        _llm_intro()


PAGES = [
    ("Ana sayfa", _home_page, "ana-sayfa"),
    ("İnceleme", _hybrid_tab, "inceleme"),
    ("Proje", _project_tab, "proje"),
    ("Kalite geçmişi", _history_page, "kalite-gecmisi"),
    ("İnsan vs YZ", _dataset_tab, "insan-vs-yz"),
    ("Kural değerlendirmesi", _evaluation_tab, "degerlendirme"),
    ("Nasıl çalışır", _guide_page, "nasil-calisir"),
]
_PAGE_OBJECTS: dict[str, object] = {}


def _review_page():
    return _PAGE_OBJECTS.get("inceleme", "app.py")


def _project_page():
    return _PAGE_OBJECTS.get("proje", "app.py")


def _history_nav():
    return _PAGE_OBJECTS.get("kalite-gecmisi", "app.py")


def _preserve_state() -> None:
    for key in KEPT_STATE:
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]


def _main() -> None:
    st.set_page_config(page_title=APP_NAME, page_icon="◈", layout="wide")
    st.logo(str(ASSETS / "logo.svg"), size="large")
    css = ASSETS / "style.css"
    if css.is_file():
        st.markdown(f"<style>{css.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)
    _preserve_state()
    pages = [st.Page(func, title=title, url_path=path, default=(i == 0))
             for i, (title, func, path) in enumerate(PAGES)]
    _PAGE_OBJECTS.update({path: page for (_, _, path), page in zip(PAGES, pages)})
    st.navigation(pages, position="top").run()


_main()
