"""Yapay Zekâ vs İnsan kod dedektörü ve ikili karşılaştırma testleri."""
import unittest
from pathlib import Path

from quality_studio.ai_detector import analyze_authorship, compare_codes, evaluate_authorship_dataset
from quality_studio.compare import load_dataset

HUMAN_CODE = '''def is_palindrome(s: str) -> bool:
    cleaned = ''.join(c.lower() for c in s if c.isalnum())
    return cleaned == cleaned[::-1]
'''

AI_CODE = '''def check_if_string_is_palindrome(input_string_value: str) -> bool:
    """Checks whether a given string is a palindrome.

    Args:
        input_string_value: Input string.

    Returns:
        True if palindrome.
    """
    try:
        # Initialize list
        normalized_list = []
        # Iterate characters
        for i in range(len(input_string_value)):
            ch = input_string_value[i]
            if ch.isalnum():
                normalized_list.append(ch.lower())
        if len(normalized_list) == 0:
            return True
        is_palindrome_result = normalized_list == normalized_list[::-1]
        return is_palindrome_result
    except Exception:
        return False
'''


class AiDetectorTests(unittest.TestCase):
    def test_separates_human_and_ai_code(self):
        human = analyze_authorship(HUMAN_CODE)
        ai = analyze_authorship(AI_CODE)
        self.assertTrue(human["valid"] and ai["valid"])
        self.assertLess(human["ai_score"], 40)
        self.assertGreaterEqual(ai["ai_score"], 75)
        self.assertEqual(human["verdict"], "human_likely")
        self.assertEqual(ai["verdict"], "ai_likely")

    def test_compare_codes_identifies_more_likely_ai(self):
        cmp = compare_codes(HUMAN_CODE, AI_CODE, "İnsan", "YZ")
        self.assertTrue(cmp["valid"])
        self.assertEqual(cmp["more_likely_ai"], "second")
        self.assertGreater(cmp["score_diff"], 40)
        self.assertTrue(cmp["feature_rows"])

    def test_invalid_syntax_handled_cleanly(self):
        self.assertFalse(analyze_authorship("def broken(:\n")["valid"])
        self.assertFalse(compare_codes("def broken(:\n", HUMAN_CODE)["valid"])

    def test_example_dataset_accuracy(self):
        csv_path = Path(__file__).resolve().parent.parent / "data" / "example_dataset.csv"
        samples = load_dataset(csv_path.read_bytes())
        report = evaluate_authorship_dataset(samples)
        self.assertGreater(report["separation"], 40)
        self.assertGreaterEqual(report["binary_metrics"]["accuracy"], 0.9)


if __name__ == "__main__":
    unittest.main()