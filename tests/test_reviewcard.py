"""İnceleme yorumu kartlarının HTML üretimi (Streamlit'siz)."""
import unittest

from quality_studio import reviewcard
from quality_studio.engine import analyze
from quality_studio.refactor import suggest

CODE = "def f(x):\n    if x == None:\n        return 1\n    return 2\n"


class ReviewCardTests(unittest.TestCase):
    def setUp(self):
        self.finding = next(f for f in analyze(CODE).issues if f["rule"] == "CQ104")

    def test_card_has_header_snippet_and_explanations(self):
        html = reviewcard.card(CODE, self.finding)
        self.assertIn("qs-rc-head", html)
        self.assertIn("Stil | Düşük", html)
        self.assertIn('<div class="ln hit"><span class="n">2</span>', html)  # bulgunun satırı vurgulu
        self.assertIn("Neden sorun?", html)
        self.assertIn("Nasıl düzeltilir?", html)

    def test_source_and_messages_are_escaped(self):
        code = "x = '<script>alert(1)</script>'\nif x == None:\n    pass\n"
        finding = next(f for f in analyze(code).issues if f["rule"] == "CQ104")
        html = reviewcard.card(code, dict(finding, message="<b>m</b>"))
        self.assertNotIn("<script>", html)
        self.assertNotIn("<b>m</b>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_matching_patch_is_shown_as_line_diff(self):
        patch = reviewcard.patch_for(self.finding, suggest(CODE))
        self.assertIsNotNone(patch)
        html = reviewcard.card(CODE, self.finding, patch=patch)
        self.assertIn('class="ln del"><span class="n">−</span>    if x == None:', html)
        self.assertIn('class="ln add"><span class="n">+</span>    if x is None:', html)

    def test_patch_for_other_line_is_ignored(self):
        self.assertIsNone(reviewcard.patch_for(dict(self.finding, line=99), suggest(CODE)))

    def test_eliminated_finding_is_dimmed_and_tagged(self):
        html = reviewcard.card(CODE, self.finding, verdict="yanlis_pozitif")
        self.assertIn('class="qs-rc dim"', html)
        self.assertIn("LLM eledi", html)

    def test_stats_count_severities(self):
        findings = [{"severity": "high"}, {"severity": "high"}, {"severity": "low"}]
        html = reviewcard.stats(findings, 72)
        self.assertIn(">72<small>", html)
        self.assertIn('<div class="qs-stat high"><div class="k">Yüksek</div><div class="v">2</div>', html)
        self.assertIn('<div class="qs-stat critical"><div class="k">Kritik</div><div class="v">0</div>', html)


if __name__ == "__main__":
    unittest.main()
