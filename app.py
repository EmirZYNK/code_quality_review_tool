"""Code Quality Studio: tek Streamlit arayüzü (API anahtarı veya dış servis gerekmez).

Çalıştırma:  streamlit run app.py
Gönderilen kod ayrıştırılır, çalıştırılmaz (yalnızca isteğe bağlı Docker benchmark'ı hariç).
"""
from __future__ import annotations

import ast
import functools
import json
from html import escape
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

from quality_studio import hybrid, landing, llm, project_agent, project_index
from quality_studio.ai_detector import analyze_authorship, compare_codes, evaluate_authorship_dataset
from quality_studio.astview import category_breakdown, finding_nodes, rule_table, tree_text
from quality_studio.benchmark import BenchmarkOptions, benchmark, benchmark_project, docker_status, summarize
from quality_studio.codeview import render_code
from quality_studio.compare import evaluate_dataset, load_dataset, load_tasks, paired_comparison
from quality_studio.diffview import render_side_by_side
from quality_studio.engine import analyze
from quality_studio.evaluation import evaluate
from quality_studio.graphview import render_dependency_graph
from quality_studio.impact import impact, patch_effects
from quality_studio.models import CATEGORY_TR, CONFIDENCE_TR, SEVERITY_TR
from quality_studio.project_scan import _analyze_source, project_summary, scan_archive
from quality_studio.refactor import apply, suggest, unified_diff
from quality_studio.report import to_html

MAX_SOURCE_BYTES = 250_000
SEVERITIES = ["critical", "high", "medium", "low", "info"]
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

# All styling lives in assets/style.css (Calendly-inspired light theme); design changes go there.
_STYLE_PATH = Path(__file__).resolve().parent / "assets" / "style.css"
# Logo as inline SVG: the old '◈' character is missing from many system fonts (shown as a box on Ubuntu).
_LOGO_SVG = ('<svg width="26" height="26" viewBox="0 0 26 26" aria-hidden="true"><rect x="4" y="4" width="18" height="18" '
             'rx="4" transform="rotate(45 13 13)" fill="#006BFF"/><rect x="9" y="9" width="8" height="8" rx="2" '
             'transform="rotate(45 13 13)" fill="#fff"/></svg>')
_APP_CSS = f"<style>{_STYLE_PATH.read_text(encoding='utf-8')}</style>"

KEPT_STATE = (
    "hy_after", "hy_cases", "llm_key", "llm_provider", "llm_model_name", "llm_live", "llm_consent",
    "hy_show_elim", "hy_mode", "hy_consent", "hy_repeats", "hy_allow_change", "hy_rounds",
    "proj_cases", "proj_llm_key", "proj_llm_model", "proj_max_turns", "proj_llm_live",
    "proj_consent", "proj_allow_change", "proj_bench_mode", "proj_bench_consent",
    "right_api_key_in", "right_api_model_in",
    "cmp_left", "cmp_right", "cmp_preset", "dyn_before", "dyn_after",
    "bench_args", "bench_kwargs", "bench_repeats", "bench_mode", "bench_consent",
)

BADGE_COLOR = {"ok": "green", "warn": "orange", "fail": "red", "na": "gray"}
BADGE_MARK = {"ok": "✓", "warn": "!", "fail": "✗", "na": "–"}
DEFAULT_CASES = '[{"etiket": "tipik", "args": [10], "kwargs": {}}]'
SPINNER_TEXT = "Çalışıyor..."
VERDICT_TAG = {"onayla": "LLM onayladı", "yanlis_pozitif": "LLM eledi", "baglama_bagli": "bağlama bağlı"}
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


# Columns whose values are shown as coloured badges, and the badge colour of each value.
_TONE_COLUMNS = {"Önem", "Sonuç", "Durum"}
_CELL_TONES = {"Geçti": "ok", "Kaldı": "bad", "daha hızlı": "ok", "YAVAŞ": "bad", "benzer": "low",
               "kritik": "bad", "critical": "bad", "yüksek": "bad", "high": "bad", "orta": "warn", "medium": "warn",
               "düşük": "low", "low": "low", "bilgi": "low", "info": "low"}
_CELL_ICONS = {"Geçti": "✓ ", "Kaldı": "✕ "}


def _cell_text(value) -> str:
    if value is None:
        return "–"
    if isinstance(value, float):
        return f"{value:.4f}".rstrip("0").rstrip(".") or "0"
    if isinstance(value, (list, tuple, set)):
        return ", ".join(str(v) for v in value)
    return str(value)


def _cell_html(column: str, value) -> str:
    text = _cell_text(value)
    numeric = isinstance(value, (int, float)) and not isinstance(value, bool)
    tone = _CELL_TONES.get(text) if column in _TONE_COLUMNS else None
    if tone:
        return f'<td><span class="qs-pill {tone}">{_CELL_ICONS.get(text, "")}{escape(text)}</span></td>'
    return f'<td class="num">{escape(text)}</td>' if numeric else f"<td>{escape(text)}</td>"


def _render_glass_table(rows, max_height: int = 420, big: bool = False) -> None:
    """Every table of the app, drawn as HTML so it follows the page's theme.

    st.dataframe draws on a canvas, which stays white when the browser darkens the page;
    an HTML table is styled and darkened like the rest of the site. Accepts a list of dicts
    or a DataFrame (a named index becomes the first column).
    """
    if isinstance(rows, pd.DataFrame):
        rows = rows.reset_index().to_dict("records") if rows.index.name else rows.to_dict("records")
    if not rows:
        return
    cols = list(rows[0].keys())
    head = "".join(f"<th>{escape(str(c))}</th>" for c in cols)
    body = "".join("<tr>" + "".join(_cell_html(c, row.get(c, "")) for c in cols) + "</tr>" for row in rows)
    size = " big" if big else ""
    st.markdown(
        f'<div class="qs-table-wrap{size}" style="max-height:{max_height}px">'
        f'<table class="qs-glass-table{size}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'
        '</div>',
        unsafe_allow_html=True,
    )


def _centered_green_button(label: str, key: str) -> bool:
    _, mid, _ = st.columns([1.3, 1.8, 1.3])
    with mid:
        st.markdown('<div class="qs-green-hook"></div>', unsafe_allow_html=True)
        return st.button(label, key=key, use_container_width=True)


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


def _fmt(value: float) -> str:
    return f"{value:.1f}".rstrip("0").rstrip(".") if isinstance(value, float) else str(value)


def _diff_chip(a: float, b: float, labels: tuple[str, str], better: str | None) -> str:
    """'B daha yüksek (+62)' style chip; green or red when the metric has a better direction."""
    diff = b - a
    if not diff:
        return '<span class="qs-cmpbar-chip same">aynı</span>'
    word = "daha yüksek" if diff > 0 else "daha düşük"
    tone = "neutral" if better is None else ("good" if (diff < 0) == (better == "lower") else "bad")
    return f'<span class="qs-cmpbar-chip {tone}">{escape(labels[1])} {word} ({"+" if diff > 0 else "−"}{_fmt(abs(diff))})</span>'


