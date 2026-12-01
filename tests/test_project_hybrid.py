"""Çok dosyalı hibrit proje optimizasyonu testleri (ağ yok, sahte taşıma ile)."""
import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from quality_studio import llm, project_hybrid
from quality_studio.project_scan import scan_archive

SETTINGS = llm.Settings(provider="Anthropic Claude", model="claude-haiku-5-5", api_key="sk-ant-test")

LIB_BAD = "def calc(x):\n    return eval(x)\n"
LIB_GOOD = "import ast\n\ndef calc(x):\n    return ast.literal_eval(x)\n"
LIB_BROKEN_SIG = "import ast\n\ndef calc(x, extra):\n    return ast.literal_eval(x)\n"
MAIN_BAD = "from lib import calc\n\ndef run(v):\n    if v == None:\n        return None\n    return calc(v)\n"
MAIN_GOOD = "from lib import calc\n\ndef run(v):\n    if v is None:\n        return None\n    return calc(v)\n"


def _make_zip(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as arc:
        for name, content in files.items():
            arc.writestr(name, content)
    return buf.getvalue()


def _anthropic_resp(payload: dict) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(payload)}], "stop_reason": "end_turn"}


class ProjectHybridTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.object(llm, "CACHE_DIR", Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_select_targets_orders_leaf_before_caller_and_skips_clean(self):
        raw = _make_zip({"lib.py": LIB_BAD, "main.py": MAIN_BAD, "clean.py": 'def ok():\n    """Temiz."""\n    return 1\n'})
        files = scan_archive(raw)
        sources = {f["path"]: f["source"] for f in files}
        from quality_studio.project_graph import build_graph
        plan = project_hybrid.select_targets(files, build_graph(sources))
        self.assertEqual([t["path"] for t in plan["targets"]], ["lib.py", "main.py"])
        self.assertEqual(plan["skipped"][0]["path"], "clean.py")

    def test_optimize_project_preserves_contracts_and_packages_zip(self):
        raw_zip = _make_zip({"lib.py": LIB_BAD, "main.py": MAIN_BAD, "README.md": "hello"})
        calls = []

        def transport(url, headers, body):
            prompt = body["messages"][0]["content"]
            calls.append(prompt)
            if "KOD (lib.py)" in prompt:
                return _anthropic_resp({"aciklamalar": [], "kod": LIB_GOOD, "degisiklikler": ["ast.literal_eval"]})
            return _anthropic_resp({"aciklamalar": [], "kod": MAIN_GOOD, "degisiklikler": ["is None"]})

        sources = {"lib.py": LIB_BAD, "main.py": MAIN_BAD}
        outcome = project_hybrid.optimize_project(sources, ["lib.py", "main.py"], SETTINGS, transport=transport)
        self.assertEqual(outcome["summary"]["optimize_edildi"], 2)
        self.assertEqual(outcome["summary"]["broken_refs_after"], 0)
        self.assertGreater(outcome["summary"]["resolved"], 0)
        self.assertIn("main.py", calls[0])  # lib.py istemi bağımlı dosyayı görür

        out_zip = project_hybrid.build_optimized_zip(raw_zip, outcome["after_sources"])
        with zipfile.ZipFile(io.BytesIO(out_zip)) as arc:
            self.assertEqual(set(arc.namelist()), {"lib.py", "main.py", "README.md"})
            self.assertEqual(arc.read("README.md").decode("utf-8"), "hello")
            self.assertIn("ast.literal_eval", arc.read("lib.py").decode("utf-8"))

    def test_refine_fixes_contract_break_on_retry_or_rejects_and_keeps_original(self):
        attempts = {"n": 0}

        def refine_succeeds(url, headers, body):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return _anthropic_resp({"aciklamalar": [], "kod": LIB_BROKEN_SIG, "degisiklikler": ["extra"]})
            return _anthropic_resp({"aciklamalar": [], "kod": LIB_GOOD, "degisiklikler": ["imza korundu"]})

        sources = {"lib.py": LIB_BAD, "main.py": MAIN_BAD}
        ok = project_hybrid.optimize_project(sources, ["lib.py"], SETTINGS,
                                             options=project_hybrid.OptimizeOptions(refine_rounds=1),
                                             transport=refine_succeeds)
        self.assertEqual(ok["results"][0]["status"], "optimize_edildi")
        self.assertEqual(len(ok["results"][0]["refine_history"]), 1)
        self.assertTrue(ok["results"][0]["refine_history"][0]["gecti"])

        def always_breaks(url, headers, body):
            return _anthropic_resp({"aciklamalar": [], "kod": LIB_BROKEN_SIG, "degisiklikler": ["bozuk"]})

        bad = project_hybrid.optimize_project(sources, ["lib.py"], SETTINGS,
                                              options=project_hybrid.OptimizeOptions(refine_rounds=0),
                                              transport=always_breaks)
        self.assertEqual(bad["results"][0]["status"], "reddedildi")
        self.assertEqual(bad["after_sources"]["lib.py"], LIB_BAD)  # orijinal korundu

    def test_confirmed_finding_left_unfixed_triggers_refine_round(self):
        attempts = {"n": 0}
        only_doc = "def calc(x):\n    '''Hesapla.'''\n    return eval(x)\n"

        def transport(url, headers, body):
            attempts["n"] += 1
            if attempts["n"] == 1:
                return _anthropic_resp({
                    "aciklamalar": [{"rule": "SEC101", "line": 2, "karar": "onayla",
                                     "gerekce": "eval güvensiz.", "neden": "n", "duzeltme": "literal_eval"}],
                    "kod": only_doc, "degisiklikler": ["docstring"],
                })
            return _anthropic_resp({"aciklamalar": [], "kod": LIB_GOOD, "degisiklikler": ["ast.literal_eval"]})

        sources = {"lib.py": LIB_BAD, "main.py": MAIN_BAD}
        res = project_hybrid.optimize_project(sources, ["lib.py"], SETTINGS,
                                              options=project_hybrid.OptimizeOptions(refine_rounds=1),
                                              transport=transport)
        self.assertEqual(attempts["n"], 2)
        self.assertIn("ast.literal_eval", res["after_sources"]["lib.py"])

    def test_newly_added_docstrings_are_stripped_from_optimized_code(self):
        with_doc = (
            "import ast\n\n\n"
            "def calc(x):\n"
            "    \"\"\"Hesapla.\"\"\"\n"
            "    return ast.literal_eval(x)\n"
        )

        def transport(url, headers, body):
            return _anthropic_resp({"aciklamalar": [], "kod": with_doc, "degisiklikler": ["ast.literal_eval"]})

        res = project_hybrid.optimize_project({"lib.py": LIB_BAD}, ["lib.py"], SETTINGS, transport=transport)
        self.assertEqual(res["results"][0]["status"], "optimize_edildi")
        self.assertNotIn("Hesapla.", res["after_sources"]["lib.py"])
        self.assertIn("ast.literal_eval", res["after_sources"]["lib.py"])


if __name__ == "__main__":
    unittest.main()