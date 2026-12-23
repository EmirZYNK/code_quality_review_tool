"""Category bars on the Statik katman page: counts, shares, severity split and the rules behind each bar."""
import unittest

from quality_studio.astview import category_breakdown
from quality_studio.engine import analyze

CODE = '''import os


def find_user(user_id):
    query = "SELECT * FROM users WHERE id = " + user_id
    return db.execute(query)


def process(value):
    try:
        if value == None:
            return eval("1+2")
    except:
        pass
'''


class CategoryBreakdownTests(unittest.TestCase):
    def setUp(self):
        self.findings = analyze(CODE).issues
        self.rows = category_breakdown(self.findings)

    def test_counts_add_up(self):
        self.assertEqual(sum(r["count"] for r in self.rows), len(self.findings))
        for row in self.rows:
            self.assertEqual(sum(row["severities"].values()), row["count"])
            self.assertEqual(sum(len(lines) for lines in row["rules"].values()), row["count"])

    def test_order(self):
        self.assertEqual(self.rows[0]["category"], "Güvenlik")
        worst = [r["worst"] for r in self.rows]
        self.assertEqual(worst, sorted(worst, reverse=True))

    def test_rule_lines(self):
        security = self.rows[0]["rules"]
        self.assertIn("SEC101", security)
        self.assertIn(12, security["SEC101"])

    def test_empty(self):
        self.assertEqual(category_breakdown([]), [])


if __name__ == "__main__":
    unittest.main()