def _compare_bars(title: str, lead: str, rows: list[dict], labels: tuple[str, str]) -> None:
    """Two values per metric as labelled HTML bars, each metric on its own scale, with what the metric means.

    rows: {"name", "note", "a", "b", "max" (optional scale), "unit" (optional), "better" ("lower"/"higher"/None)}.
    """
    body = []
    for row in rows:
        a, b = row["a"], row["b"]
        top = max(row.get("max") or 0, a, b) or 1
        unit = row.get("unit", "")
        bars = "".join(
            f'<div class="qs-cmpbar-line"><span>{escape(label)}</span>'
            f'<div class="qs-cmpbar-track"><i class="{cls}" style="width:{100 * value / top:.1f}%"></i></div>'
            f'<b>{_fmt(value)}{escape(unit)}</b></div>'
            for label, value, cls in ((labels[0], a, "a"), (labels[1], b, "b")))
        body.append(f'<div class="qs-cmpbar-row"><div class="qs-cmpbar-head"><strong>{escape(row["name"])}</strong>'
                    f'{_diff_chip(a, b, labels, row.get("better"))}</div>'
                    f'<div class="qs-cmpbar-note">{escape(row["note"])}</div>{bars}</div>')
    st.markdown(f"#### {escape(title)}")
    st.markdown(
        f'<div class="qs-cat qs-cmpbar"><p class="qs-cat-lead">{lead}</p>'
        '<p class="qs-cat-help">Her ölçüt kendi ölçeğinde çizilir: çubuk uzunlukları yalnızca aynı ölçütteki iki değeri '
        f'karşılaştırır. Ölçütün ne anlama geldiği başlığının altında yazar.</p>{"".join(body)}</div>',
        unsafe_allow_html=True)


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
    notes = {"nonblank_lines": "Kodun uzunluğu; tek başına iyi ya da kötü değildir.",
             "branches": "if/elif/else sayısı; azalırsa akışı izlemek kolaylaşır.",
             "loops": "for/while sayısı.",
             "functions": "Fonksiyon sayısı; düzeltme fonksiyon eklemiş ya da silmiş olabilir.",
             "complexity_total": "Bütün fonksiyonların döngüsel karmaşıklığı toplamı; düşükse kod daha basittir.",
             "ast_nodes": "Sözdizim ağacındaki düğüm sayısı; kodun ne kadar iş yaptığının kaba ölçüsü."}
    lower_better = {"branches", "complexity_total"}
    rows = [{"name": label, "note": notes[key], "a": effect["before"][key], "b": effect["after"][key],
             "better": "lower" if key in lower_better else None} for key, label in labels.items()]
    changed = [f"{r['name']} {_fmt(r['a'])} → {_fmt(r['b'])}" for r in rows if r["a"] != r["b"]]
    lead = ("Değişenler: " + escape(", ".join(changed)) + "." if changed
            else "Kodun yapısı değişmedi: düzeltme satır, dal ve döngü sayısına dokunmadan ifadeleri değiştirdi.")
    _compare_bars("Düzeltme kodun yapısını nasıl değiştirdi?", lead, rows, ("Önce", "Sonra"))
    for key, title in (("resolved_rules", "Çözülen bulgular"), ("introduced_rules", "Yeni bulgular")):
        if effect[key]:
            st.markdown(f"**{title}**")
            _render_glass_table(effect[key])


