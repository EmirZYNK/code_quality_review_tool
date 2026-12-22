"""Tests for the home page pieces (quality_studio/landing.py)."""
from __future__ import annotations

import unittest

from quality_studio import landing
from quality_studio.rules import RULES


class LandingTests(unittest.TestCase):
    def test_hero_card_shows_a_real_finding_on_the_example(self):
        finding = landing.hero_finding()
        self.assertEqual(finding["rule"], "SEC104")  # SQL built by string concatenation
        html = landing.hero_visual(finding)
        for text in ("find_user.py", "Neden sorun?", "Nasıl düzeltilir?", "class=\"ln hit\""):
            self.assertIn(text, html)

    def test_numbers_are_computed_not_typed(self):
        numbers = dict((label, value) for value, label in landing.metrics())
        self.assertEqual(numbers["statik kural"], str(len(RULES)))
        self.assertTrue(numbers["kesinlik (precision)"].startswith("%"))

    def test_issue_classes_cover_every_rule_category(self):
        covered = {c for _, cats, _ in landing.ISSUE_CLASSES for c in cats}
        self.assertEqual({m.category for m in RULES.values()} - {"Syntax"}, covered)

    def test_no_markdown_headings_and_text_is_escaped(self):
        html = landing.hero_text() + landing.steps() + landing.issue_classes() + landing.closing()
        self.assertNotRegex(html, r"<h[1-6][ >]")  # Streamlit would add anchor links to them
        finding = dict(landing.hero_finding(), message="<script>x</script>")
        self.assertNotIn("<script>", landing.hero_visual(finding))



class IssueClassRuleTests(unittest.TestCase):
    def test_card_counts_match_the_rules_listed_under_them(self):
        for index in range(len(landing.ISSUE_CLASSES)):
            rules = landing.class_rules(index)
            self.assertIn(f"{len(rules)} kural", landing.class_card(index))
            panel = landing.class_panel(index)
            for meta in rules:
                self.assertIn(meta.id, panel)

    def test_ai_pattern_panel_says_it_does_not_lower_the_score(self):
        index = next(i for i, (_, cats, _) in enumerate(landing.ISSUE_CLASSES) if "AI Pattern" in cats)
        self.assertIn("skorunu düşürmez", landing.class_panel(index))


class HomePageInAppTests(unittest.TestCase):
    def test_app_opens_on_the_home_page(self):
        from tests.test_app_smoke import FakeStreamlit, _run_app
        fake = FakeStreamlit()
        _run_app(fake)
        html = "".join(str(args[0]) for args in fake.logged("markdown"))
        self.assertIn("zahmetsiz", html)
        self.assertIn("Kural değerlendirme setinde ölçülen sonuçlar", html)

    def test_issue_class_card_opens_its_rules(self):
        from tests.test_app_smoke import FakeStreamlit, _run_app
        security = next(i for i, (_, cats, _) in enumerate(landing.ISSUE_CLASSES) if "Security" in cats)
        fake = FakeStreamlit(pressed={f"{len(landing.class_rules(security))} kuralı gör"})
        _run_app(fake)
        self.assertEqual(fake.session_state["lp_open_class"], security)
        # Streamlit draws the page again after a click; the fake does not, so draw it once more.
        fake = FakeStreamlit()
        fake.session_state["lp_open_class"] = security
        _run_app(fake)
        html = "".join(str(args[0]) for args in fake.logged("markdown"))
        self.assertIn("SEC101", html)
        self.assertIn("Nasıl düzelir?", html)

    def test_hero_buttons_open_the_review_pages(self):
        from tests.test_app_smoke import FakeStreamlit, _run_app
        for label, page in (("Tek dosya incele", "hybrid"), ("Proje (ZIP) incele", "proj_zip")):
            with self.subTest(label=label):
                fake = FakeStreamlit(pressed={label})
                _run_app(fake)
                self.assertEqual(fake.session_state["active_page"], page)


if __name__ == "__main__":
    unittest.main()
