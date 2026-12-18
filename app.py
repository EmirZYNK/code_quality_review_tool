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

_APP_CSS = """<style>
[data-testid="stHeader"],[data-testid="stToolbar"],[data-testid="stDecoration"],
[data-testid="stElementContainer"]:has(style),
[data-testid="stElementContainer"]:has(.qs-tabbar),
[data-testid="stElementContainer"]:has(.qs-center-stage),
[data-testid="stElementContainer"]:has(.qs-green-hook){
    display:none !important;height:0 !important;margin:0 !important;padding:0 !important;
}
html,body,[data-testid="stAppViewContainer"],.stApp,[data-testid="stMain"]{
    height:100vh !important;max-height:100vh !important;overflow:hidden !important;
    background:
        radial-gradient(circle at 18% 12%,rgba(132,152,206,.92) 0%,rgba(132,152,206,0) 52%),
        radial-gradient(circle at 85% 18%,rgba(164,174,214,.85) 0%,rgba(164,174,214,0) 55%),
        radial-gradient(circle at 75% 88%,rgba(242,198,184,.92) 0%,rgba(242,198,184,0) 58%),
        linear-gradient(165deg,#8c9ec9 0%,#9faed6 28%,#c7b4cd 58%,#e9bdb5 84%,#f4cbbd 100%) !important;
    background-attachment:fixed !important;color:#0f172a !important;
}
.block-container,[data-testid="stAppViewBlockContainer"],[data-testid="stMainBlockContainer"]{
    max-width:100% !important;width:100% !important;height:100vh !important;
    padding:0 !important;margin:0 !important;overflow:hidden !important;
}
[data-testid="stMainBlockContainer"]>[data-testid="stVerticalBlock"],
[data-testid="stAppViewBlockContainer"]>[data-testid="stVerticalBlock"]{
    gap:0 !important;padding:0 !important;margin:0 !important;height:100vh !important;
}
[data-testid="stHorizontalBlock"]:has(>[data-testid="stColumn"] .qs-left-rail),
[data-testid="stHorizontalBlock"]:has(>[data-testid="column"] .qs-left-rail){
    gap:0 !important;margin:0 !important;padding:0 !important;
    height:100vh !important;max-height:100vh !important;overflow:hidden !important;align-items:stretch !important;
}
[data-testid="stColumn"]:has(.qs-left-rail),[data-testid="column"]:has(.qs-left-rail){
    background:rgba(255,255,255,.62) !important;
    backdrop-filter:blur(24px) saturate(165%) !important;-webkit-backdrop-filter:blur(24px) saturate(165%) !important;
    border-right:1px solid rgba(255,255,255,.85) !important;border-radius:0 !important;
    padding:18px 16px 48px !important;height:100vh !important;max-height:100vh !important;
    overflow-y:auto !important;overflow-x:hidden !important;
}
[data-testid="stColumn"]:has(.qs-right-rail),[data-testid="column"]:has(.qs-right-rail){
    background:rgba(255,255,255,.62) !important;
    backdrop-filter:blur(24px) saturate(165%) !important;-webkit-backdrop-filter:blur(24px) saturate(165%) !important;
    border-left:1px solid rgba(255,255,255,.85) !important;border-radius:0 !important;
    padding:18px 16px 48px !important;height:100vh !important;max-height:100vh !important;
    overflow-y:auto !important;overflow-x:hidden !important;
}
[data-testid="stColumn"]:has(.qs-center-stage),[data-testid="column"]:has(.qs-center-stage){
    background:transparent !important;border:none !important;border-radius:0 !important;
    padding:0 28px 110px !important;height:100vh !important;max-height:100vh !important;
    overflow-y:auto !important;overflow-x:hidden !important;
}
[data-testid="stColumn"]:has(.qs-center-stage):not(:has(.qs-tabbar)),
[data-testid="column"]:has(.qs-center-stage):not(:has(.qs-tabbar)){
    padding-top:22px !important;
}
[data-testid="stColumn"]::-webkit-scrollbar{width:7px;height:7px}
[data-testid="stColumn"]::-webkit-scrollbar-track{background:transparent}
[data-testid="stColumn"]::-webkit-scrollbar-thumb{background:rgba(15,23,42,.20);border-radius:999px}
[data-testid="stColumn"]::-webkit-scrollbar-thumb:hover{background:rgba(15,23,42,.35)}
.qs-brand-side{
    display:flex;align-items:center;gap:8px;font-size:1.34rem;font-weight:800;letter-spacing:-.02em;
    color:#0f172a;padding:0 4px 12px;margin-bottom:10px;border-bottom:1px solid rgba(148,163,184,.28);
}
.qs-rail-title{font-size:11px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;
               color:#475569 !important;margin:4px 4px 8px}
.qs-divider{height:1px;background:rgba(148,163,184,.28);margin:12px 0}
.qs-status-stack{display:flex;flex-direction:column;gap:6px;margin-top:12px}
.qs-chip{font-size:11.5px;font-weight:600;padding:6px 10px;border-radius:8px;
         background:rgba(255,255,255,.80);border:1px solid rgba(148,163,184,.35);color:#1e293b !important}
.qs-chip.ok{border-color:rgba(34,197,94,.45);color:#166534 !important;background:rgba(240,253,244,.88)}
.qs-chip.warn{border-color:rgba(245,158,11,.5);color:#92400e !important;background:rgba(255,251,235,.88)}
.qs-chip.info{border-color:rgba(99,102,241,.4);color:#3730a3 !important;background:rgba(238,242,255,.88)}
.qs-empty-box{text-align:center;padding:80px 28px;border-radius:16px;
              background:rgba(255,255,255,.52);backdrop-filter:blur(16px);
              border:1px dashed rgba(100,116,139,.38);margin-top:24px}
.qs-empty-box h3{margin:0 0 8px;color:#0f172a !important;font-size:1.2rem}
.qs-empty-box p{margin:0;color:#475569 !important;font-size:.94rem}
.qs-file-bar{display:flex;align-items:center;justify-content:space-between;padding:9px 14px;border-radius:10px;
             background:rgba(255,255,255,.84);border:1px solid rgba(255,255,255,.94);
             color:#0f172a !important;font:13px ui-monospace,monospace;font-weight:600;margin-bottom:10px}
.qs-bottom-spacer{height:110px;width:100%}
.stMarkdown,.stMarkdown p,.stMarkdown li,[data-testid="stWidgetLabel"] p,
h1,h2,h3,h4,h5,h6,[data-testid="stCheckbox"] label p,[data-testid="stToggle"] label p{color:#0f172a !important}
[data-testid="stCaptionContainer"] p{color:#334155 !important}
button[kind="secondary"],button[data-testid="stBaseButton-secondary"],[data-testid="stDownloadButton"] button{
    background:rgba(255,255,255,.84) !important;color:#0f172a !important;
    border:1px solid rgba(148,163,184,.42) !important;border-radius:10px !important;
    white-space:normal !important;height:auto !important;min-height:36px !important;padding:7px 11px !important;
    box-shadow:0 2px 6px rgba(15,23,42,.04) !important;
}
button[kind="secondary"] p,button[data-testid="stBaseButton-secondary"] p,
[data-testid="stDownloadButton"] button p{
    color:#0f172a !important;white-space:normal !important;overflow:visible !important;
    text-overflow:unset !important;line-height:1.25 !important;
}
button[kind="secondary"]:hover,button[data-testid="stBaseButton-secondary"]:hover,
[data-testid="stDownloadButton"] button:hover{
    background:#ffffff !important;border-color:rgba(79,70,229,.5) !important;
}
button[kind="primary"],button[data-testid="stBaseButton-primary"]{
    background:linear-gradient(135deg,#3b5bdb,#4f46e5) !important;color:#ffffff !important;
    border:none !important;border-radius:10px !important;min-height:36px !important;
    white-space:normal !important;height:auto !important;padding:7px 12px !important;
}
button[kind="primary"] p,button[data-testid="stBaseButton-primary"] p{
    color:#ffffff !important;white-space:normal !important;overflow:visible !important;line-height:1.25 !important;
}
[data-testid="stVerticalBlock"]:has(>[data-testid="stElementContainer"] .qs-green-hook) > [data-testid="stElementContainer"] .stButton button{
    background:linear-gradient(135deg,#10b981,#059669) !important;color:#ffffff !important;
    border:none !important;border-radius:12px !important;font-weight:700 !important;
    min-height:42px !important;box-shadow:0 6px 18px rgba(5,150,105,.28) !important;
    justify-content:center !important;text-align:center !important;
}
[data-testid="stVerticalBlock"]:has(>[data-testid="stElementContainer"] .qs-green-hook) > [data-testid="stElementContainer"] .stButton button p{
    color:#ffffff !important;font-weight:700 !important;text-align:center !important;width:100% !important;
}
[data-testid="stVerticalBlock"]:has(>[data-testid="stElementContainer"] .qs-green-hook) > [data-testid="stElementContainer"] .stButton button:hover{
    background:linear-gradient(135deg,#059669,#047857) !important;
    box-shadow:0 8px 22px rgba(5,150,105,.38) !important;
}
[data-testid="stColumn"]:has(.qs-left-rail) .stButton button,
[data-testid="stColumn"]:has(.qs-right-rail) .stButton button{
    justify-content:flex-start !important;text-align:left !important;
}
[data-testid="stColumn"]:has(.qs-center-stage) [data-testid="stHorizontalBlock"]:has(>[data-testid="stColumn"] .qs-tabbar),
[data-testid="stColumn"]:has(.qs-center-stage) [data-testid="stHorizontalBlock"]:has(>[data-testid="column"] .qs-tabbar){
    position:sticky !important;top:0 !important;z-index:30 !important;
    background:rgba(255,255,255,.58) !important;backdrop-filter:blur(18px) !important;-webkit-backdrop-filter:blur(18px) !important;
    border:1px solid rgba(255,255,255,.82) !important;border-top:none !important;
    border-radius:0 0 12px 12px !important;padding:0 6px !important;margin:0 0 18px 0 !important;
    gap:2px !important;align-items:stretch !important;
}
[data-testid="stColumn"]:has(.qs-center-stage) [data-testid="stHorizontalBlock"]:has(>[data-testid="stColumn"] .qs-tabbar) [data-testid="stVerticalBlock"]{
    gap:0 !important;
}
[data-testid="stColumn"]:has(.qs-center-stage) [data-testid="stHorizontalBlock"]:has(>[data-testid="stColumn"] .qs-tabbar) .stButton button{
    border-radius:0 !important;border:none !important;border-right:1px solid rgba(148,163,184,.25) !important;
    background:transparent !important;color:#334155 !important;min-height:40px !important;
    padding:6px 12px !important;font-size:12.5px !important;box-shadow:none !important;
}
[data-testid="stColumn"]:has(.qs-center-stage) [data-testid="stHorizontalBlock"]:has(>[data-testid="stColumn"] .qs-tabbar) .stButton button:hover{
    background:rgba(255,255,255,.55) !important;
}
[data-testid="stColumn"]:has(.qs-center-stage) [data-testid="stHorizontalBlock"]:has(>[data-testid="stColumn"] .qs-tabbar) .stButton button[kind="primary"]{
    background:rgba(255,255,255,.90) !important;color:#0f172a !important;
    border-bottom:2px solid #4f46e5 !important;font-weight:600 !important;
}
[data-testid="stColumn"]:has(.qs-center-stage) [data-testid="stHorizontalBlock"]:has(>[data-testid="stColumn"] .qs-tabbar) .stButton button[kind="primary"] p{
    color:#0f172a !important;
}
[data-testid="stFileUploaderDropzone"]{
    background:rgba(255,255,255,.84) !important;border:1.5px dashed rgba(99,102,241,.45) !important;
    border-radius:12px !important;color:#1e293b !important;
}
[data-testid="stFileUploaderDropzone"] span,[data-testid="stFileUploaderDropzone"] small,
[data-testid="stFileUploaderDropzone"] div{color:#334155 !important}
[data-testid="stFileUploaderDropzone"] button,[data-testid="stFileUploader"] button{
    background:#ffffff !important;color:#0f172a !important;border:1px solid rgba(148,163,184,.5) !important;
}
[data-testid="stFileUploaderDropzone"] button *,[data-testid="stFileUploader"] button *{color:#0f172a !important}
[data-testid="stFileUploaderDropzone"] svg{fill:#4f46e5 !important;color:#4f46e5 !important}
[data-testid="stFileUploader"] ul,[data-testid="stFileUploader"] li,
[data-testid="stFileUploader"] [data-testid="stFileUploaderFile"],
[data-testid="stFileUploader"] [data-testid="stFileUploaderFile"]>div,
[data-testid="stFileUploader"] [data-testid="stFileUploaderFileData"],
[data-testid="stFileUploader"] [data-testid="stFileUploaderFileName"]{
    background-color:rgba(255,255,255,.94) !important;color:#0f172a !important;
}
[data-testid="stFileUploader"] [data-testid="stFileUploaderFile"]{
    border:1px solid rgba(148,163,184,.45) !important;border-radius:10px !important;padding:4px 8px !important;
}
[data-testid="stFileUploader"] [data-testid="stFileUploaderFile"] span,
[data-testid="stFileUploader"] [data-testid="stFileUploaderFile"] small,
[data-testid="stFileUploader"] [data-testid="stFileUploaderFile"] div{color:#0f172a !important}
[data-testid="stFileUploader"] [data-testid="stFileUploaderFile"] svg{fill:#4f46e5 !important;color:#4f46e5 !important}
[data-testid="stFileUploaderDeleteBtn"] button{
    background:transparent !important;border:none !important;color:#475569 !important;
}
[data-testid="stTextArea"] textarea,[data-testid="stTextInput"] input,
[data-baseweb="base-input"],[data-baseweb="textarea"],[data-baseweb="input"]{
    background:rgba(255,255,255,.90) !important;color:#0f172a !important;
    caret-color:#0f172a !important;border-color:rgba(148,163,184,.45) !important;border-radius:10px !important;
}
[data-testid="stTextInput"] button{
    background:transparent !important;color:#475569 !important;border:none !important;
}
[data-baseweb="select"]>div{
    background:rgba(255,255,255,.90) !important;color:#0f172a !important;
    border:1px solid rgba(148,163,184,.45) !important;border-radius:10px !important;
}
[data-baseweb="select"] span,[data-baseweb="select"] svg{color:#0f172a !important;fill:#0f172a !important}
[data-baseweb="tag"]{background:rgba(79,70,229,.14) !important;color:#1e1b4b !important}
[data-baseweb="tag"] span{color:#1e1b4b !important}
[data-baseweb="popover"],ul[role="listbox"]{background:rgba(255,255,255,.98) !important;color:#0f172a !important}
li[role="option"],li[role="option"] *{color:#0f172a !important}
[data-testid="stExpander"] details{
    background:rgba(255,255,255,.76) !important;border:1px solid rgba(255,255,255,.90) !important;
    border-radius:12px !important;box-shadow:0 4px 14px rgba(15,23,42,.04) !important;
}
[data-testid="stExpander"] summary,[data-testid="stExpander"] summary *{
    color:#0f172a !important;background:transparent !important;
}
[data-testid="stCode"],[data-testid="stCode"] pre{
    background:rgba(255,255,255,.88) !important;color:#0f172a !important;
    border:1px solid rgba(148,163,184,.35) !important;border-radius:10px !important;
}
[data-testid="stCode"] code,[data-testid="stCode"] span{color:#0f172a !important}
[data-testid="stAlert"]{
    background:rgba(255,255,255,.86) !important;border-radius:12px !important;color:#0f172a !important;
    border:1px solid rgba(255,255,255,.92) !important;
}
[data-testid="stAlert"] p,[data-testid="stAlert"] *{color:#0f172a !important}
[data-testid="stMetric"]{
    background:rgba(255,255,255,.80) !important;backdrop-filter:blur(12px);
    border:1px solid rgba(255,255,255,.94) !important;border-radius:12px;padding:13px 15px;
    box-shadow:0 4px 14px rgba(15,23,42,.04);
}
[data-testid="stMetricLabel"],[data-testid="stMetricLabel"] p{color:#475569 !important}
[data-testid="stMetricValue"]{color:#0f172a !important}
[data-testid="stMetricDelta"]{color:#0d9488 !important}
[data-testid="stTabs"] [role="tab"]{color:#334155 !important}
[data-testid="stTabs"] [aria-selected="true"]{color:#3b5bdb !important;font-weight:700 !important}
[data-baseweb="tab-highlight"]{background-color:#4f46e5 !important}
[data-baseweb="tab-border"]{background-color:rgba(148,163,184,.35) !important}
[data-testid="stTable"] table,[data-testid="stTable"] th,[data-testid="stTable"] td{
    background:rgba(255,255,255,.84) !important;color:#0f172a !important;border-color:rgba(148,163,184,.3) !important;
}
[data-testid="stCheckbox"] [data-baseweb="checkbox"]>div:first-child{
    background-color:rgba(255,255,255,.90) !important;border-color:#6366f1 !important;
}
[data-testid="stCheckbox"] input:checked+div,[data-testid="stCheckbox"] [aria-checked="true"]{
    background-color:#4f46e5 !important;border-color:#4f46e5 !important;
}
.qs-table-wrap{overflow:auto;border-radius:12px;border:1px solid rgba(255,255,255,.90);
               background:rgba(255,255,255,.78);backdrop-filter:blur(12px);
               box-shadow:0 4px 18px rgba(15,23,42,.05);margin-bottom:10px}
.qs-glass-table{width:100%;border-collapse:collapse;font-size:13px;color:#0f172a}
.qs-glass-table thead th{position:sticky;top:0;background:rgba(241,245,249,.96);color:#334155;
                         font-weight:700;text-align:left;padding:10px 12px;
                         border-bottom:1px solid rgba(148,163,184,.28);z-index:1}
.qs-glass-table tbody td{padding:9px 12px;border-bottom:1px solid rgba(148,163,184,.16);color:#1e293b}
.qs-glass-table tbody tr:hover td{background:rgba(99,102,241,.06)}
.qs-card{border:1px solid rgba(148,163,184,.35);border-left:4px solid #60a5fa;border-radius:12px;
         padding:12px 16px;margin:8px 0;background:rgba(255,255,255,.84);backdrop-filter:blur(8px);
         box-shadow:0 3px 12px rgba(15,23,42,.04)}
.qs-card.high,.qs-card.critical{border-left-color:#ef4444;background:rgba(254,242,242,.90)}
.qs-card.medium{border-left-color:#f59e0b;background:rgba(255,251,235,.90)}
.qs-card.ok{border-left-color:#22c55e;background:rgba(240,253,244,.90)}
.qs-card-head{font-weight:600;margin-bottom:6px;display:flex;gap:8px;flex-wrap:wrap;align-items:center;color:#0f172a}
.qs-pill{font-size:11px;padding:2px 8px;border-radius:999px;font-weight:600;background:rgba(148,163,184,.2);color:#1e293b}
.qs-pill.high,.qs-pill.critical{background:rgba(239,68,68,.18);color:#dc2626}
.qs-pill.medium{background:rgba(245,158,11,.18);color:#b45309}
.qs-pill.ok{background:rgba(34,197,94,.18);color:#15803d}
.qs-card p{margin:4px 0;font-size:14px;line-height:1.5;color:#1e293b}
.qs-cmp-wrap{display:flex;flex-direction:column;gap:0;margin-top:16px}
.qs-cmp-card{border-radius:16px;padding:18px 20px;backdrop-filter:blur(16px);
             box-shadow:0 8px 24px rgba(15,23,42,.07)}
.qs-cmp-card.before{background:rgba(254,242,242,.88);border:1.5px solid rgba(239,68,68,.45);
                    border-left:6px solid #dc2626}
.qs-cmp-card.after{background:rgba(240,253,244,.90);border:1.5px solid rgba(34,197,94,.50);
                   border-left:6px solid #16a34a}
.qs-cmp-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:14px;flex-wrap:wrap;gap:8px}
.qs-cmp-badge{font-size:12px;font-weight:800;letter-spacing:.06em;padding:4px 12px;border-radius:999px;color:#ffffff}
.qs-cmp-badge.before{background:#dc2626}
.qs-cmp-badge.after{background:#16a34a}
.qs-cmp-sub{font-size:12.5px;font-weight:600;color:#334155}
.qs-cmp-sub.err{color:#b91c1c}
.qs-cmp-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}
.qs-mcell{background:rgba(255,255,255,.82);border:1px solid rgba(255,255,255,.95);
          border-radius:10px;padding:10px 12px}
.qs-mcell .lbl{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.04em;color:#64748b}
.qs-mcell .val{font-size:17px;font-weight:800;color:#0f172a;margin-top:3px}
.qs-mcell .val.bad{color:#b91c1c}
.qs-mcell .val.good{color:#15803d}
.qs-cmp-files{display:flex;flex-wrap:wrap;gap:7px;margin-top:12px;padding-top:10px;
              border-top:1px solid rgba(148,163,184,.25)}
.qs-fpill{font-size:11.5px;font-weight:600;padding:4px 10px;border-radius:8px;
          background:rgba(255,255,255,.84);border:1px solid rgba(148,163,184,.30);color:#1e293b}
.qs-cmp-arrow{display:flex;align-items:center;justify-content:center;gap:10px;padding:10px 0;flex-wrap:wrap}
.qs-arrow-circle{width:38px;height:38px;border-radius:50%;display:flex;align-items:center;justify-content:center;
                 background:rgba(255,255,255,.92);border:1.5px solid rgba(79,70,229,.35);
                 color:#0f172a;font-size:18px;font-weight:800;box-shadow:0 4px 12px rgba(15,23,42,.08)}
.qs-delta-pill{font-size:12px;font-weight:700;padding:4px 11px;border-radius:999px;
               background:rgba(255,255,255,.88);border:1px solid rgba(148,163,184,.35);color:#0f172a}
.qs-delta-pill.good{background:rgba(220,252,231,.92);border-color:rgba(22,163,74,.4);color:#15803d}
.qs-delta-pill.warn{background:rgba(254,226,226,.92);border-color:rgba(220,38,38,.4);color:#b91c1c}
</style>"""

