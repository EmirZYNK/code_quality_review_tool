"""Every code view names the same code font, and the iframes can load it."""
import unittest

from quality_studio import codefont
from quality_studio.codeview import render_code
from quality_studio.diffview import render_side_by_side
from quality_studio.report import to_html
from quality_studio.engine import analyze


class CodeFontTests(unittest.TestCase):
    def test_stack_order(self):
        self.assertTrue(codefont.STACK.startswith('"Source Code Pro"'))
        self.assertTrue(codefont.STACK.endswith("monospace"))

    def test_iframe_views(self):
        for html in (render_code("x = 1\n", []), render_side_by_side("x = 1\n", "x = 2\n", [], [])):
            self.assertIn(codefont.STACK, html)
            self.assertIn(codefont.font_face(), html)
            self.assertNotIn("ui-monospace", html)

    def test_font_face_url(self):
        face = codefont.font_face()
        if not face:
            self.skipTest("Streamlit is not installed")
        self.assertIn('font-family:"Source Code Pro"', face)
        self.assertIn('url("static/media/SourceCode', face)

    def test_report_font(self):
        self.assertIn(codefont.STACK, to_html(("x = 1\n", analyze("x = 1\n"))))


if __name__ == "__main__":
    unittest.main()
