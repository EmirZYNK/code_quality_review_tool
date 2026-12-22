import tempfile
import unittest
from pathlib import Path

from quality_studio import dataset_builder as db
from quality_studio.compare import (_matched_rank_biserial, load_dataset, load_tasks,
                                    paired_comparison)

CLEAN = "def f(x):\n    \"\"\"Doc.\"\"\"\n    total = 0\n    for v in x:\n        total += v\n    return total\n"
NOISY = ("def f(x):\n    \"\"\"Doc.\"\"\"\n    # set total\n    # loop over x\n    # add value\n    # return total\n"
         "    total = 0\n    for v in x:\n        total += v\n    result = total\n    return result\n")


def make(root: Path, label: str, name: str, code: str) -> None:
    folder = root / label
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(code, encoding="utf-8")


class BuilderTests(unittest.TestCase):
    def test_collect_parse_names_and_csv_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make(root, "human", "t01_sum__ceren.py", CLEAN)
            make(root, "ai", "t01_sum__claude.py", NOISY)
            make(root, "ai", "badname.py", NOISY)
            samples, problems = db.collect(root)
            self.assertEqual(len(samples), 2)
            self.assertEqual(len(problems), 1)
            out = root / "out.csv"
            db.write_csv(samples, out)
            loaded = load_dataset(out.read_bytes())
            self.assertEqual({label for label, _ in loaded}, {"human", "ai"})
            self.assertEqual(len(load_tasks(out.read_bytes())), 2)

    def test_validate_reports_problems(self):
        samples = [
            {"label": "human", "code": CLEAN, "task": "t1", "author": "a", "source": "human/t1__a.py"},
            {"label": "ai", "code": CLEAN.replace("Doc", "Other"), "task": "t1", "author": "m", "source": "ai/t1__m.py"},
            {"label": "ai", "code": "def broken(:\n", "task": "t2", "author": "m", "source": "ai/t2__m.py"},
            {"label": "ai", "code": CLEAN + "# comment only change\n", "task": "t3", "author": "m",
             "source": "ai/t3__m.py"},
        ]
        report = db.validate(samples)
        self.assertEqual(report["labels"], {"human": 1, "ai": 3})
        self.assertEqual(len(report["syntax_errors"]), 1)
        self.assertEqual(len(report["duplicates"]), 1)      # t3 equals t1-human after comment removal
        self.assertIn("t2", report["incomplete_tasks"])
        self.assertEqual(report["paired_tasks"], 1)

    def test_missing_folder(self):
        with self.assertRaises(ValueError):
            db.collect("/nonexistent/folder")

    def test_main_returns_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            make(root, "human", "t1__a.py", CLEAN)
            make(root, "ai", "t1__m.py", NOISY)
            self.assertEqual(db.main([str(root), "-o", str(root / "o.csv")]), 0)
            self.assertEqual(db.main([str(root / "none")]), 2)


class PairedTests(unittest.TestCase):
    def _rows(self, n):
        rows = []
        for i in range(n):
            rows.append(("human", CLEAN, f"t{i}"))
            rows.append(("ai", NOISY, f"t{i}"))
        return rows

    def test_consistent_difference_is_detected(self):
        result = paired_comparison(self._rows(8), "ai", "human")
        metric = result["ai_indicator_density"]
        self.assertTrue(metric["computable"])
        self.assertEqual(metric["tasks"], 8)
        self.assertEqual(metric["a_higher_in"], 8)
        self.assertEqual(metric["rank_biserial"], 1.0)
        self.assertLess(metric["p_value"], 0.05)

    def test_identical_groups_give_p_one(self):
        rows = [(label, CLEAN, f"t{i}") for i in range(7) for label in ("human", "ai")]
        metric = paired_comparison(rows, "ai", "human")["defect_density"]
        self.assertEqual(metric["p_value"], 1.0)
        self.assertEqual(metric["ties"], 7)

    def test_too_few_tasks_not_computable(self):
        result = paired_comparison(self._rows(3), "ai", "human")
        self.assertFalse(result["ai_indicator_density"]["computable"])

    def test_unpaired_tasks_and_syntax_errors_excluded(self):
        rows = self._rows(7) + [("ai", "def x(:\n", "t_only_ai"), ("human", CLEAN, "t_only_human")]
        result = paired_comparison(rows, "ai", "human")
        self.assertEqual(result["paired_tasks"], 7)
        self.assertEqual(result["syntax_errors"]["ai"], 1)

    def test_rank_biserial_bounds(self):
        self.assertEqual(_matched_rank_biserial([1, 2, 3]), 1.0)
        self.assertEqual(_matched_rank_biserial([-1, -2]), -1.0)
        self.assertEqual(_matched_rank_biserial([0, 0]), 0.0)

    def test_csv_without_task_column(self):
        self.assertEqual(load_tasks("label,code\na,x\n"), [])


if __name__ == "__main__":
    unittest.main()
