"""Regression tests for the redundant-code rules (RED001-RED006).

The ground-truth set (quality_studio/ground_truth.py) only checks WHICH rules fire on a
snippet. These tests also check HOW MANY times and on WHICH line, which the set cannot see.
"""
from __future__ import annotations

import unittest

from quality_studio.engine import analyze


def red_findings(code: str) -> list[tuple[str, int]]:
    """(rule, line) pairs of the redundancy findings, sorted."""
    return sorted((f.rule, f.line) for f in analyze(code).findings if f.rule.startswith("RED"))


class MatchStatementTests(unittest.TestCase):
    def test_findings_inside_match_cases_are_reported_once(self):
        code = (
            "def _f(command):\n"
            "    match command:\n"
            "        case 'stop':\n"
            "            return 0\n"
            "            print('never')\n"
            "        case _:\n"
            "            print(command)\n"
            "            pass\n"
        )
        self.assertEqual(red_findings(code), [("RED005", 5), ("RED006", 8)])


if __name__ == "__main__":
    unittest.main()
