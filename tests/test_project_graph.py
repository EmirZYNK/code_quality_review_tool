"""Proje bağımlılık haritası, sözleşme çıkarımı ve çapraz referans testleri."""
import unittest

from quality_studio.project_graph import build_graph, compare_contracts, context_for_file, format_sig, verify_project_change


class ProjectGraphTests(unittest.TestCase):
    def test_resolves_imports_contracts_and_bottom_up_order(self):
        sources = {
            "pkg/__init__.py": "",
            "pkg/utils.py": "def calc(a: int, b: int = 1) -> int:\n    return a + b\n",
            "pkg/service.py": "from .utils import calc\n\nclass Runner:\n    def run(self, x):\n        return calc(x, 2)\n",
            "main.py": "from pkg.service import Runner\n\ndef entry():\n    return Runner().run(5)\n",
        }
        graph = build_graph(sources)
        self.assertEqual(graph["broken_refs"], [])
        self.assertEqual(graph["cycles"], [])
        order = graph["order"]
        self.assertLess(order.index("pkg/utils.py"), order.index("pkg/service.py"))
        self.assertLess(order.index("pkg/service.py"), order.index("main.py"))
        sig = graph["contracts"]["pkg/utils.py"]["functions"]["calc"]
        self.assertEqual(format_sig("calc", sig), "def calc(a, b=...) -> int")

    def test_detects_broken_import_and_signature_mismatches(self):
        sources = {
            "lib.py": "def greet(name, greeting='hi', *, loud=False):\n    return name\n",
            "app.py": (
                "from lib import greet, missing_fn\n"
                "greet()\n"
                "greet('a', 'b', 'c')\n"
                "greet('a', unknown=True)\n"
            ),
        }
        graph = build_graph(sources)
        reasons = [r["reason"] for r in graph["broken_refs"]]
        self.assertTrue(any("missing_fn" in r for r in reasons))
        self.assertTrue(any("zorunlu argüman 'name' eksik" in r for r in reasons))
        self.assertTrue(any("en fazla 2 konumsal argüman" in r for r in reasons))
        self.assertTrue(any("beklenmeyen isimli argüman 'unknown'" in r for r in reasons))

    def test_detects_circular_dependencies_and_submodule_from_import(self):
        sources = {
            "pkg/__init__.py": "",
            "pkg/a.py": "from pkg import b\n",
            "pkg/b.py": "from . import a\n",
        }
        graph = build_graph(sources)
        self.assertEqual(graph["broken_refs"], [])  # pkg.b ve pkg.a alt modül olarak tanınır
        self.assertEqual(len(graph["cycles"]), 1)
        self.assertEqual(graph["cycles"][0][0], graph["cycles"][0][-1])

    def test_src_layout_relative_ascend_and_context_summary(self):
        sources = {
            "src/core/db.py": "def fetch(uid):\n    return uid\n",
            "src/core/sub/handler.py": "from ..db import fetch\n\ndef handle(uid):\n    return fetch(uid)\n",
        }
        graph = build_graph(sources)
        self.assertEqual(graph["dependencies"]["src/core/sub/handler.py"], ["src/core/db.py"])
        ctx_db = context_for_file(graph, "src/core/db.py")
        self.assertIn("src/core/sub/handler.py", ctx_db)
        self.assertIn("fetch", ctx_db)
        ctx_handler = context_for_file(graph, "src/core/sub/handler.py")
        self.assertIn("def fetch(uid)", ctx_handler)

    def test_syntax_error_in_one_file_does_not_crash_graph(self):
        graph = build_graph({"ok.py": "x = 1\n", "bad.py": "def (\n"})
        self.assertEqual(graph["parse_errors"], ["bad.py"])
        self.assertEqual(graph["files"], ["ok.py"])

    def test_compare_contracts_allows_compatible_defaults_and_catches_breaks(self):
        before = (
            "__all__ = ['calc', 'Manager']\n"
            "def calc(a, b=1):\n    return a + b\n"
            "class Manager:\n    def save(self, item):\n        return item\n"
        )
        ok_after = (
            "__all__ = ['calc', 'Manager']\n"
            "def calc(a, b=1, c=0):\n    return a + b + c\n"
            "class Manager:\n    def save(self, item, force=False):\n        return item\n"
        )
        self.assertEqual(compare_contracts(before, ok_after), [])

        bad_after = (
            "__all__ = ['Manager']\n"
            "async def calc(x, b=1, req=2):\n    return x\n"
            "class Manager:\n    pass\n"
        )
        issues = compare_contracts(before, bad_after)
        self.assertTrue(any("türü değişti" in i for i in issues))
        self.assertTrue(any("Sınıf metodu silindi: 'Manager.save'" in i for i in issues))
        self.assertTrue(any("__all__" in i for i in issues))

    def test_verify_project_change_passes_valid_and_rejects_broken_cross_file_ref(self):
        sources = {
            "lib.py": "TIMEOUT = 5\n\ndef fetch(uid):\n    return eval(uid)\n",
            "main.py": "from lib import TIMEOUT, fetch\n\ndef run(u):\n    return fetch(u), TIMEOUT\n",
            "unrelated.py": "from nope import ghost\n",
        }
        good_lib = "import ast\n\nTIMEOUT = 5\n\ndef fetch(uid):\n    return ast.literal_eval(uid)\n"
        ok = verify_project_change(sources, "lib.py", good_lib)
        self.assertTrue(ok["verified"], ok["checks"])
        self.assertEqual(ok["new_broken_refs"], [])

        dropped_const = "import ast\n\ndef fetch(uid):\n    return ast.literal_eval(uid)\n"
        bad_ref = verify_project_change(sources, "lib.py", dropped_const)
        self.assertFalse(bad_ref["verified"])
        self.assertEqual(bad_ref["new_broken_refs"][0]["symbol"], "TIMEOUT")

        added_cycle = "import ast\nimport main\n\nTIMEOUT = 5\n\ndef fetch(uid):\n    return ast.literal_eval(uid)\n"
        bad_cycle = verify_project_change(sources, "lib.py", added_cycle)
        self.assertFalse(bad_cycle["verified"])
        self.assertTrue(bad_cycle["new_cycles"])

    def test_single_wrapper_folder_from_os_zip_resolves_dependencies(self):
        sources = {
            "Deneme/utils.py": "def double(x):\n    return x * 2\n",
            "Deneme/service.py": "from utils import double\n\ndef run(x):\n    return double(x)\n",
        }
        graph = build_graph(sources)
        self.assertEqual(graph["dependencies"]["Deneme/service.py"], ["Deneme/utils.py"])
        self.assertLess(graph["order"].index("Deneme/utils.py"), graph["order"].index("Deneme/service.py"))


if __name__ == "__main__":
    unittest.main()