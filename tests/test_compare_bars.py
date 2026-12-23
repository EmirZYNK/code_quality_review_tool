"""Labelled comparison bars on the İnsan vs YZ page: every metric shown with its meaning and both values."""
import unittest

from tests.test_app_smoke import FakeStreamlit, _run_app


class CompareBarsTests(unittest.TestCase):
    def test_pair_chart(self):
        fake = FakeStreamlit()
        fake.session_state["active_page"] = "proj_ai_cmp"
        _run_app(fake)
        html = " ".join(str(args[0]) for args in fake.logged("markdown"))
        self.assertIn("Hangi kod YZ&#x27;ye daha çok benziyor?", html)
        for metric in ("YZ olasılığı", "100 satırda YZ kalıbı (AIP)", "Ortalama ad uzunluğu", "Yorum satırı oranı"):
            self.assertIn(metric, html)
        self.assertIn("%60 ve üstü YZ üretimi", html)
        self.assertEqual(html.count('class="qs-cmpbar-row"'), 4)
        self.assertEqual(fake.logged("bar_chart"), [])


if __name__ == "__main__":
    unittest.main()
