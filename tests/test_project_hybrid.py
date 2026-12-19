"""Çok dosyalı proje indeksi, Claude ajan döngüsü ve proje sandbox'ı testleri (ağ ve Docker yok)."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from quality_studio import benchmark as bench
from quality_studio import llm, project_agent, project_index
from quality_studio.project_scan import _analyze_source

DB_PY = '''def get_user(conn, user_id):
    """Kullanıcıyı getirir."""
    query = "SELECT id, name FROM users WHERE id = " + str(user_id)
    return conn.execute(query).fetchone()
'''

ROUTES_PY = '''from db import get_user


def handle_profile(conn, request_id):
    if request_id == None:
        return None
    return get_user(conn, request_id)
'''

TEST_PY = '''import sqlite3
import unittest
from routes import handle_profile


class ProfileTests(unittest.TestCase):
    def test_profile(self):
        conn = sqlite3.connect(":memory:")
        conn.execute("CREATE TABLE users (id INTEGER, name TEXT)")
        conn.execute("INSERT INTO users VALUES (1, 'Ada')")
        self.assertIsNone(handle_profile(conn, None))
        self.assertEqual(handle_profile(conn, 1), (1, "Ada"))
'''

DB_FIXED = '''def get_user(conn, user_id):
    """Kullanıcıyı parametreli sorguyla getirir."""
    return conn.execute("SELECT id, name FROM users WHERE id = ?", (user_id,)).fetchone()
'''

ROUTES_FIXED = '''from db import get_user


def handle_profile(conn, request_id):
    """Profil isteğini işler."""
    if request_id is None:
        return None
    return get_user(conn, request_id)
'''

SETTINGS = llm.Settings(provider="Anthropic Claude", model="claude-haiku-5-5", api_key="GIZLI-CLAUDE-ANAHTARI")


def _entries(files_dict):
    return [_analyze_source(path, src.encode("utf-8"), None) for path, src in files_dict.items()]


class AnthropicProviderTests(unittest.TestCase):
    def test_list_models_and_complete_skip_thinking_blocks(self):
        calls = []

        def transport(url, headers, body):
            calls.append((url, headers, body))
            if body is None:
                return {"data": [{"id": "claude-sonnet-5-5"}, {"id": "claude-haiku-5-5"}]}
            return {"content": [{"type": "thinking", "thinking": "gizli"}, {"type": "text", "text": '{"ok": 1}'}]}

        models = llm.list_models(SETTINGS, transport=transport)
        self.assertEqual(models, ["claude-haiku-5-5", "claude-sonnet-5-5"])
        self.assertEqual(calls[0][1]["x-api-key"], "GIZLI-CLAUDE-ANAHTARI")
        self.assertEqual(calls[0][1]["anthropic-version"], llm.ANTHROPIC_VERSION)
        text = llm._complete(SETTINGS, "sys", "usr", transport=transport)
        self.assertEqual(text, '{"ok": 1}')
        self.assertEqual(calls[1][2]["system"], "sys")

    def test_complete_with_tools_runs_loop_and_caps_turns(self):
        turn = {"n": 0}

        def transport(url, headers, body):
            turn["n"] += 1
            if turn["n"] == 1:
                return {
                    "content": [{"type": "tool_use", "id": "tu_1", "name": "read_file", "input": {"path": "db.py"}}],
                    "usage": {"input_tokens": 100, "output_tokens": 20},
                }
            return {
                "content": [{"type": "text", "text": '{"ozet": "tamam"}'}],
                "usage": {"input_tokens": 150, "output_tokens": 30, "cache_read_input_tokens": 80},
            }

        seen = []
        out = llm.complete_with_tools(SETTINGS, ("sys", "usr"), project_agent.TOOLS,
                                      lambda name, args: seen.append((name, args)) or "1: ok",
                                      max_turns=4, transport=transport)
        self.assertEqual(seen, [("read_file", {"path": "db.py"})])
        self.assertEqual(out["turns"], 2)
        self.assertEqual(out["usage"]["cache_read_input_tokens"], 80)
        self.assertEqual(json.loads(out["text"]), {"ozet": "tamam"})

    def test_complete_with_tools_rejects_non_anthropic(self):
        with self.assertRaises(llm.LLMError):
            llm.complete_with_tools(llm.Settings(provider="Google Gemini", api_key="k"),
                                    ("s", "u"), [], lambda *_: "", transport=lambda *_: {})


class ProjectIndexTests(unittest.TestCase):
    def test_builds_dependency_graph_references_and_repo_map(self):
        files = _entries({"db.py": DB_PY, "routes.py": ROUTES_PY, "tests/test_routes.py": TEST_PY})
        index = project_index.build_project_index(files)
        self.assertEqual(index["edges"], [
            {"from": "routes.py", "to": "db.py", "symbols": ["get_user"]},
            {"from": "tests/test_routes.py", "to": "routes.py", "symbols": ["handle_profile"]},
        ])
        self.assertEqual(index["imported_by"]["db.py"], ["routes.py"])
        self.assertEqual(index["test_files"], ["tests/test_routes.py"])
        refs = project_index.find_references(index, "get_user")
        self.assertEqual(refs["definitions"][0]["path"], "db.py")
        self.assertEqual({r["path"] for r in refs["references"]}, {"routes.py"})
        repo_map = project_index.format_repo_map(index)
        self.assertIn("db.py", repo_map)
        self.assertIn("SEC104", repo_map)

    def test_resolves_relative_imports(self):
        files = _entries({"pkg/__init__.py": "", "pkg/helpers.py": "def f():\n    return 1\n",
                          "pkg/core.py": "from .helpers import f\nprint(f())\n"})
        index = project_index.build_project_index(files)
        self.assertEqual(index["imports"]["pkg/core.py"], ["pkg/helpers.py"])


class ProjectAgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(llm, "CACHE_DIR", Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)
        self.files = _entries({"db.py": DB_PY, "routes.py": ROUTES_PY, "tests/test_routes.py": TEST_PY})
        self.index = project_index.build_project_index(self.files)

    def _agent_transport(self, reply_payload):
        step = {"n": 0}

        def transport(url, headers, body):
            step["n"] += 1
            if step["n"] == 1:
                return {"content": [{"type": "tool_use", "id": "t1", "name": "read_file",
                                     "input": {"path": "db.py", "start_line": 1, "end_line": 10}},
                                    {"type": "tool_use", "id": "t2", "name": "find_references",
                                     "input": {"symbol": "get_user"}}]}
            return {"content": [{"type": "text", "text": json.dumps(reply_payload)}]}

        return transport

    def test_review_project_validates_cross_findings_and_caches(self):
        reply = {
            "ozet": "routes.py kullanıcının request_id değerini db.py içine iletiyor.",
            "dogrulama_kararlari": [
                {"path": "db.py", "rule": "SEC104", "line": 4, "karar": "onayla",
                 "gerekce": "Sorgu string birleştirme ile kurulmuş.", "neden": "SQLi", "duzeltme": "Parametre"},
                {"path": "db.py", "rule": "SEC104", "line": 4, "karar": "yanlis_pozitif", "gerekce": "Kısa"},
            ],
            "capraz_bulgular": [
                {"path": "routes.py", "line": 7, "alinti": "return get_user(conn, request_id)",
                 "ilgili_dosya": "db.py", "kategori": "Security", "onem": "high",
                 "baslik": "Çapraz SQL enjeksiyonu", "neden": "Doğrulanmamış girdi db.py'ye gidiyor.",
                 "duzeltme": "db.py'de parametreli sorgu kullanın."},
                {"path": "yok.py", "line": 1, "alinti": "uydurma", "kategori": "Security",
                 "onem": "high", "baslik": "Sahte", "neden": "n", "duzeltme": "d"},
            ],
            "yamalar": [
                {"path": "db.py", "kod": DB_FIXED, "degisiklikler": ["Parametreli sorgu"]},
                {"path": "routes.py", "kod": ROUTES_FIXED, "degisiklikler": ["is None ve docstring"]},
            ],
            "test_girdileri": [{"etiket": "yok", "module": "yok_mod", "function": "f", "args": [], "kwargs": {}}],
        }
        out = project_agent.review_project(self.files, SETTINGS, transport=self._agent_transport(reply))
        self.assertEqual(out["source"], "canlı")
        self.assertEqual(len(out["trace"]), 2)
        self.assertEqual(len(out["data"]["capraz_bulgular"]), 1)  # sahte dosya elendi
        self.assertEqual(out["data"]["reddedilen"]["capraz"], 1)
        self.assertEqual(out["data"]["reddedilen"]["test"], 1)
        # önbellek ve anahtar güvenliği
        for p in Path(self.tmp.name).glob("*.json"):
            self.assertNotIn("GIZLI-CLAUDE-ANAHTARI", p.read_text(encoding="utf-8"))
        cached = project_agent.review_project(self.files, SETTINGS, live=False, transport=lambda *_: {})
        self.assertEqual(cached["source"], "kayıtlı")

    def test_verify_project_patches_catches_cross_file_signature_break(self):
        broken_db = 'def get_user(conn, user_id, strict):\n    return conn.execute("SELECT 1").fetchone()\n'
        check = project_agent.verify_project_patches(self.index, [{"path": "db.py", "kod": broken_db, "degisiklikler": []}])
        self.assertFalse(check["verified"])
        self.assertTrue(check["broken_contracts"])

    def test_verify_project_patches_passes_clean_multi_file_fix(self):
        patches = [{"path": "db.py", "kod": DB_FIXED, "degisiklikler": []},
                   {"path": "routes.py", "kod": ROUTES_FIXED, "degisiklikler": []}]
        check = project_agent.verify_project_patches(self.index, patches)
        self.assertTrue(check["verified"], check)
        self.assertGreaterEqual(check["total_resolved"], 2)


class ProjectBenchmarkTests(unittest.TestCase):
    LOCAL = bench.BenchmarkOptions(repeats=3, mode="yerel")

    def test_runs_unittest_suite_and_collects_coverage(self):
        before = {"db.py": DB_PY, "routes.py": ROUTES_PY, "tests/test_routes.py": TEST_PY}
        after = {"db.py": DB_FIXED, "routes.py": ROUTES_FIXED, "tests/test_routes.py": TEST_PY}
        res = bench.benchmark_project(before, after, run_tests=True, options=self.LOCAL)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["has_tests"])
        self.assertEqual(res["tests_after"]["passed"], 1)
        self.assertIn("db.py", res["coverage"])
        self.assertGreater(res["coverage"]["db.py"], 0)

    def test_detects_regression_in_multi_file_tests(self):
        before = {"db.py": DB_PY, "routes.py": ROUTES_PY, "tests/test_routes.py": TEST_PY}
        broken_routes = 'from db import get_user\ndef handle_profile(conn, request_id):\n    return None\n'
        after = {"db.py": DB_FIXED, "routes.py": broken_routes, "tests/test_routes.py": TEST_PY}
        res = bench.benchmark_project(before, after, run_tests=True, options=self.LOCAL)
        self.assertFalse(res["ok"])
        self.assertTrue(res["behavior_changed"])

    def test_runs_multi_file_cases_without_test_files(self):
        before = {"helper.py": "def mul(x):\n    return x * 2\n",
                  "main.py": "from helper import mul\ndef calc(n):\n    r = []\n    for i in range(n):\n        r = r + [mul(i)]\n    return r\n"}
        after = {"helper.py": "def mul(x):\n    return x * 2\n",
                 "main.py": "from helper import mul\ndef calc(n):\n    return [mul(i) for i in range(n)]\n"}
        cases = [{"label": "orta", "module": "main", "function": "calc", "args": [50], "kwargs": {}}]
        res = bench.benchmark_project(before, after, cases=cases, run_tests=False, options=self.LOCAL)
        self.assertTrue(res["ok"], res)
        self.assertIn("median_ms", res["before"])
        self.assertEqual(project_agent.project_verdict({"verified": True, "checks": [{"gecti": True}],
                                                        "total_resolved": 1, "total_introduced": 0}, res)["decision"],
                         "kabul")

    def test_rejects_path_traversal(self):
        res = bench.benchmark_project({"../bad.py": "x = 1\n"}, {"../bad.py": "x = 1\n"}, options=self.LOCAL)
        self.assertFalse(res["ok"])
        self.assertIn("Güvensiz", res["error"])

    def test_app_smoke_loads_demo_project(self):
        from tests.test_app_smoke import FakeStreamlit, _run_app
        fake = FakeStreamlit(pressed={"Örnek projeyi aç"})
        fake.session_state["active_page"] = "proj_zip"  # the explorer panel lives on the project page
        _run_app(fake)
        self.assertEqual(fake.logged("error"), [])
        self.assertIn("proj_index", fake.session_state)
        self.assertEqual(fake.session_state["proj_index"]["test_files"], ["tests/test_routes.py"])


if __name__ == "__main__":
    unittest.main()