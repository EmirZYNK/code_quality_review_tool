"""İnsan/YZ MBPP çalışması (quality_studio/study.py) testleri.

Gerçek MBPP indirilmez ve gerçek model çağrılmaz: küçük, elle yazılmış görevler ve sahte bir
sağlayıcı (transport) kullanılır.
"""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from quality_studio import llm, study


def _task(i: int) -> dict:
    return {"task_id": 100 + i, "text": f"Write a function add_{i} that adds {i} to a number.",
            "test_list": [f"assert add_{i}(1) == {1 + i}", f"assert add_{i}(0) == {i}", f"assert add_{i}(-{i}) == 0"],
            "test_setup_code": "", "human_code": f"def add_{i}(x):\n  return x+{i}\n"}


def _ai_code(i: int) -> str:
    return (f'def add_{i}(input_number: int) -> int:\n'
            f'    """Return the given number increased by {i}."""\n'
            f'    # Compute the result\n'
            f'    result_value = input_number + {i}\n'
            f'    return result_value\n')


def _fake_provider(calls: list):
    def transport(url, headers, body):
        calls.append(body["model"])
        user = body["messages"][1]["content"]
        i = int(user.split("function add_")[1].split(" ")[0])
        return {"choices": [{"message": {"content": json.dumps({"code": _ai_code(i)})}}]}
    return transport


FAKE_KEY = "sahte-anahtar"  # cqs: ignore[SEC105] (gerçek anahtar değil; istek sahte sağlayıcıya gider)
SETTINGS = llm.Settings(provider="OpenAI uyumlu (özel adres)", model="okul-modeli", api_key=FAKE_KEY,
                        base_url="https://llm.okul.edu.tr/v1")


class ExtractAndPromptTests(unittest.TestCase):
    def test_extract_code_from_json_fence_and_raw(self):
        self.assertEqual(study.extract_code('{"code": "def f():\\n    return 1"}'), "def f():\n    return 1\n")
        fenced = "Açıklama\n```python\ndef g():\n    pass\n```\nson"
        self.assertEqual(study.extract_code(fenced), "def g():\n    pass\n")
        self.assertEqual(study.extract_code("def h(): return 2"), "def h(): return 2\n")

    def test_prompt_follows_mbpp_format_and_contains_tests(self):
        system, user = study.build_prompt(_task(3))
        self.assertIn("JSON", system)
        self.assertTrue(user.startswith("You are an expert Python programmer, and here is your task:"))
        self.assertIn("assert add_3(1) == 4", user)

    def test_select_tasks_is_reproducible_and_respects_split(self):
        rows = [{"task_id": i} for i in range(1, 975)]
        first = study.select_tasks(rows, 20, seed=7)
        self.assertEqual(first, study.select_tasks(rows, 20, seed=7))
        self.assertTrue(all(11 <= r["task_id"] <= 510 for r in first))
        self.assertEqual(len(study.select_tasks(rows, None, seed=0)), 500)
        self.assertEqual(len(study.select_tasks(rows, None, seed=0, split="all")), 964)

    def test_normalize_code_only_changes_line_endings(self):
        self.assertEqual(study.normalize_code("def f():\r\n\treturn 1\r\n"), "def f():\n\treturn 1\n")


class CustomEndpointTests(unittest.TestCase):
    def test_custom_base_url_is_used_and_validated(self):
        self.assertEqual(SETTINGS.spec()["base"], "https://llm.okul.edu.tr/v1")
        with self.assertRaises(llm.LLMError):
            llm.Settings(provider="OpenAI uyumlu (özel adres)", model="m", api_key=FAKE_KEY).spec()
        with self.assertRaises(llm.LLMError):
            llm.Settings(provider="OpenAI uyumlu (özel adres)", base_url="ftp://x").spec()
        self.assertEqual(llm.Settings(provider="OpenAI uyumlu (özel adres)",
                                      base_url="http://localhost:11434/v1").spec()["base"], "http://localhost:11434/v1")

    def test_request_goes_to_custom_address(self):
        seen = []
        llm._complete(SETTINGS, "s", "u", lambda url, headers, body: seen.append(url) or
                      {"choices": [{"message": {"content": "{}"}}]})
        self.assertEqual(seen, ["https://llm.okul.edu.tr/v1/chat/completions"])