KEPT_STATE = (
    "hy_after", "hy_cases", "llm_key", "llm_provider", "llm_model_name", "llm_live", "llm_consent",
    "hy_show_elim", "hy_mode", "hy_consent", "hy_repeats", "hy_allow_change", "hy_rounds",
    "proj_cases", "proj_llm_key", "proj_llm_model", "proj_max_turns", "proj_llm_live",
    "proj_consent", "proj_allow_change", "proj_bench_mode", "proj_bench_consent",
    "right_api_open", "right_api_key_in", "right_api_model_in",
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


def _render_glass_table(rows: list[dict], max_height: int = 340) -> None:
    if not rows:
        return
    cols = list(rows[0].keys())
    head = "".join(f"<th>{escape(str(c))}</th>" for c in cols)
    body = "".join(
        "<tr>" + "".join(f"<td>{escape(str(row.get(c, '')))}</td>" for c in cols) + "</tr>"
        for row in rows
    )
    st.markdown(
        f'<div class="qs-table-wrap" style="max-height:{max_height}px">'
        f'<table class="qs-glass-table"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>'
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


def _static_findings(code: str, findings: list[dict]) -> None:
    st.markdown("#### 2) Düğüm eşleşmeleri")
    if findings:
        st.dataframe(finding_nodes(code, findings), hide_index=True, use_container_width=True)
        st.markdown("#### 3) Kategori dağılımı")
        st.bar_chart(pd.Series(category_counts(findings), name="Bulgu"))
    else:
        st.success("Bu kodda bulgu çıkmadı.")


def _static_catalog(findings: list[dict]) -> None:
    st.markdown("#### 4) Kural kataloğu")
    rows = rule_table(findings)
    only_hits = st.checkbox("Yalnızca tetiklenen kurallar", value=False, key="catalog_hits")
    shown = [r for r in rows if r["Bu kodda"] > 0] if only_hits else rows
    st.dataframe(shown, hide_index=True, use_container_width=True)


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
    st.markdown('<div class="qs-left-rail qs-brand-side">◈ Aatron</div>'
                '<div class="qs-rail-title">Explorer · Proje ZIP</div>', unsafe_allow_html=True)
    archive = st.file_uploader("Proje ZIP dosyası", type=["zip"], key="project_zip", label_visibility="collapsed")
    if archive is not None:
        sig = (archive.name, archive.size)
        if st.session_state.get("proj_zip_sig") != sig:
            try:
                _set_project_files(scan_archive(archive.getvalue()))
                st.session_state["proj_zip_sig"] = sig
            except ValueError as exc:
                st.error(str(exc))
    if st.button("Projeyi tara", disabled=archive is None, key="proj_scan_btn", use_container_width=True) and archive:
        try:
            _set_project_files(scan_archive(archive.getvalue()))
        except ValueError as exc:
            st.error(str(exc))
    if st.button("Hazır çok dosyalı örnek projeyi yükle", key="proj_demo_btn", use_container_width=True):
        _set_project_files(_demo_project_entries())
        st.rerun()
    index = st.session_state.get("proj_index")
    if not index:
        return
    st.markdown('<div class="qs-divider"></div><div class="qs-rail-title">Dosya Yapısı</div>', unsafe_allow_html=True)
    _render_tree_node(_build_file_tree(list(index["files"])), index)


# --------------------------------------------------------------------------- Sağ Bar (Sayfa Navigasyonu & LLM Anahtarı)

def _sync_api_inputs() -> None:
    key = st.session_state.get("right_api_key_in", "")
    model = st.session_state.get("right_api_model_in", "claude-haiku-5-5")
    st.session_state["proj_llm_key"] = key
    st.session_state["llm_key"] = key
    st.session_state["proj_llm_model"] = model
    st.session_state["llm_model_name"] = model


def _on_api_key_change() -> None:
    _sync_api_inputs()
    if st.session_state.get("right_api_key_in", "").strip():
        st.session_state["right_api_open"] = False


def _right_api_panel() -> None:
    ss = st.session_state
    ss.setdefault("proj_llm_model", "claude-haiku-5-5")
    cur_key = ss.get("proj_llm_key") or ss.get("llm_key", "")
    ss.setdefault("right_api_key_in", cur_key)
    ss.setdefault("right_api_model_in", ss.get("proj_llm_model", "claude-haiku-5-5"))
    ss.setdefault("right_api_open", not bool(cur_key))
    is_open = ss["right_api_open"]
    has_key = bool(cur_key.strip())
    arrow = "▾" if is_open else "▸"
    status_tag = " (Kayıtlı)" if has_key else " (Gerekli)"
    st.markdown('<div class="qs-divider"></div>', unsafe_allow_html=True)
    if st.button(f"{arrow} 🔑 LLM Anahtarı{status_tag}", key="right_api_toggle", use_container_width=True):
        ss["right_api_open"] = not is_open
        st.rerun()
    if is_open:
        st.text_input("Anthropic API Anahtarı", type="password", key="right_api_key_in",
                      on_change=_on_api_key_change, placeholder="sk-ant-...")
        st.text_input("Model", key="right_api_model_in", on_change=_sync_api_inputs)
        if st.button("Kaydet ve Gizle", key="right_api_save", use_container_width=True):
            _sync_api_inputs()
            ss["right_api_open"] = False
            st.rerun()


def _nav_button(label: str, page_id: str, indent: bool = False) -> None:
    active = st.session_state.get("active_page", "proj_zip") == page_id
    target = st
    if indent:
        _, target = st.columns([0.1, 0.9])
    if target.button(label, key=f"nav_{page_id}", type="primary" if active else "secondary", use_container_width=True):
        st.session_state["active_page"] = page_id
        st.rerun()


def _nav_group(label: str, state_key: str, items: list[tuple[str, str]]) -> None:
    expanded = st.session_state.get(state_key, False)
    arrow = "▾" if expanded else "▸"
    if st.button(f"{arrow} {label}", key=f"grp_{state_key}", use_container_width=True):
        st.session_state[state_key] = not expanded
        st.rerun()
    if expanded:
        for item_label, page_id in items:
            _nav_button(item_label, page_id, indent=True)


def _right_status_footer() -> None:
    status = docker_status()
    dyn_cls = "ok" if status["daemon"] else "warn"
    dyn_txt = "Dinamik: Docker hazır" if status["daemon"] else ("Dinamik: Docker kapalı" if status["cli"] else "Dinamik: Yerel yedek")
    ss = st.session_state
    key = ss.get("proj_llm_key") or ss.get("llm_key", "") or llm.Settings(provider="Anthropic Claude").resolved_key()
    llm_cls = "ok" if key else "info"
    llm_txt = "LLM: Anthropic Claude" if key else "LLM: Anahtar yok"
    st.markdown(
        '<div class="qs-divider"></div><div class="qs-status-stack">'
        '<span class="qs-chip ok">Statik: AST hazır</span>'
        f'<span class="qs-chip {dyn_cls}">{escape(dyn_txt)}</span>'
        f'<span class="qs-chip {llm_cls}">{escape(llm_txt)}</span>'
        '</div>',
        unsafe_allow_html=True,
    )


def _right_nav_sidebar() -> None:
    st.markdown('<div class="qs-right-rail qs-rail-title">Sayfalar</div>', unsafe_allow_html=True)
    st.session_state.setdefault("active_page", "proj_zip")
    st.session_state.setdefault("nav_exp_proj", True)
    st.session_state.setdefault("nav_exp_guide", False)
    _nav_group("Proje ve Değerlendirme", "nav_exp_proj", [
        ("Proje (ZIP)", "proj_zip"),
        ("İnsan vs YZ", "proj_ai_cmp"),
        ("Kural Değerlendirmesi", "proj_eval"),
    ])
    _nav_button("Hibrit İnceleme", "hybrid")
    _nav_group("Katmanlar ve Sunum Rehberi", "nav_exp_guide", [
        ("Sunum rehberi", "guide_info"),
        ("Statik katman", "guide_static"),
        ("Dinamik katman (elle ölçüm)", "guide_dynamic"),
        ("LLM katmanı", "guide_llm"),
    ])
    _right_api_panel()
    _right_status_footer()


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
            ss["right_api_open"] = True
            st.warning("Sağ panelden API anahtarınızı girin.")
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
        if cols[0].button("◈ Proje Özeti", key="vstab_home",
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
    files = st.session_state.get("proj_files")
    index = st.session_state.get("proj_index")
    if not files or not index:
        st.markdown(
            '<div class="qs-empty-box">'
            '<h3>◈ Aatron · Proje ve Değerlendirme</h3>'
            '<p>Sol panelden bir .zip projesi yükleyin veya örnek projeyi açın.</p>'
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
        st.dataframe(_comparison_rows(pair), hide_index=True, use_container_width=True)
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
    t1, t2 = st.tabs(["İki Kodu Karşılaştır (İnsan vs YZ)", "Toplu Veri Seti (CSV)"])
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


def _evaluation_tab() -> None:
    st.subheader("Kural Değerlendirmesi")
    if not st.button("Kural değerlendirmesini çalıştır"):
        return
    report = evaluate()
    micro = report["micro"]
    cols = st.columns(4)
    cols[0].metric("Vaka", report["cases"])
    cols[1].metric("Precision", micro["precision"])
    cols[2].metric("Recall", micro["recall"])
    cols[3].metric("F1", micro["f1"])
    st.dataframe([{"kural": rule, **row} for rule, row in report["rules"].items()],
                 hide_index=True, use_container_width=True)
    if report["mismatches"]:
        st.dataframe(report["mismatches"], hide_index=True, use_container_width=True)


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
    st.dataframe([{"Satır": r["line"], "Kategori": _category_tr(r["category"]), "Başlık": r["title"],
                   "Neden": r["why"], "Öneri": r["fix"], "Durum": STATUS_TR[r["status"]],
                   "Örtüşen kural": ", ".join(r["ast_rules"])} for r in extras],
                 hide_index=True, use_container_width=True)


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
        st.dataframe([{"Satır": f["line"], "Kural": f["rule"], "Kategori": _category_tr(f["category"]),
                       "Önem": _severity_tr(f["severity"]), "Bulgu": f["message"]} for f in result.issues],
                     hide_index=True, use_container_width=True)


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
    st.markdown("#### 3) Önerileri uygula: Önce | Sonra")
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
        st.dataframe(_case_rows(result), hide_index=True, use_container_width=True)
    if not result.get("ok"):
        st.error(result.get("error", "Ölçüm başarısız"))
        return
    speeds = hybrid.function_speeds(result)
    if speeds:
        st.dataframe([{"Fonksiyon": f["function"], "Girdi": f["case"], "Önce (ms)": round(f["before_ms"], 4),
                       "Sonra (ms)": round(f["after_ms"], 4),
                       "Hız oranı": f"{f['speedup']:.2f}×" if f["speedup"] else "–",
                       "Sonuç": "daha hızlı" if f["faster"] else ("YAVAŞ" if f["slower"] else "benzer")}
                      for f in speeds], hide_index=True, use_container_width=True)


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
    st.subheader("Hibrit İnceleme")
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
    st.table(pd.DataFrame([
        {"Katman": "Statik (AST)", "Rolü": "Bulur ve doğrular", "Kanıt gücü": "Kural tabanlı"},
        {"Katman": "LLM", "Rolü": "Doğrular/eler, açıklar, düzeltme önerir", "Kanıt gücü": "Doğrulanmaya tabi"},
        {"Katman": "Dinamik (çalıştırma)", "Rolü": "Davranışı ve hızı ölçer", "Kanıt gücü": "Denenen girdiler için ölçüm"},
    ]).set_index("Katman"))


PAGE_RENDERERS = {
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
    st.set_page_config(page_title="Aatron", page_icon="◈", layout="wide")
    st.markdown(_APP_CSS, unsafe_allow_html=True)
    _preserve_state()
    left_col, center_col, right_col = st.columns([1.32, 4.36, 1.32], gap="small")
    with left_col:
        _left_project_sidebar()
    with right_col:
        _right_nav_sidebar()
    with center_col:
        page_id = st.session_state.get("active_page", "proj_zip")
        PAGE_RENDERERS.get(page_id, _project_tab)()
        st.markdown('<div class="qs-bottom-spacer"></div><div class="qs-center-stage"></div>',
                    unsafe_allow_html=True)


_main()