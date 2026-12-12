"""Git geçmişi kalite zaman çizelgesi (quality_studio/history.py) testleri.

Her test geçici bir Git deposu kurar, birkaç commit atar ve zaman çizelgesinin
eklenen / düzelen bulguları doğru eşleştirdiğini denetler.
"""
from __future__ import annotations

import contextlib
import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from quality_studio import history

CLEAN = "def add(a, b):\n    \"\"\"İki sayıyı toplar.\"\"\"\n    return a + b\n"
WITH_EVAL = CLEAN + "\n\ndef run(text):\n    \"\"\"Metni çalıştırır.\"\"\"\n    return eval(text)\n"
SHIFTED = "import math\n\n\n" + WITH_EVAL  # aynı eval satırı, 3 satır aşağıda
FIXED = CLEAN + "\n\ndef run(text):\n    \"\"\"Metni çalıştırır.\"\"\"\n    return int(text)\n"


@unittest.skipUnless(shutil.which("git"), "git kurulu değil")
class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = Path(self.tmp.name)
        self._git("init", "-q", "-b", "main")
        self._git("config", "user.name", "Test Kişi")
        self._git("config", "user.email", "test@example.com")

    def tearDown(self):
        self.tmp.cleanup()

    def _git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def _commit(self, files: dict[str, str], message: str):
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self._git("add", "-A")
        self._git("commit", "-q", "-m", message)

    def _timeline(self, **kwargs):
        return history.build_timeline(self.repo, **kwargs)["commits"]

    def test_introduced_and_fixed_are_tracked_per_commit(self):
        self._commit({"app.py": CLEAN}, "ilk")
        self._commit({"app.py": WITH_EVAL}, "eval eklendi")
        self._commit({"app.py": FIXED}, "eval kaldırıldı")
        first, second, third = self._timeline()
        self.assertTrue(first["baseline"])
        self.assertEqual([f["rule"] for f in second["introduced"]], ["SEC101"])
        self.assertEqual(second["fixed"], [])
        self.assertLess(second["score"], first["score"])
        self.assertEqual([f["rule"] for f in third["fixed"]], ["SEC101"])
        self.assertEqual(third["introduced"], [])
        self.assertEqual(third["subject"], "eval kaldırıldı")

    def test_shifted_lines_are_not_counted_as_new_findings(self):
        self._commit({"app.py": WITH_EVAL}, "ilk")
        self._commit({"app.py": SHIFTED}, "üste import eklendi")
        _, second = self._timeline()
        self.assertNotIn("SEC101", [f["rule"] for f in second["introduced"]])
        self.assertNotIn("SEC101", [f["rule"] for f in second["fixed"]])

    def test_unchanged_files_are_analyzed_once(self):
        self._commit({"a.py": CLEAN, "b.py": WITH_EVAL}, "ilk")
        self._commit({"README.md": "# belge\n"}, "yalnızca belge")
        self._commit({"a.py": FIXED}, "a değişti")
        points = self._timeline()
        self.assertEqual([p["analyzed_new_files"] for p in points], [2, 0, 1])

    def test_exclude_and_non_python_files(self):
        self._commit({"src/app.py": CLEAN, "examples/bad.py": WITH_EVAL, "notes.txt": "eval(x)"}, "ilk")
        point = self._timeline(exclude=history.parse_exclude("examples/"))[0]
        self.assertEqual(point["files"], 1)
        self.assertEqual(point["severity"]["high"], 0)

    def test_summaries_and_csv_rows(self):
        self._commit({"app.py": CLEAN}, "ilk")
        self._commit({"app.py": WITH_EVAL}, "eval eklendi")
        result = history.build_timeline(self.repo)
        self.assertEqual(result["authors"][0]["author"], "Test Kişi")
        self.assertEqual(result["authors"][0]["introduced"], 1)
        self.assertEqual(result["hotspots"][0]["subject"], "eval eklendi")
        trend = history.trend(result["commits"])
        self.assertEqual(trend["introduced_total"], 1)
        rows = history.csv_rows(result["commits"])
        self.assertEqual(rows[1]["introduced"], 1)
        self.assertEqual(set(rows[0]), set(history.CSV_FIELDS))
        self.assertIsNotNone(result["commits"][0]["ai_score"])

    def test_max_commits_keeps_the_latest(self):
        for i in range(4):
            self._commit({"app.py": CLEAN + f"\nVALUE = {i}\n"}, f"c{i}")
        points = self._timeline(max_commits=2)
        self.assertEqual([p["subject"] for p in points], ["c2", "c3"])

    def test_cli_writes_csv_and_json(self):
        self._commit({"app.py": CLEAN}, "ilk")
        out = self.repo / "out"
        out.mkdir()
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            code = history.main([str(self.repo), "--commits", "5", "--csv", str(out / "g.csv"),
                                 "--json", str(out / "g.json")])
        self.assertIn("Skor 100 → 100", printed.getvalue())
        self.assertEqual(code, 0)
        self.assertIn("short,date,author", (out / "g.csv").read_text(encoding="utf-8"))
        self.assertTrue((out / "g.json").read_text(encoding="utf-8").startswith("{"))


class HistoryInputTests(unittest.TestCase):
    def test_not_a_repository_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(history.HistoryError):
                history.build_timeline(tmp)

    def test_only_https_urls_are_accepted(self):
        for url in ("file:///etc", "/home/user/repo", "ssh://git@github.com/a/b", "--upload-pack=x",
                    "https://github.com/a/b; rm -rf /", "http://github.com/a/b"):
            with self.subTest(url=url), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaises(history.HistoryError):
                    history.clone(url, tmp)

    def test_parse_exclude(self):
        self.assertEqual(history.parse_exclude("examples/, tests  docs/"), ("examples", "tests", "docs"))
        self.assertEqual(history.parse_exclude(""), ())


if __name__ == "__main__":
    unittest.main()