def _impact_downloads(before: str, after: str, effect: dict) -> None:
    with st.expander("Birleşik diff"):
        st.code(unified_diff(before, after) or "Değişiklik yok", language="diff")
    st.download_button("Düzeltilmiş kodu indir (.py)", after, file_name="improved.py", mime="text/x-python")
    st.download_button("Raporu indir (HTML)", to_html((before, analyze(before)), (after, analyze(after))),
                       file_name="quality_report.html", mime="text/html")
    st.download_button("Etki verisini indir (JSON)", json.dumps(effect, indent=2, ensure_ascii=False),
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
    if not st.button("Düzeltmeleri uygula", disabled=preview is None):
        return None
    return preview


def _load_editor() -> str:
    upload = st.file_uploader(".py dosyası yükle", type=["py"], key="source_upload")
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
    cols[2].metric("Karmaşıklık (maks.)", metrics["complexity_max_function"])
    cols[3].metric("YZ göstergesi / 100", metrics["ai_indicators_per_100_lines"])
    cols[4].metric("Bastırılan (noqa)", result.suppressed)


def _current_code() -> str:
    return st.session_state.get("snapshot") or st.session_state.get("editor", EXAMPLE)


def _static_tree(code: str, findings: list[dict]) -> None:
    st.markdown("#### 1) Kod → AST ağacı")
    only_flagged = st.checkbox("Yalnızca bulgu çıkan düğümler", value=True, key="ast_only")
    st.code(tree_text(code, findings, only_flagged=only_flagged), language=None)


# Severity groups of the category bars, from most to least severe: (css class, label, severities).
_SEVERITY_BANDS = [("bad", "yüksek", ("critical", "high")), ("warn", "orta", ("medium",)),
                   ("low", "düşük", ("low",)), ("info", "bilgi", ("info",))]


def _category_sentence(rows: list[dict]) -> str:
    top = max(rows, key=lambda r: r["count"])
    text = f"En çok bulgu <b>{escape(top['category'])}</b> sınıfında ({top['count']} bulgu, %{top['share']})."
    severe = [r for r in rows if r["severities"].get("high", 0) + r["severities"].get("critical", 0)]
    if severe:
        names = ", ".join(f"{escape(r['category'])} ({r['severities'].get('high', 0) + r['severities'].get('critical', 0)})"
                          for r in severe)
        text += f" Yüksek önemli bulgular: <b>{names}</b>; önce bunlara bakın."
    else:
        text += " Yüksek önemli bulgu yok."
    return text


def _category_row(row: dict, largest: int) -> str:
    segments = "".join(
        f'<i class="{cls}" style="width:{100 * n / largest:.1f}%" title="{n} {label}"></i>'
        for cls, label, keys in _SEVERITY_BANDS if (n := sum(row["severities"].get(k, 0) for k in keys)))
    rules = " · ".join(f"<code>{escape(rule)}</code> satır {', '.join(map(str, lines))}"
                       for rule, lines in row["rules"].items())
    return (f'<div class="qs-cat-row"><div class="qs-cat-name">{escape(row["category"])}</div>'
            f'<div class="qs-cat-bar">{segments}</div>'
            f'<div class="qs-cat-num"><b>{row["count"]}</b> bulgu <span>%{row["share"]}</span></div>'
            f'<div class="qs-cat-rules">{rules}</div></div>')


def _category_chart(findings: list[dict]) -> None:
    """Findings per category as labelled HTML bars, split by severity, with the rules behind each bar."""
    rows = category_breakdown(findings)
    largest = max(r["count"] for r in rows)
    legend = "".join(f'<span><i class="{cls}"></i>{label}</span>' for cls, label, _ in _SEVERITY_BANDS)
    st.markdown("#### 3) Kategori dağılımı: bulgular hangi tür sorunlarda toplanıyor?")
    st.markdown(
        f'<div class="qs-cat"><p class="qs-cat-lead">{_category_sentence(rows)}</p>'
        '<p class="qs-cat-help">Her satır bir sorun sınıfı. Çubuğun uzunluğu bulgu sayısını, renkleri önem '
        'derecesini gösterir; altında hangi kuralın hangi satırda tetiklendiği yazar. Sıralama en önemli '
        f'bulgudan başlar.</p>{"".join(_category_row(r, largest) for r in rows)}'
        f'<div class="qs-cat-legend">{legend}</div></div>',
        unsafe_allow_html=True)


def _static_findings(code: str, findings: list[dict]) -> None:
    st.markdown("#### 2) Düğüm eşleşmeleri")
    if findings:
        _render_glass_table(finding_nodes(code, findings))
        _category_chart(findings)
    else:
        st.success("Bu kodda bulgu çıkmadı.")


def _static_catalog(findings: list[dict]) -> None:
    st.markdown("#### 4) Kural kataloğu")
    rows = rule_table(findings)
    only_hits = st.checkbox("Yalnızca tetiklenen kurallar", value=False, key="catalog_hits")
    shown = [r for r in rows if r["Bu kodda"] > 0] if only_hits else rows
    _render_glass_table(shown)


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
    b1.button("Tek dosya sayfasındaki kodu al", on_click=_use_review_versions)
    b2.button("Örnek kodu yükle", on_click=_load_demo)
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
    _render_glass_table(rows)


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
    st.download_button("Ölçüm verisini indir (JSON)", json.dumps(result, indent=2, ensure_ascii=False),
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
    key = ss.get("llm_key") or ss.get("proj_llm_key", "")
    return llm.Settings(provider=ss.get("llm_provider", "Anthropic Claude"), model=ss.get("llm_model_name", ""),
                        api_key=key)


def _llm_intro() -> None:
    st.subheader("LLM Katmanı")
    st.markdown(
        "**Zincir:** `LLM önerir → AST doğrular → çalıştırma ölçer.`\n\n"
        "- Yalnızca motorun bulduğu `(kural, satır)` çiftleri için karar ve açıklama kabul edilir.\n"
        "- Düzeltmeler sözdizimi, imza korunumu ve yeni bulgu kontrolünden geçer.\n"
        "- Davranış eşitliği ve hız Docker/yerel çalıştırma ile ölçülür.")


def _llm_connection() -> tuple[llm.Settings, bool]:
    with st.expander("Bağlantı ayarları", expanded=not _llm_settings().resolved_key()):
        st.selectbox("Sağlayıcı", list(llm.PROVIDERS), key="llm_provider")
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
    st.session_state["active_page"] = "proj_zip"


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
    is_active = (st.session_state.get("active_page") == "proj_zip"
                 and st.session_state.get("active_center_tab") == full_path)
    box = _tree_container(depth)
    if box.button(f"🐍 {name}{badge}", key=f"tree_f_{full_path}",
                  type="primary" if is_active else "secondary", use_container_width=True):
        _open_code_tab(full_path)
        st.rerun()


def _render_tree_dir(folder: str, sub: dict, index: dict, depth: int, prefix: str) -> None:
    key = f"{prefix}{folder}"
    collapsed = set(st.session_state.get("proj_collapsed_dirs", set()))
    expanded = key not in collapsed
    box = _tree_container(depth)
    if box.button(f"{'▾' if expanded else '▸'} 📁 {folder}", key=f"tree_d_{key}", use_container_width=True):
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


def _left_project_sidebar() -> None:
    st.markdown('<div class="qs-left-rail qs-rail-title">Proje dosyası (.zip)</div>', unsafe_allow_html=True)
    archive = st.file_uploader("Proje ZIP dosyası", type=["zip"], key="project_zip", label_visibility="collapsed")
    if archive is not None:
        sig = (archive.name, archive.size)
        if st.session_state.get("proj_zip_sig") != sig:
            try:
                _set_project_files(scan_archive(archive.getvalue()))
                st.session_state["proj_zip_sig"] = sig
            except ValueError as exc:
                st.error(str(exc))
    if st.button("Projeyi tara", icon=":material/search:", disabled=archive is None, key="proj_scan_btn", use_container_width=True) and archive:
        try:
            _set_project_files(scan_archive(archive.getvalue()))
        except ValueError as exc:
            st.error(str(exc))
    if st.button("Örnek projeyi aç", icon=":material/folder_open:", key="proj_demo_btn", use_container_width=True,
                 help="Üç dosyalı hazır bir örnek projeyi yükler."):
        _set_project_files(_demo_project_entries())
        st.rerun()
    index = st.session_state.get("proj_index")
    if not index:
        return
    st.markdown('<div class="qs-divider"></div><div class="qs-rail-title">Dosya Yapısı</div>', unsafe_allow_html=True)
    _render_tree_node(_build_file_tree(list(index["files"])), index)


# --------------------------------------------------------------------------- Üst menü, LLM anahtarı ve alt bilgi

def _sync_api_inputs() -> None:
    key = st.session_state.get("right_api_key_in", "")
    model = st.session_state.get("right_api_model_in", "claude-haiku-5-5")
    st.session_state["proj_llm_key"] = key
    st.session_state["llm_key"] = key
    st.session_state["proj_llm_model"] = model
    st.session_state["llm_model_name"] = model


def _on_api_key_change() -> None:
    _sync_api_inputs()


def _llm_key_form() -> None:
    """Key and model inputs of the "LLM anahtarı" menu. The key stays in this session's memory only."""
    ss = st.session_state
    ss.setdefault("proj_llm_model", "claude-haiku-5-5")
    ss.setdefault("right_api_key_in", ss.get("proj_llm_key") or ss.get("llm_key", ""))
    ss.setdefault("right_api_model_in", ss.get("proj_llm_model", "claude-haiku-5-5"))
    st.markdown('<div class="qs-pop-title">LLM anahtarı</div>'
                '<div class="qs-pop-text">Anahtar yalnızca bu oturumda tutulur, dosyaya yazılmaz.</div>',
                unsafe_allow_html=True)
    st.text_input("Anthropic API anahtarı", type="password", key="right_api_key_in",
                  on_change=_on_api_key_change, placeholder="sk-ant-...")
    st.text_input("Model", key="right_api_model_in", on_change=_sync_api_inputs)
    st.button("Kaydet", key="right_api_save", type="primary", on_click=_sync_api_inputs, use_container_width=True)


# Top menu, as on the reference site: the four working pages are one click away and the
# explanation pages sit in a drop-down. NAV_PAGES: (label, page id).
# GUIDE_PAGES: (label, page id, icon, one-line description).
NAV_PAGES = [("Tek dosya", "hybrid"), ("Proje (ZIP)", "proj_zip"), ("İnsan vs YZ", "proj_ai_cmp"),
             ("Kural doğruluğu", "proj_eval")]
GUIDE_PAGES = [
    ("Statik katman", "guide_static", ":material/account_tree:", "Kod çalıştırılmadan AST ile taranır"),
    ("LLM katmanı", "guide_llm", ":material/smart_toy:", "Bulgular doğrulanır ve açıklanır"),
    ("Dinamik katman", "guide_dynamic", ":material/speed:", "Düzeltme çalıştırılarak ölçülür"),
    ("Sunum rehberi", "guide_info", ":material/co_present:", "Katmanlar ve kanıt güçleri"),
]


def _top_nav() -> None:
    ss = st.session_state
    ss.setdefault("active_page", DEFAULT_PAGE)
    active = ss["active_page"]
    with st.container(key="qs_topnav"):
        cols = st.columns([1.3, 1.0, 1.1, 1.1, 1.3, 1.4, 0.4, 1.55, 1.6], gap="small", vertical_alignment="center")
        cols[0].button("Aatron", key="nav_logo", on_click=functools.partial(_go, "ana_sayfa"))
        for col, (label, page_id) in zip(cols[1:5], NAV_PAGES):
            col.button(label, key=f"nav_{page_id}", type="primary" if active == page_id else "secondary",
                       on_click=functools.partial(_go, page_id), use_container_width=True)
        with cols[5].popover("Nasıl çalışır", use_container_width=True):
            for label, page_id, icon, text in GUIDE_PAGES:
                st.button(label, key=f"nav_{page_id}", icon=icon, use_container_width=True,
                          type="primary" if active == page_id else "secondary",
                          on_click=functools.partial(_go, page_id))
                st.markdown(f'<div class="qs-pop-text">{escape(text)}</div>', unsafe_allow_html=True)
        with cols[7].popover("LLM anahtarı", icon=":material/key:", use_container_width=True):
            _llm_key_form()
        cols[8].button("İncelemeye başla", key="nav_cta", type="primary", on_click=functools.partial(_go, "hybrid"),
                       use_container_width=True)


def _status_chips() -> str:
    status = docker_status()
    dyn_cls = "ok" if status["daemon"] else "warn"
    dyn_txt = "Dinamik: Docker hazır" if status["daemon"] else ("Dinamik: Docker kapalı" if status["cli"] else "Dinamik: Yerel yedek")
    ss = st.session_state
    key = ss.get("proj_llm_key") or ss.get("llm_key", "") or llm.Settings(provider="Anthropic Claude").resolved_key()
    llm_cls = "ok" if key else "info"
    llm_txt = "LLM: Anthropic Claude" if key else "LLM: Anahtar yok"
    return ('<div class="qs-status-stack"><span class="qs-chip ok">Statik: AST hazır</span>'
            f'<span class="qs-chip {dyn_cls}">{escape(dyn_txt)}</span>'
            f'<span class="qs-chip {llm_cls}">{escape(llm_txt)}</span></div>')


def _footer() -> None:
    groups = [("İncele", NAV_PAGES[:2]), ("Ölç ve karşılaştır", NAV_PAGES[2:]),
              ("Nasıl çalışır", [(label, page_id) for label, page_id, _, _ in GUIDE_PAGES])]
    with st.container(key="qs_footer"):
        cols = st.columns([1.7, 1, 1, 1], gap="large")
        cols[0].markdown(f'<div class="qs-foot-brand">{_LOGO_SVG}Aatron</div>'
                         '<div class="qs-foot-text">YZ destekli kod kalite incelemesi: statik analiz, LLM doğrulaması '
                         've çalıştırarak ölçüm.</div>' + _status_chips(), unsafe_allow_html=True)
        for col, (title, items) in zip(cols[1:], groups):
            col.markdown(f'<div class="qs-foot-title">{escape(title)}</div>', unsafe_allow_html=True)
            for label, page_id in items:
                col.button(label, key=f"ft_{page_id}", on_click=functools.partial(_go, page_id))
        st.markdown('<div class="qs-foot-bottom">Engineering Design II · Proje 06 · AI-Assisted Code Quality Review</div>',
                    unsafe_allow_html=True)


def _scroll_to_top() -> None:
    """Streamlit keeps the scroll position between pages; a newly opened page should start at its top."""
    page = st.session_state.get("active_page", DEFAULT_PAGE)
    if st.session_state.get("_shown_page") == page:
        return
    st.session_state["_shown_page"] = page
    # The page id makes the snippet differ per page, so Streamlit reloads the frame and the script runs again.
    components.html(f"<script>/* {escape(page)} */ const m = window.parent.document.querySelector('[data-testid=\"stMain\"]');"
                    "if (m) { m.scrollTo({top: 0}); }</script>", height=0)


# --------------------------------------------------------------------------- Proje Hibrit İnceleme (Çok Dosyalı)

def _project_map_section(files: list[dict], index: dict) -> None:
    st.markdown("#### 1) Statik Analiz")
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
                _render_glass_table([{"Kaynak": e["from"], "Hedef": e["to"], "Semboller": ", ".join(e["symbols"])}
                                     for e in index["edges"]])
    with t2:
        rows = [{"Dosya": m["path"], "Satır": m["lines"], "Skor": m["score"] or "–",
                 "Bulgu": len([f for f in m["findings"] if f["category"] != "AI Pattern"]),
                 "Fonksiyon": len(m["functions"]), "Sınıf": len(m["classes"])}
                for m in index["files"].values()]
        _render_glass_table(rows)
    with t3:
        _render_glass_table([{"Dosya": f["file"], "Satır": f["line"], "Kural": f["rule"],
                              "Kategori": _category_tr(f["category"]), "Önem": _severity_tr(f["severity"]),
                              "Bulgu": f["message"]} for f in summary["findings"]])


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
    data = review["data"]
    cross = data.get("capraz_bulgular") or []
    verdicts = data.get("dogrulama_kararlari") or []
    if cross:
        st.markdown("##### Çapraz Dosya Bulguları")
        st.markdown("".join(_cross_finding_card(item) for item in cross), unsafe_allow_html=True)
    if verdicts:
        st.markdown("##### AST Kararları")
        st.markdown("".join(_verdict_card_html(item) for item in verdicts), unsafe_allow_html=True)


def _project_agent_section(files: list[dict]) -> dict | None:
    st.markdown("#### 2) Çapraz Sorgulama")
    ss = st.session_state
    key = ss.get("proj_llm_key") or ss.get("llm_key", "")
    model = ss.get("proj_llm_model", "claude-haiku-5-5")
    settings = llm.Settings(provider="Anthropic Claude", model=model, api_key=key)
    if _centered_green_button("Çapraz Sorgulama", key="proj_agent_run"):
        if not settings.resolved_key():
            st.warning("Üst menüdeki LLM anahtarı düğmesinden API anahtarınızı girin.")
        else:
            try:
                with st.spinner("Çapraz sorgulama çalışıyor..."):
                    outcome = project_agent.review_project(files, settings, live=True, max_turns=6)
            except llm.LLMError as exc:
                st.error(str(exc))
            else:
                ss["proj_review"] = outcome
                st.rerun()
    review = ss.get("proj_review")
    if review:
        _project_agent_results(review)
    return review


def _project_patches_section(index: dict, review: dict | None) -> list[dict]:
    patches = (review or {}).get("data", {}).get("yamalar") or []
    if not patches:
        return []
    st.markdown("#### 3) Düzeltilecek Dosyaları Seç")
    selected = []
    for i, patch in enumerate(patches):
        if st.checkbox(patch["path"], value=True, key=f"proj_patch_{i}"):
            selected.append(patch)
    if selected:
        chosen_file = st.selectbox("Önce → Sonra Kod Karşılaştırması", [p["path"] for p in selected],
                                   key="proj_diff_file")
        patch_obj = next(p for p in selected if p["path"] == chosen_file)
        before_src = index["sources"][chosen_file]
        lines = max(len(before_src.splitlines()), len(patch_obj["kod"].splitlines()))
        components.html(render_side_by_side(before_src, patch_obj["kod"], analyze(before_src).issues,
                                            analyze(patch_obj["kod"]).issues),
                        height=min(620, max(240, 100 + lines * 23)), scrolling=True)
    return selected


def _collect_project_static(sources: dict[str, str]) -> dict:
    scores, sec, perf, other = [], 0, 0, 0
    per_file: dict[str, dict] = {}
    for path, src in sorted(sources.items()):
        res = analyze(src)
        if not res.valid:
            per_file[path] = {"score": 0, "sec": 0, "total": 0}
            continue
        non_ai = [f for f in res.findings if f.category != "AI Pattern"]
        f_sec = sum(f.category == "Security" for f in non_ai)
        f_perf = sum(f.category == "Performance" for f in non_ai)
        sec += f_sec
        perf += f_perf
        other += len(non_ai) - f_sec - f_perf
        scores.append(res.metrics["score"])
        per_file[path] = {"score": res.metrics["score"], "sec": f_sec, "total": len(non_ai)}
    return {
        "files": len(sources),
        "avg_score": round(sum(scores) / len(scores)) if scores else 0,
        "security": sec,
        "performance": perf,
        "other": other,
        "total": sec + perf + other,
        "per_file": per_file,
    }


def _extract_dyn_summary(dyn: dict, side: str) -> dict:
    t_info = dyn.get(f"tests_{side}")
    ms = t_info["ms"] if t_info else None
    if ms is None and dyn.get(side):
        ms = round(dyn[side]["median_ms"], 2)
    mem_bytes = (dyn.get(side) or {}).get("median_peak_bytes")
    tests_str = f"{t_info['passed']}/{t_info['run']}" if t_info else "–"
    if not t_info and dyn.get("cases"):
        total = len(dyn["cases"])
        same = sum(1 for c in dyn["cases"] if c.get("same"))
        tests_str = f"{same}/{total}"
    return {"ms": ms, "tests": tests_str, "mem_kib": round(mem_bytes / 1024, 1) if mem_bytes else None}


def _metric_cell_html(label: str, value: str, tone: str = "") -> str:
    cls = f" {tone}" if tone else ""
    return f'<div class="qs-mcell"><div class="lbl">{escape(label)}</div><div class="val{cls}">{escape(value)}</div></div>'


def _file_pills_html(paths: list[str], b_st: dict, a_st: dict, coverage: dict, is_after: bool) -> str:
    pills = []
    for path in paths:
        bf, af = b_st["per_file"].get(path, {}), a_st["per_file"].get(path, {})
        if is_after:
            cov = f" · {coverage[path]} satır" if path in coverage else ""
            text = f"{path} · Skor {bf.get('score', 0)}→{af.get('score', 0)} · Güv {bf.get('sec', 0)}→{af.get('sec', 0)} · Bulgu {bf.get('total', 0)}→{af.get('total', 0)}{cov}"
        else:
            text = f"{path} · Skor {bf.get('score', 0)} · Güv {bf.get('sec', 0)} · Bulgu {bf.get('total', 0)}"
        pills.append(f'<span class="qs-fpill">{escape(text)}</span>')
    return "".join(pills)


def _arrow_deltas_html(b_st: dict, a_st: dict, b_dyn: dict, a_dyn: dict) -> str:
    pills = []
    if b_dyn["ms"] and a_dyn["ms"]:
        ratio = b_dyn["ms"] / a_dyn["ms"]
        pct = (b_dyn["ms"] - a_dyn["ms"]) * 100 / b_dyn["ms"]
        cls = "good" if pct > 5 else ("warn" if pct < -5 else "")
        txt = f"{ratio:.2f}× Hız ({pct:+.1f}%)" if abs(pct) >= 1 else "Süre Benzer"
        pills.append(f'<span class="qs-delta-pill {cls}">{escape(txt)}</span>')
    sec_diff = a_st["security"] - b_st["security"]
    pills.append(f'<span class="qs-delta-pill {"good" if sec_diff < 0 else ("warn" if sec_diff > 0 else "")}">Güvenlik: {sec_diff:+d}</span>')
    score_diff = a_st["avg_score"] - b_st["avg_score"]
    pills.append(f'<span class="qs-delta-pill {"good" if score_diff > 0 else ("warn" if score_diff < 0 else "")}">Skor: {score_diff:+d}</span>')
    tot_diff = a_st["total"] - b_st["total"]
    pills.append(f'<span class="qs-delta-pill {"good" if tot_diff < 0 else ("warn" if tot_diff > 0 else "")}">Bulgu: {tot_diff:+d}</span>')
    return "".join(pills)


def _build_cmp_grids(b_st: dict, a_st: dict, b_dyn: dict, a_dyn: dict, dyn: dict) -> tuple[str, str]:
    cov_total = sum((dyn.get("coverage") or {}).values())
    b_ms = f"{b_dyn['ms']:.2f} ms" if b_dyn["ms"] is not None else "–"
    a_ms = f"{a_dyn['ms']:.2f} ms" if a_dyn["ms"] is not None else "–"
    b_mem = f"{b_dyn['mem_kib']} KiB" if b_dyn["mem_kib"] else f"{b_st['files']} dosya"
    a_mem = f"{a_dyn['mem_kib']} KiB" if a_dyn["mem_kib"] else (f"{cov_total} satır" if cov_total else f"{a_st['files']} dosya")
    ok_flag = bool(dyn.get("ok"))
    before_grid = "".join([
        _metric_cell_html("Test / Çalışma Süresi", b_ms),
        _metric_cell_html("Güvenlik Açığı", str(b_st["security"]), "bad" if b_st["security"] else ""),
        _metric_cell_html("Kalite Skoru", f"{b_st['avg_score']} / 100"),
        _metric_cell_html("Toplam AST Bulgusu", str(b_st["total"]), "bad" if b_st["total"] else ""),
        _metric_cell_html("Performans Sorunu", f"PERF: {b_st['performance']} · Diğer: {b_st['other']}"),
        _metric_cell_html("Test & Bellek", f"{b_dyn['tests']} · {b_mem}"),
    ])
    after_grid = "".join([
        _metric_cell_html("Test / Çalışma Süresi", a_ms, "good" if ok_flag else ""),
        _metric_cell_html("Güvenlik Açığı", str(a_st["security"]), "good" if a_st["security"] <= b_st["security"] else "bad"),
        _metric_cell_html("Kalite Skoru", f"{a_st['avg_score']} / 100", "good" if a_st["avg_score"] >= b_st["avg_score"] else ""),
        _metric_cell_html("Toplam AST Bulgusu", str(a_st["total"]), "good" if a_st["total"] <= b_st["total"] else "bad"),
        _metric_cell_html("Performans Sorunu", f"PERF: {a_st['performance']} · Diğer: {a_st['other']}",
                          "good" if a_st["performance"] <= b_st["performance"] else "bad"),
        _metric_cell_html("Test & Kapsama", f"{a_dyn['tests']} · {a_mem}", "good" if ok_flag else "bad"),
    ])
    return before_grid, after_grid


def _render_before_after_cards(index: dict, after_sources: dict[str, str], dyn: dict, selected_paths: list[str]) -> None:
    b_st = _collect_project_static(index["sources"])
    a_st = _collect_project_static(after_sources)
    b_dyn, a_dyn = _extract_dyn_summary(dyn, "before"), _extract_dyn_summary(dyn, "after")
    coverage = dyn.get("coverage") or {}
    before_grid, after_grid = _build_cmp_grids(b_st, a_st, b_dyn, a_dyn, dyn)
    ok_flag = bool(dyn.get("ok"))
    status_cls = "" if ok_flag else " err"
    status_txt = "Doğrulandı" if ok_flag else (dyn.get("error") or "Hata")
    before_files = _file_pills_html(selected_paths, b_st, a_st, coverage, False)
    after_files = _file_pills_html(selected_paths, b_st, a_st, coverage, True)
    deltas = _arrow_deltas_html(b_st, a_st, b_dyn, a_dyn)
    html = (
        '<div class="qs-cmp-wrap">'
        '<div class="qs-cmp-card before">'
        f'<div class="qs-cmp-head"><span class="qs-cmp-badge before">ÖNCE</span><span class="qs-cmp-sub">{b_st["files"]} dosya</span></div>'
        f'<div class="qs-cmp-grid">{before_grid}</div>'
        f'<div class="qs-cmp-files">{before_files}</div></div>'
        f'<div class="qs-cmp-arrow"><div class="qs-arrow-circle">↓</div>{deltas}</div>'
        '<div class="qs-cmp-card after">'
        f'<div class="qs-cmp-head"><span class="qs-cmp-badge after">SONRA</span><span class="qs-cmp-sub{status_cls}">{escape(status_txt)}</span></div>'
        f'<div class="qs-cmp-grid">{after_grid}</div>'
        f'<div class="qs-cmp-files">{after_files}</div></div>'
        '</div>'
    )
    st.markdown(html, unsafe_allow_html=True)


def _project_dynamic_section(index: dict, selected: list[dict], review: dict | None) -> None:
    if not selected:
        return
    st.markdown("#### 4) Projeyi Çalıştırarak Doğrula")
    if _centered_green_button("Projeyi Çalıştırarak Doğrula", key="proj_bench_run"):
        after_sources = project_agent.apply_project_patches(index["sources"], selected)
        cases = (review or {}).get("data", {}).get("test_girdileri") or None
        mode = "docker" if docker_status()["daemon"] else "yerel"
        with st.spinner(SPINNER_TEXT):
            res = benchmark_project(index["sources"], after_sources, cases=cases,
                                    run_tests=bool(index["test_files"]),
                                    options=BenchmarkOptions(mode=mode, timeout=60))
        st.session_state["proj_bench"] = {
            "dyn": res,
            "after_sources": after_sources,
            "paths": [p["path"] for p in selected],
        }
    stored = st.session_state.get("proj_bench")
    if isinstance(stored, dict) and "dyn" in stored:
        _render_before_after_cards(index, stored["after_sources"], stored["dyn"], stored["paths"])


def _render_tab_row(chunk: list[str], active_tab: str, include_home: bool) -> None:
    widths = ([1.9] if include_home else []) + [w for _ in chunk for w in (1.9, 0.45)]
    used = sum(widths)
    if used < 12.0:
        widths.append(12.0 - used)
    cols = st.columns(widths, gap="small")
    idx = 0
    if include_home:
        cols[0].markdown('<div class="qs-tabbar"></div>', unsafe_allow_html=True)
        if cols[0].button("Proje Özeti", key="vstab_home",
                          type="primary" if active_tab == "__home__" else "secondary", use_container_width=True):
            st.session_state["active_center_tab"] = "__home__"
            st.rerun()
        idx = 1
    for path in chunk:
        name = path.rsplit("/", 1)[-1]
        is_active = active_tab == path
        if cols[idx].button(f"🐍 {name}", key=f"vstab_open_{path}",
                            type="primary" if is_active else "secondary", use_container_width=True):
            st.session_state["active_center_tab"] = path
            st.rerun()
        if cols[idx + 1].button("✕", key=f"vstab_close_{path}", use_container_width=True):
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
            _render_glass_table([{"Satır": f["line"], "Kural": f["rule"], "Kategori": _category_tr(f["category"]),
                                  "Önem": _severity_tr(f["severity"]), "Bulgu": f["message"]} for f in findings])


def _project_tab() -> None:
    side, main = st.columns([1.25, 3.6], gap="large")
    with side:
        _left_project_sidebar()
    with main:
        _project_body()


def _project_body() -> None:
    files = st.session_state.get("proj_files")
    index = st.session_state.get("proj_index")
    if not files or not index:
        st.markdown(
            '<div class="qs-empty-box">'
            '<h3>Proje İnceleme</h3>'
            '<p>Soldaki panelden projenizin .zip dosyasını seçin ya da <b>Örnek projeyi aç</b> düğmesine basın.</p>'
            '</div>',
            unsafe_allow_html=True,
        )
        return
    active = _render_vscode_tabs(index)
    if active != "__home__":
        _render_open_file_view(active, index)
        return
    _project_map_section(files, index)
    review = _project_agent_section(files)
    selected = _project_patches_section(index, review)
    _project_dynamic_section(index, selected, review)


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
    _render_glass_table([{"Etiket": k, **{names.get(n, n): v for n, v in s.items() if n != "category_counts"}}
                         for k, s in result["labels"].items()])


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
            _render_glass_table([{"Satır": f["line"], "Kural": f["rule"], "Açıklama": f["message"]}
                                 for f in info["aip_findings"]])


def _pair_compare_result(cmp: dict) -> None:
    m1, m2, m3 = st.columns(3)
    m1.metric("Kod A · YZ Olasılığı", f"%{cmp['first']['ai_score']}", delta=cmp["first"]["verdict_tr"])
    m2.metric("Kod B · YZ Olasılığı", f"%{cmp['second']['ai_score']}", delta=cmp["second"]["verdict_tr"])
    m3.metric("Fark (Kod B - Kod A)", f"{cmp['score_diff']:+d} puan")
    st.info(cmp["summary"])
    first, second = cmp["first"], cmp["second"]
    rows = [
        {"name": "YZ olasılığı", "unit": "%", "max": 100, "a": first["ai_score"], "b": second["ai_score"],
         "note": "Dedektörün tahmini: %60 ve üstü YZ üretimi, %40–59 belirsiz, %40 altı insan yazımı sayılır."},
        {"name": "100 satırda YZ kalıbı (AIP)", "max": 15, "a": first["features"]["aip_density"],
         "b": second["features"]["aip_density"],
         "note": "YZ kalıbı kurallarının 100 satırda kaç kez tetiklendiği: 6 ve üstü YZ sinyali, 15 ve üstü güçlü sinyal."},
        {"name": "Ortalama ad uzunluğu", "unit": " kr.", "max": 20, "a": first["features"]["avg_identifier_length"],
         "b": second["features"]["avg_identifier_length"],
         "note": "Değişken ve fonksiyon adlarının ortalama karakter sayısı: 13 ve üstü YZ, 7 ve altı insan eğilimi."},
        {"name": "Yorum satırı oranı", "unit": "%", "max": 30,
         "a": round(first["features"]["comment_ratio"] * 100), "b": round(second["features"]["comment_ratio"] * 100),
         "note": "Yorum satırlarının koda oranı: %15 ve üstü YZ eğilimi."},
    ]
    higher = sum(r["b"] > r["a"] for r in rows)
    lead = (f"Kod B, {len(rows)} ölçütün <b>{higher}</b> tanesinde Kod A'dan yüksek. Dedektör YZ olasılığını "
            "aşağıdaki diğer üç ölçütten, docstring/tip belirteci kapsamından ve comprehension kullanımından "
            "topladığı puanlarla hesaplar.")
    _compare_bars("Hangi kod YZ'ye daha çok benziyor?", lead, rows, ("Kod A", "Kod B"))
    _render_glass_table(cmp["feature_rows"])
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
    c2.button("Örneği yükle", on_click=_load_pair_example, key="cmp_load_btn")
    left_col, right_col = st.columns(2)
    code_a = left_col.text_area("Kod A", key="cmp_left", height=270)
    code_b = right_col.text_area("Kod B", key="cmp_right", height=270)
    cmp = compare_codes(code_a, code_b, "Kod A", "Kod B")
    if not cmp["valid"]:
        st.error(cmp["error"])
        return
    _pair_compare_result(cmp)


def _paired_panel(raw: bytes, labels: list[str]) -> None:
    """Paired (same task) comparison, shown only when the CSV has a 'task' column."""
    rows = load_tasks(raw)
    if not rows or len(labels) < 2:
        return
    st.markdown("**Paired comparison (same task under every label)**")
    st.caption("Wilcoxon signed-rank on per-task mean densities; rank-biserial is the paired effect size "
               "(+1: first label always higher). Needs at least 6 tasks present under both labels.")
    for index, first in enumerate(labels):
        for second in labels[index + 1:]:
            paired = paired_comparison(rows, first, second)
            st.write(f"{first} vs {second}: {paired['paired_tasks']} paired tasks")
            table = []
            for key, name in (("defect_density", "Defect density"), ("ai_indicator_density", "AI-indicator density")):
                stat = paired[key]
                table.append({"metric": name, **({k: v for k, v in stat.items() if k != "computable"}
                                                 if stat["computable"] else {"note": stat["reason"]})})
            st.dataframe(table, hide_index=True)


def _show_csv_results(samples, raw: bytes | None = None) -> None:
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
        _render_glass_table(_comparison_rows(pair))
        st.caption(f"Fisher exact p: {pair['syntax_error_fisher_p']}")
    if raw is not None:
        _paired_panel(raw, sorted(result["labels"]))
    det_eval = evaluate_authorship_dataset(samples)
    bm = det_eval["binary_metrics"]
    if bm["total"]:
        d1, d2, d3, d4 = st.columns(4)
        d1.metric("Accuracy", bm["accuracy"] or 0)
        d2.metric("Precision", bm["precision"] or 0)
        d3.metric("Recall", bm["recall"] or 0)
        d4.metric("F1", bm["f1"] or 0)
    st.download_button("Sonuçları indir (JSON)", json.dumps(result, indent=2, ensure_ascii=False),
                       file_name="evaluation.json")


def _dataset_tab() -> None:
    t1, t2 = st.tabs(["İki Kodu Karşılaştır (İnsan vs YZ)", "Toplu Veri Seti (CSV)"])
    with t1:
        _pair_compare_tab()
    with t2:
        upload = st.file_uploader("Veri seti CSV", type=["csv"], key="dataset")
        c1, c2 = st.columns(2)
        run_uploaded = c1.button("Veri setini analiz et", disabled=upload is None)
        run_demo = c2.button("Örnek veriyle dene")
        if run_uploaded and upload is not None:
            if upload.size > 5_000_000:
                st.error("CSV en fazla 5 MB olabilir")
                return
            try:
                raw = upload.getvalue()
                _show_csv_results(load_dataset(raw), raw)
            except ValueError as exc:
                st.error(str(exc))
        elif run_demo:
            demo_path = Path(__file__).resolve().parent / "data" / "example_dataset.csv"
            if not demo_path.is_file():
                st.error("data/example_dataset.csv bulunamadı.")
                return
            raw = demo_path.read_bytes()
            _show_csv_results(load_dataset(raw), raw)


def _evaluation_tab() -> None:
    st.subheader("Kural Değerlendirmesi")
    if not st.button("Değerlendirmeyi başlat"):
        return
    report = evaluate()
    micro = report["micro"]
    cols = st.columns(4)
    cols[0].metric("Vaka", report["cases"])
    cols[1].metric("Precision", micro["precision"])
    cols[2].metric("Recall", micro["recall"])
    cols[3].metric("F1", micro["f1"])
    _render_glass_table([{"kural": rule, **row} for rule, row in report["rules"].items()])
    if report["mismatches"]:
        _render_glass_table(report["mismatches"])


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


def _hybrid_card(card: dict) -> None:
    f = card["finding"]
    tag = f" · {VERDICT_TAG[card['verdict']]}" if card["verdict"] else ""
    title = (f"{hybrid.card_marker(card)} {_severity_tr(f['severity']).upper()} · {f['rule']} · S{f['line']} · "
             f"{f['message']}{tag}")
    with st.expander(title):
        cwe = f" · {f['cwe']}" if f.get("cwe") else ""
        st.write(f"**{_category_tr(f['category'])}** · güven: {CONFIDENCE_TR.get(f['confidence'], f['confidence'])}{cwe}")
        st.write("**Neden:**", f["why"])
        st.write("**Düzeltme:**", f["fix"])
        _llm_note_block(card)
        _badge_lines(card["badges"])


def _llm_code_view(code: str, findings: list[dict], cards: list[dict], review: dict) -> None:
    notes = hybrid.code_annotations(cards, review["data"].get("ek_sorunlar"))
    if not notes:
        return
    st.markdown("##### Kodun üstünde LLM kararları")
    height = min(900, max(260, 110 + len(code.splitlines()) * 23 + len(notes) * 62))
    components.html(render_code(code, findings, annotations=notes), height=height, scrolling=True)


def _hybrid_cards(cards: list[dict]) -> None:
    if not cards:
        st.success("Bulgu çıkmadı.")
        return
    categories = sorted({c["finding"]["category"] for c in cards})
    left, right = st.columns(2)
    chosen_categories = left.multiselect("Kategoriler", categories, default=categories, format_func=_category_tr)
    chosen_severities = right.multiselect("Önem", SEVERITIES, default=SEVERITIES, format_func=_severity_tr)
    st.session_state.setdefault("hy_show_elim", True)
    show_eliminated = st.checkbox("Elenen bulguları göster", key="hy_show_elim")
    visible = [c for c in cards if c["finding"]["category"] in chosen_categories
               and c["finding"]["severity"] in chosen_severities]
    for card in visible:
        if card["verdict"] != "yanlis_pozitif":
            _hybrid_card(card)
    eliminated = [c for c in visible if c["verdict"] == "yanlis_pozitif"]
    if eliminated and show_eliminated:
        st.markdown("##### Elenen bulgular")
        for card in eliminated:
            _hybrid_card(card)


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
    _render_glass_table([{"Satır": r["line"], "Kategori": _category_tr(r["category"]), "Başlık": r["title"],
                          "Neden": r["why"], "Öneri": r["fix"], "Durum": STATUS_TR[r["status"]],
                          "Örtüşen kural": ", ".join(r["ast_rules"])} for r in extras])


def _hybrid_analysis():
    st.markdown("#### 1) Statik analiz: AST bulguları")
    code = _load_editor()
    live = st.toggle("Canlı analiz", value=True, key="live_analysis")
    stale = "snapshot" in st.session_state and st.session_state["snapshot"] != code
    if (st.button("Kodu analiz et", type="primary") or (live and stale)) and not _run_analysis(code):
        return code, None
    result = st.session_state.get("result")
    if result is None:
        return code, None
    snapshot = st.session_state["snapshot"]
    if not result.valid:
        st.error("Geçersiz Python sözdizimi: " + result.findings[0].why)
        return snapshot, None
    return snapshot, result


def _ast_section(snapshot: str, result) -> None:
    _summary_metrics(result)
    authorship = analyze_authorship(snapshot)
    if authorship["valid"]:
        st.caption(f"YZ Benzerlik İndeksi: **%{authorship['ai_score']}** — {authorship['verdict_tr']}")
    _code_viewer(snapshot, result.issues, key_prefix="hy")
    if result.findings:
        _render_glass_table([{"Satır": f["line"], "Kural": f["rule"], "Kategori": _category_tr(f["category"]),
                              "Önem": _severity_tr(f["severity"]), "Bulgu": f["message"]} for f in result.issues])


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
    if st.button("LLM ile incele", key="hy_run", help="LLM bulguları doğrular ya da eler, açıklar ve düzeltme önerir.",
                 disabled=not ready) and _hybrid_run(snapshot, findings, settings, live):
        st.rerun()
    if review:
        _hybrid_review_notes(review)
    return ready


def _check_table(check: dict) -> None:
    _render_glass_table([{"Kontrol": c["kontrol"], "Sonuç": "Geçti" if c["gecti"] else "Kaldı", "Ayrıntı": c["ayrinti"]}
                         for c in check["checks"]], big=True)


def _after_panel(after: str) -> None:
    """The "Sonra" side: highlighted like the "Önce" code; the editable text sits in a second tab."""
    if not after.strip():
        st.caption("Sonra · henüz yok")
        st.text_area("Sonra sürümü", key="hy_after", height=260, label_visibility="collapsed",
                     placeholder="Düzeltilmiş kodu buraya yapıştırın ya da yukarıdan LLM ile inceleyin.")
        return
    st.caption(f"Sonra · {len(analyze(after).findings)} bulgu")
    view, edit = st.tabs(["Kod", "Düzenle"])
    with view:
        st.code(after, language="python")
    with edit:
        st.text_area("Sonra sürümü", key="hy_after", height=300, label_visibility="collapsed")


def _hybrid_compare(snapshot: str, after: str, check: dict | None, review) -> None:
    st.markdown("#### 3) Önerileri uygula: Önce | Sonra")
    _quick_patches(snapshot)
    st.session_state.setdefault("hy_after", "")
    left, right = st.columns(2)
    left.caption(f"Önce · {len(analyze(snapshot).findings)} bulgu")
    left.code(snapshot, language="python")
    with right:
        _after_panel(st.session_state.get("hy_after", ""))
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
        _render_glass_table(_case_rows(result))
    if not result.get("ok"):
        st.error(result.get("error", "Ölçüm başarısız"))
        return
    speeds = hybrid.function_speeds(result)
    if speeds:
        _render_glass_table([{"Fonksiyon": f["function"], "Girdi": f["case"], "Önce (ms)": round(f["before_ms"], 4),
                              "Sonra (ms)": round(f["after_ms"], 4),
                              "Hız oranı": f"{f['speedup']:.2f}×" if f["speedup"] else "–",
                              "Sonuç": "daha hızlı" if f["faster"] else ("YAVAŞ" if f["slower"] else "benzer")}
                             for f in speeds])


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
    st.markdown("#### 4) Dinamik analiz: çalıştırarak ölç")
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
    if st.button("Düzeltmeyi çalıştırıp ölç", key="hy_bench_run", disabled=not consent or bool(error),
                 help="Önerilen düzeltmeyi çalıştırır; sonucun aynı kaldığını ve hızını ölçer."):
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
    st.markdown("#### 5) Karar kartı")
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
    _render_glass_table(rows)
    stored = st.session_state.get("hy_review") or {}
    meta = {"source": stored.get("source"), "model": stored.get("model")}
    extras = (review or {}).get("data", {}).get("ek_sorunlar")
    report = hybrid.hybrid_report(code, after or None, cards, check, dyn, meta, extras)
    st.download_button("İnceleme raporunu indir (JSON)", json.dumps(report, indent=2, ensure_ascii=False),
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
    if not st.button("Yeniden düzelttir", key="hy_refine_btn", disabled=not ready,
                     help="Kabul edilene kadar geri bildirimle yeniden düzelttirir."):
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
        _render_glass_table([{"Tur": h["tur"], "Karar": h["baslik"],
                              "Nedenler": " | ".join(h["nedenler"]) or "—",
                              "Hata": h.get("hata", "")} for h in history])


def _hybrid_tab() -> None:
    pending = st.session_state.pop("hy_pending_after", None)
    if pending is not None:
        st.session_state["hy_after"], st.session_state["hy_after_for"] = pending
    st.subheader("Tek Dosya İnceleme")
    snapshot, result = _hybrid_analysis()
    if result is None:
        return
    _ast_section(snapshot, result)
    findings = result.issues
    st.markdown("#### 2) LLM doğrulama ve açıklama")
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
    _hybrid_compare(snapshot, after, check, review)
    _hybrid_measure(snapshot, after, review)
    _hybrid_verdict(snapshot, after, cards, check, dyn, review)
    _hybrid_refine(snapshot, after, hybrid.active_findings(cards), settings, ready, check)
    _hybrid_refine_history()


# --------------------------------------------------------------------------- Sunum Rehberi & Ana Yönlendirici

def _guide_text() -> None:
    st.subheader("Katmanlar ve Sunum Rehberi")
    _render_glass_table([
        {"Katman": "Statik (AST)", "Rolü": "Bulur ve doğrular", "Kanıt gücü": "Kural tabanlı"},
        {"Katman": "LLM", "Rolü": "Doğrular/eler, açıklar, düzeltme önerir", "Kanıt gücü": "Doğrulanmaya tabi"},
        {"Katman": "Dinamik (çalıştırma)", "Rolü": "Davranışı ve hızı ölçer", "Kanıt gücü": "Denenen girdiler için ölçüm"},
    ])


# --------------------------------------------------------------------------- Ana sayfa (Calendly tarzı tanıtım)

DEFAULT_PAGE = "ana_sayfa"


def _go(page_id: str) -> None:
    st.session_state["active_page"] = page_id


@functools.lru_cache(maxsize=1)
def _layer_visuals() -> list[str]:
    return landing.layer_visuals()


@functools.lru_cache(maxsize=1)
def _landing_data() -> tuple[dict, list[tuple[str, str]]]:
    return landing.hero_finding(), landing.metrics()


def _toggle_issue_class(index: int) -> None:
    ss = st.session_state
    ss["lp_open_class"] = None if ss.get("lp_open_class") == index else index


def _issue_class_card(index: int, is_open: bool) -> None:
    with st.container(key=f"lp_class_box_{index}"):
        st.markdown(landing.class_card(index, is_open), unsafe_allow_html=True)
        label = "Kuralları gizle" if is_open else f"{len(landing.class_rules(index))} kuralı gör"
        st.button(label, key=f"lp_open_{index}", icon=":material/expand_less:" if is_open else ":material/expand_more:",
                  on_click=functools.partial(_toggle_issue_class, index), use_container_width=True)


def _issue_class_grid() -> None:
    """The six issue classes as clickable cards; the open card's rules appear right under its row."""
    open_index = st.session_state.get("lp_open_class")
    count = len(landing.ISSUE_CLASSES)
    with st.container(key="lp_classes"):
        st.markdown(landing.classes_head(), unsafe_allow_html=True)
        for start in range(0, count, 3):
            row = list(range(start, min(start + 3, count)))
            for col, index in zip(st.columns(3, gap="small"), row):
                with col:
                    _issue_class_card(index, index == open_index)
            if open_index in row:
                with st.container(key="lp_rules_panel"):
                    st.markdown(landing.class_panel(open_index), unsafe_allow_html=True)
                    st.button("Tüm kural kataloğu (Statik katman)", key="lp_rules_catalog", icon=":material/arrow_forward:",
                              on_click=functools.partial(_go, "guide_static"))


def _home_page() -> None:
    finding, numbers = _landing_data()
    text_col, visual_col = st.columns([1, 1.05], gap="large", vertical_alignment="center")
    with text_col:
        st.markdown(landing.hero_text(), unsafe_allow_html=True)
        b1, b2 = st.columns(2)
        b1.button("Tek dosya incele", type="primary", key="lp_go_hybrid", on_click=functools.partial(_go, "hybrid"),
                  use_container_width=True)
        b2.button("Proje (ZIP) incele", key="lp_go_project", on_click=functools.partial(_go, "proj_zip"),
                  use_container_width=True)
    with visual_col:
        st.markdown(landing.hero_visual(finding), unsafe_allow_html=True)
    st.markdown(landing.metric_strip(numbers), unsafe_allow_html=True)
    st.markdown(landing.layers_intro(), unsafe_allow_html=True)
    for i, picture in enumerate(_layer_visuals()):
        with st.container(key=f"lp_layer_{i}"):
            cols = st.columns([1, 1.1], gap="large", vertical_alignment="center")
            text_col, picture_col = (cols[0], cols[1]) if i % 2 == 0 else (cols[1], cols[0])
            text_col.markdown(landing.layer_text(i), unsafe_allow_html=True)
            text_col.button(landing.LAYERS[i][4], key=f"lp_layer_go_{i}", icon=":material/arrow_forward:",
                            on_click=functools.partial(_go, landing.LAYERS[i][5]))
            picture_col.markdown(picture, unsafe_allow_html=True)
    _issue_class_grid()
    with st.container(key="lp_cta"):
        st.markdown(landing.closing(), unsafe_allow_html=True)
        _, mid, _ = st.columns([1.3, 1, 1.3])
        mid.button("İncelemeyi başlat", type="primary", key="lp_cta_go", on_click=functools.partial(_go, "hybrid"),
                   use_container_width=True)


PAGE_RENDERERS = {
    "ana_sayfa": _home_page,
    "proj_zip": _project_tab,
    "proj_ai_cmp": _dataset_tab,
    "proj_eval": _evaluation_tab,
    "hybrid": _hybrid_tab,
    "guide_info": _guide_text,
    "guide_static": _static_tab,
    "guide_dynamic": _dynamic_tab,
    "guide_llm": _llm_intro,
}


def _preserve_state() -> None:
    for key in KEPT_STATE:
        if key in st.session_state:
            st.session_state[key] = st.session_state[key]


def _main() -> None:
    st.set_page_config(page_title="Aatron", page_icon=":material/code_blocks:", layout="wide")
    st.markdown(_APP_CSS, unsafe_allow_html=True)
    _preserve_state()
    _top_nav()
    _scroll_to_top()
    with st.container(key="qs_page"):
        page_id = st.session_state.get("active_page", DEFAULT_PAGE)
        PAGE_RENDERERS.get(page_id, _home_page)()
        st.markdown('<div class="qs-center-stage"></div>', unsafe_allow_html=True)
    _footer()


_main()