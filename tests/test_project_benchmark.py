"""Proje düzeyi dinamik doğrulama ve sınıf metodu benchmark testleri."""
import io
import unittest
import zipfile

from quality_studio import benchmark as bench
from quality_studio import hybrid, project_benchmark

LOCAL = bench.BenchmarkOptions(repeats=3, mode="yerel")

LIB_OK = "def double(x):\n    return x * 2\n"
LIB_BAD = "def double(x):\n    return x * 3\n"
MAIN_PY = "from lib import double\n\ndef compute(n):\n    return double(n) + 1\n"
TEST_PY = (
    "import unittest\n"
    "from main import compute\n\n"
    "class ComputeTests(unittest.TestCase):\n"
    "    def test_compute(self):\n"
    "        self.assertEqual(compute(4), 9)\n"
)
TEST_WITH_DATA = (
    "import pathlib, unittest\n"
    "from main import compute\n\n"
    "class DataTests(unittest.TestCase):\n"
    "    def test_reads_fixture(self):\n"
    "        val = int(pathlib.Path('data.txt').read_text().strip())\n"
    "        self.assertEqual(compute(val), 9)\n"
)


def _zip(entries: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as arc:
        for k, v in entries.items():
            arc.writestr(k, v)
    return buf.getvalue()


class ProjectBenchmarkTests(unittest.TestCase):
    def test_project_without_tests_reports_unmeasurable(self):
        res = project_benchmark.benchmark_project_tests({"a.py": LIB_OK}, {"a.py": LIB_OK}, options=LOCAL)
        self.assertFalse(res["ok"])
        self.assertFalse(res["measurable"])
        self.assertIn("test dosyası", res["reason"])

    def test_equivalent_multi_file_project_passes_tests_without_init_in_tests_dir(self):
        before = {"lib.py": LIB_OK, "main.py": MAIN_PY, "tests/test_main.py": TEST_PY}
        after = {"lib.py": "def double(x):\n    return x + x\n", "main.py": MAIN_PY, "tests/test_main.py": TEST_PY}
        res = project_benchmark.benchmark_project_tests(before, after, options=LOCAL)
        self.assertTrue(res["ok"], res)
        self.assertFalse(res["regression"])
        self.assertEqual((res["before"]["tests_run"], res["after"]["tests_run"]), (1, 1))

    def test_regression_in_optimized_project_is_caught(self):
        before = {"lib.py": LIB_OK, "main.py": MAIN_PY, "tests/test_main.py": TEST_PY}
        after = {"lib.py": LIB_BAD, "main.py": MAIN_PY, "tests/test_main.py": TEST_PY}
        res = project_benchmark.benchmark_project_tests(before, after, options=LOCAL)
        self.assertFalse(res["ok"])
        self.assertTrue(res["regression"])
        self.assertIn("kırdı", res["verdict"])

    def test_non_python_zip_fixtures_are_preserved_for_tests(self):
        raw = _zip({"lib.py": LIB_OK, "main.py": MAIN_PY, "tests/test_data.py": TEST_WITH_DATA, "data.txt": "4\n"})
        before = {"lib.py": LIB_OK, "main.py": MAIN_PY, "tests/test_data.py": TEST_WITH_DATA}
        res = project_benchmark.benchmark_project_tests(before, before, original_zip=raw, options=LOCAL)
        self.assertTrue(res["ok"], res)

    def test_docker_command_has_isolation_and_no_bytecode_flag(self):
        cmd = project_benchmark._docker_test_cmd(bench.Path("/tmp/x"), "name", "before")
        self.assertIn("--read-only", cmd)
        self.assertIn("--network", cmd)
        self.assertIn("-B", cmd)

    def test_wrapper_folder_project_tests_run_cleanly(self):
        before = {"Deneme/lib.py": LIB_OK, "Deneme/main.py": MAIN_PY, "Deneme/test_app.py": TEST_PY}
        after = {"Deneme/lib.py": "def double(x):\n    return x + x\n",
                 "Deneme/main.py": MAIN_PY, "Deneme/test_app.py": TEST_PY}
        res = project_benchmark.benchmark_project_tests(before, after, options=LOCAL)
        self.assertTrue(res["ok"], res)


class ClassMethodBenchmarkTests(unittest.TestCase):
    BEFORE = (
        "class UserManager:\n"
        "    def process(self, items):\n"
        "        out = []\n"
        "        for x in items:\n"
        "            out = out + [x * 2]\n"
        "        return out\n"
    )
    AFTER = (
        "class UserManager:\n"
        "    def process(self, items):\n"
        "        return [x * 2 for x in items]\n"
    )

    def test_callable_targets_finds_class_methods(self):
        self.assertEqual(hybrid.callable_targets(self.BEFORE), ["UserManager.process"])
        self.assertIsNone(hybrid.measurability(self.BEFORE, self.AFTER)["reason"])

    def test_class_method_benchmark_measures_and_rejects_diff(self):
        ok = bench.benchmark(self.BEFORE, self.AFTER, "UserManager.process", [[1, 2, 3]], {}, LOCAL)
        self.assertTrue(ok["ok"], ok)
        bad = bench.benchmark(self.BEFORE, "class UserManager:\n    def process(self, items):\n        return []\n",
                              "UserManager.process", [[1, 2, 3]], {}, LOCAL)
        self.assertFalse(bad["ok"])


if __name__ == "__main__":
    unittest.main()