class GenerateTests(unittest.TestCase):
    def setUp(self):
        """Her test kendi geçici veri klasörünü kullanır."""
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        """Geçici klasörü siler."""
        self.tmp.cleanup()

    def test_generate_resumes_and_records_model(self):
        calls: list = []
        tasks = [_task(i) for i in range(1, 6)]
        study.generate(SETTINGS, tasks[:2], data_dir=self.dir, delay=0, transport=_fake_provider(calls),
                       log=lambda *_: None)
        out = study.generate(SETTINGS, tasks, data_dir=self.dir, delay=0, transport=_fake_provider(calls),
                             log=lambda *_: None)
        rows = study.read_jsonl(out)
        self.assertEqual([r["task_id"] for r in rows], [101, 102, 103, 104, 105])
        self.assertEqual(len(calls), 5)  # ilk iki görev ikinci çalıştırmada tekrar istenmedi
        self.assertEqual({r["model"] for r in rows}, {"okul-modeli"})
        self.assertIn("result_value", rows[0]["code"])

    def test_temporary_errors_are_retried_without_switching_model(self):
        attempts = []

        def flaky(url, headers, body):
            attempts.append(body["model"])
            if len(attempts) < 3:
                raise llm.LLMError("yoğun", retryable=True)
            return {"choices": [{"message": {"content": json.dumps({"code": _ai_code(1)})}}]}

        waits = []
        study.generate(SETTINGS, [_task(1)], data_dir=self.dir, delay=0, transport=flaky, sleep=waits.append,
                       log=lambda *_: None)
        self.assertEqual(attempts, ["okul-modeli"] * 3)
        self.assertEqual(waits, [5, 10])

    def test_permanent_error_stops_with_task_number(self):
        def denied(url, headers, body):
            raise llm.LLMError("anahtar geçersiz", retryable=False)

        with self.assertRaisesRegex(study.StudyError, "Görev 101"):
            study.generate(SETTINGS, [_task(1)], data_dir=self.dir, delay=0, transport=denied, log=lambda *_: None)


class RunTestsTests(unittest.TestCase):
    def test_pass_fail_and_timeout(self):
        task = _task(2)
        self.assertEqual(study.run_tests(task["human_code"], task), (True, ""))
        passed, error = study.run_tests("def add_2(x):\n    return x\n", task)
        self.assertFalse(passed)
        self.assertIn("AssertionError", error)
        self.assertEqual(study.run_tests("while True:\n    pass\n", task, timeout=1), (False, "zaman aşımı"))


class StatisticsTests(unittest.TestCase):
    def test_holm_matches_hand_calculation(self):
        self.assertEqual(study.holm([0.01, 0.04, 0.03]), [0.03, 0.06, 0.06])

    def test_paired_test_direction_and_effect(self):
        human = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
        ai = [x + 3 for x in human]
        result = study.paired_test(human, ai)
        self.assertEqual(result["rank_biserial"], 1.0)
        self.assertEqual(result["ai_higher"], 12)
        self.assertLess(result["p_value"], 0.01)
        self.assertEqual(study.paired_test([1, 2, 3], [1, 2, 3])["p_value"], 1.0)

    def test_mcnemar_and_auc(self):
        result = study.mcnemar([False] * 10, [True] * 10)
        self.assertEqual((result["only_ai"], result["only_human"]), (10, 0))
        self.assertLess(result["p_value"], 0.01)
        self.assertEqual(study.roc_auc([1, 2, 3], [7, 8, 9]), 1.0)
        self.assertEqual(study.roc_auc([5, 5], [5, 5]), 0.5)


class EndToEndTests(unittest.TestCase):
    def test_prepare_generate_analyze_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            mbpp = [{"task_id": t["task_id"], "text": t["text"], "code": t["human_code"].replace("\n", "\r\n"),
                     "test_list": t["test_list"], "test_setup_code": ""} for t in (_task(i) for i in range(1, 16))]
            study.write_jsonl(data / "mbpp.jsonl", mbpp)
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(study.main(["--data-dir", str(data), "prepare", "--limit", "0"]), 0)
            tasks = study.load_tasks(data)
            self.assertEqual(len(tasks), 15)
            self.assertNotIn("\r", tasks[0]["human_code"])
            study.generate(SETTINGS, tasks, data_dir=data, delay=0, transport=_fake_provider([]), log=lambda *_: None)
            result = study.analyze_study(tasks, data, log=lambda *_: None)
            model = result["models"][0]
            self.assertEqual(model["label"], "OpenAI uyumlu (özel adres) / okul-modeli")
            self.assertEqual((model["pairs"], model["pass_rate_ai"], result["human_pass_rate"]), (15, 1.0, 1.0))
            metrics = {m["key"]: m for m in model["metrics"]}
            self.assertGreater(metrics["docstring_ratio"]["rank_biserial"], 0.9)  # YZ her çözümde docstring yazdı
            self.assertLess(metrics["docstring_ratio"]["p_holm"], 0.05)
            self.assertGreater(metrics["nonblank_lines"]["median_ai"], metrics["nonblank_lines"]["median_human"])
            self.assertTrue((data / "results.json").is_file())
            report = study.render_report(result)
            for heading in ("## Yöntem", "### Ölçütler", "### Sorun kategorileri", "## Geçerlilik tehditleri"):
                self.assertIn(heading, report)

    def test_generate_without_key_explains_how_to_set_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            study.write_jsonl(Path(tmp) / "tasks.jsonl", [_task(1)])
            err = io.StringIO()
            with contextlib.redirect_stderr(err), unittest.mock.patch.dict("os.environ", {}, clear=True):
                code = study.main(["--data-dir", tmp, "generate", "--provider", "Groq"])
            self.assertEqual(code, 2)
            self.assertIn("export GROQ_API_KEY", err.getvalue())


if __name__ == "__main__":
    unittest.main()
