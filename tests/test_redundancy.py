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



class UnreachableCodeTests(unittest.TestCase):
    def test_code_after_if_else_where_every_branch_returns(self):
        code = "def _f(x):\n    if x:\n        return 1\n    else:\n        return 2\n    print('dead')\n"
        self.assertEqual(red_findings(code), [("RED005", 6)])
        self.assertIn("if/else", next(f.message for f in analyze(code).findings if f.rule == "RED005"))

    def test_elif_chain_and_mixed_exits(self):
        code = (
            "def _f(items):\n"
            "    for x in items:\n"
            "        if x > 0:\n"
            "            break\n"
            "        elif x < 0:\n"
            "            raise ValueError(x)\n"
            "        else:\n"
            "            continue\n"
            "        print('dead')\n"
        )
        self.assertEqual(red_findings(code), [("RED005", 9)])

    def test_if_without_else_or_with_a_falling_branch_is_reachable(self):
        no_else = "def _f(x):\n    if x:\n        return 1\n    print('reachable')\n"
        one_branch_falls = ("def _f(x):\n    if x:\n        return 1\n    else:\n        print(x)\n"
                            "    print('reachable')\n")
        elif_without_else = ("def _f(x):\n    if x > 0:\n        return 1\n    elif x < 0:\n        return -1\n"
                             "    print('reachable')\n")
        for code in (no_else, one_branch_falls, elif_without_else):
            with self.subTest(code=code):
                self.assertEqual(red_findings(code), [])



class RedundantPlaceholderTests(unittest.TestCase):
    def test_ellipsis_next_to_other_statements_is_redundant(self):
        code = "def _f():\n    print(1)\n    ...\n"
        self.assertEqual(red_findings(code), [("RED006", 3)])

    def test_ellipsis_after_docstring_is_redundant_like_pass(self):
        code = "class _Base:\n    def run(self):\n        \"\"\"Subclasses implement this.\"\"\"\n        ...\n"
        self.assertEqual(red_findings(code), [("RED006", 4)])

    def test_lone_placeholders_and_ellipsis_values_are_fine(self):
        for code in ("def _f():\n    ...\n", "def _f():\n    pass\n",
                     "def _f(x):\n    print(x)\n    return ...\n", "_DEFAULT = ...\nprint(_DEFAULT)\n"):
            with self.subTest(code=code):
                self.assertEqual(red_findings(code), [])



_TOTAL = (
    "def {name}({arg}):\n"
    "    {acc} = 0\n"
    "    for {item} in {arg}:\n"
    "        if {item} > 0:\n"
    "            {acc} += {item} * 2\n"
    "    return {acc}\n\n"
)


class DuplicateFunctionTests(unittest.TestCase):
    def test_renamed_copy_is_reported_with_its_own_message(self):
        code = (_TOTAL.format(name="_a", arg="items", acc="total", item="i")
                + _TOTAL.format(name="_b", arg="values", acc="acc", item="v"))
        findings = [f for f in analyze(code).findings if f.rule == "RED004"]
        self.assertEqual([f.line for f in findings], [8])
        self.assertIn("yalnızca değişken adları farklı", findings[0].message)

    def test_exact_copy_keeps_the_original_message(self):
        code = _TOTAL.format(name="_a", arg="items", acc="t", item="i") * 1 + \
            _TOTAL.format(name="_b", arg="items", acc="t", item="i")
        message = next(f.message for f in analyze(code).findings if f.rule == "RED004")
        self.assertIn("gövdesi", message)

    def test_same_shape_calling_different_helpers_is_not_a_duplicate(self):
        template = ("def {name}(rows):\n    out = []\n    for row in rows:\n        if row:\n"
                    "            out.append({helper}(row) * 2)\n    return out\n\n")
        code = template.format(name="_a", helper="parse") + template.format(name="_b", helper="validate")
        self.assertNotIn("RED004", [rule for rule, _ in red_findings(code)])

    def test_swapped_roles_of_variables_are_not_a_duplicate(self):
        first = "def _a(x, y):\n    for i in range(10):\n        if i > x:\n            y += i * 2\n    return x - y\n\n"
        second = "def _b(x, y):\n    for i in range(10):\n        if i > y:\n            x += i * 2\n    return x - y\n\n"
        self.assertNotIn("RED004", [rule for rule, _ in red_findings(first + second)])


if __name__ == "__main__":
    unittest.main()
