"""Arayüz duman testi: gerçek Streamlit olmadan, sahte bir `streamlit` modülüyle app.py'yi çalıştırır.

Amaç üst menüdeki sayfaların (İnceleme, Proje, İnsan vs YZ, Kural değerlendirmesi, Nasıl çalışır) istisna
fırlatmadan çizildiğini doğrulamaktır; görsel doğruluğu ya da gerçek Streamlit davranışını kanıtlamaz.
Hangi sayfanın çalışacağı FakeStreamlit(page=...) ile seçilir (varsayılan: İnceleme).
"""
import runpy
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent


_WIDGETS = {"button", "toggle", "checkbox", "text_area", "text_input", "multiselect", "selectbox", "slider",
            "file_uploader"}


class _Stub:
    """Sütun/sekme yer tutucusu: `with` ile kullanılır, girdi bileşenlerini sahte modüle yönlendirir."""

    def __init__(self, owner=None):
        self.owner = owner

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def __getattr__(self, name):
        if name in _WIDGETS and self.owner is not None:
            return getattr(self.owner, name)
        return lambda *args, **kwargs: None


class _Page:
    def __init__(self, func, title=None, url_path=None, default=False, **kwargs):
        self.func, self.title, self.url_path, self.default = func, title, url_path, default


class _Navigation:
    def __init__(self, owner, pages):
        self.owner, self.pages = owner, pages

    def run(self):
        wanted = self.owner.page
        page = next((p for p in self.pages if p.url_path == wanted), None)
        page = page or next(p for p in self.pages if p.default)
        self.owner.ran_pages.append(page.url_path)
        page.func()


class FakeStreamlit(types.ModuleType):
    def __init__(self, pressed=(), checked=False, page="inceleme"):
        super().__init__("streamlit")
        self.session_state = {}
        self.pressed = set(pressed)
        self.checked = checked
        self.page = page
        self.ran_pages = []
        self.log = []

    def Page(self, func, **kwargs):  # noqa: N802 (Streamlit API adı)
        return _Page(func, **kwargs)

    def navigation(self, pages, **kwargs):
        self.log.append(("navigation", ([p.title for p in pages],)))
        return _Navigation(self, pages)

    def container(self, *args, **kwargs):
        return _Stub(self)

    def cache_data(self, func=None, **kwargs):
        """@st.cache_data ve @st.cache_data(...) biçimlerinin ikisini de destekler; önbellek tutmaz."""
        return func if callable(func) else (lambda f: f)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)

        def record(*args, **kwargs):
            self.log.append((name, args))

        return record

    def columns(self, spec, **kwargs):
        count = spec if isinstance(spec, int) else len(spec)
        return [_Stub(self) for _ in range(count)]

    def tabs(self, names):
        self.log.append(("tabs", (list(names),)))
        return [_Stub(self) for _ in names]

    def expander(self, *args, **kwargs):
        return _Stub()

    def spinner(self, *args, **kwargs):
        return _Stub()

    def button(self, label, *args, **kwargs):
        pressed = label in self.pressed and not kwargs.get("disabled")
        if pressed and kwargs.get("on_click"):
            kwargs["on_click"]()
        return pressed

    def toggle(self, label, value=False, **kwargs):
        return value

    def checkbox(self, label, value=False, **kwargs):
        return self.checked or value

    def text_area(self, label, value="", key=None, **kwargs):
        if key is None:
            return value
        return self.session_state.setdefault(key, value)

    def text_input(self, label, value="", key=None, **kwargs):
        if key is None:
            return value
        return self.session_state.setdefault(key, value)

    def multiselect(self, label, options, default=None, **kwargs):
        return list(default or [])

    def selectbox(self, label, options, **kwargs):
        return options[0]

    def slider(self, label, low, high, value=None, key=None, **kwargs):
        if key is None:
            return value
        return self.session_state.setdefault(key, value)

    def file_uploader(self, *args, **kwargs):
        return None

    def logged(self, name):
        return [args for call, args in self.log if call == name]


def _run_app(fake):
    components = types.ModuleType("streamlit.components")
    components_v1 = types.ModuleType("streamlit.components.v1")
    components_v1.html = lambda *args, **kwargs: None
    components.v1 = components_v1
    fake.components = components
    modules = {"streamlit": fake, "streamlit.components": components, "streamlit.components.v1": components_v1}
    # sys.modules'ı tümden geri yüklemek numpy gibi kütüphaneleri ikinci kez yüklemeye çalışır;
    # bu yüzden yalnızca sahte streamlit girdilerini ekleyip çıkarıyoruz.
    sys.modules.update(modules)
    try:
        runpy.run_path(str(ROOT / "app.py"), run_name="__main__")
    finally:
        for name in modules:
            sys.modules.pop(name, None)


class AppSmokeTests(unittest.TestCase):
    PAGES = ["ana-sayfa", "inceleme", "proje", "kalite-gecmisi", "insan-vs-yz", "degerlendirme", "nasil-calisir"]

    def test_top_navigation_lists_all_pages(self):
        fake = FakeStreamlit()
        _run_app(fake)
        titles = fake.logged("navigation")[0][0]
        self.assertEqual(titles, ["Ana sayfa", "İnceleme", "Proje", "Kalite geçmişi", "İnsan vs YZ",
                                  "Kural değerlendirmesi", "Nasıl çalışır"])
        self.assertEqual(fake.ran_pages, ["inceleme"])  # FakeStreamlit varsayılan olarak İnceleme'yi açar

    def test_history_page_without_scan_shows_empty_state(self):
        fake = FakeStreamlit(page="kalite-gecmisi")
        _run_app(fake)
        html = "".join(str(args[0]) for args in fake.logged("html"))
        self.assertIn("Henüz tarama yok", html)
        self.assertFalse(fake.logged("altair_chart"))

    def test_history_page_renders_a_finished_scan(self):
        finding = {"rule": "SEC101", "category": "Security", "severity": "high", "line": 3, "end_line": 3,
                   "message": "eval() kullanımı", "why": "neden", "fix": "nasıl", "file": "app.py"}

        def point(short, score, introduced, fixed, baseline=False):
            return {"sha": short * 6, "short": short, "author": "Ayşe", "date": "2026-12-01T10:00:00+03:00",
                    "subject": f"commit {short}", "files": 1, "lines": 10, "syntax_errors": 0, "score": score,
                    "ai_score": 20, "issues": len(introduced),
                    "severity": {"info": 0, "low": 0, "medium": 0, "high": len(introduced), "critical": 0},
                    "category": {}, "introduced": introduced, "fixed": fixed, "baseline": baseline,
                    "analyzed_new_files": 1}

        points = [point("aaaaaaa", 100, [], [], baseline=True), point("bbbbbbb", 70, [finding], [])]
        fake = FakeStreamlit(page="kalite-gecmisi")
        fake.session_state["hist_result"] = {
            "commits": points, "authors": [{"author": "Ayşe", "commits": 2, "introduced": 1, "fixed": 0, "net": 1}],
            "hotspots": [{"short": "bbbbbbb", "subject": "commit bbbbbbb", "author": "Ayşe",
                          "date": "2026-12-01T10:00:00+03:00", "introduced": 1, "fixed": 0, "weight": 3}],
            "unique_files_analyzed": 2}
        _run_app(fake)
        html = "".join(str(args[0]) for args in fake.logged("html"))
        self.assertIn("Son kalite skoru", html)
        self.assertIn("(-30)", html)  # 100 → 70
        self.assertEqual(len(fake.logged("altair_chart")), 4)  # skor, YZ, eklenen/düzelen, önem
        self.assertEqual(len(fake.logged("download_button")), 2)
        cards = "".join(str(args[0]) for args in fake.logged("markdown"))
        self.assertIn("eval() kullanımı", cards)  # seçili (son) commit'in eklediği bulgu kartı

    def test_home_page_shows_live_finding_and_links_to_review(self):
        fake = FakeStreamlit(page="ana-sayfa")
        _run_app(fake)
        self.assertEqual(fake.ran_pages, ["ana-sayfa"])
        html = "".join(str(args[0]) for args in fake.logged("html"))
        self.assertIn("zahmetsiz", html)
        self.assertIn("SEC104", html)  # kart, motorun gerçekten bulduğu SQL enjeksiyonu bulgusunu gösterir
        self.assertIn("statik kural", html)  # canlı sayılar şeridi
        self.assertTrue(fake.logged("page_link"))

    def test_first_load_renders_every_page(self):
        for page in self.PAGES:
            with self.subTest(page=page):
                fake = FakeStreamlit(page=page)
                _run_app(fake)
                self.assertEqual(fake.ran_pages, [page])
                self.assertEqual(fake.logged("error"), [])

    def test_review_page_analyzes_example_on_first_load_and_shows_cards(self):
        fake = FakeStreamlit()
        _run_app(fake)
        self.assertIn("result", fake.session_state)  # düğmeye basmadan örnek kod incelendi
        cards = " ".join(str(a) for a in fake.logged("html"))
        self.assertIn("qs-rc-head", cards)            # inceleme yorumu kartı çizildi
        self.assertIn("Neden sorun?", cards)
        tabs = [a[0] for a in fake.logged("tabs")]
        self.assertIn(["Bulgular", "Kod görünümü", "LLM doğrulama", "Düzelt ve ölç"], tabs)

    def test_static_layer_page_shows_ast_tree(self):
        fake = FakeStreamlit(page="nasil-calisir")
        _run_app(fake)
        tree = " ".join(str(a) for a in fake.logged("code"))
        self.assertIn("FunctionDef", tree)
        self.assertEqual(fake.logged("error"), [])

    def test_review_fix_and_impact_flow(self):
        fake = FakeStreamlit(pressed={"İncelemeyi başlat", "Seçili düzeltmeleri uygula"}, checked=True)
        _run_app(fake)
        self.assertTrue(fake.session_state.get("hy_after"))
        self.assertEqual(fake.logged("error"), [])
        _run_app(fake)  # ikinci çalıştırma: Sonra sürümü, rozetler ve sonuç kartı aynı durumu kullanır
        self.assertEqual(fake.logged("error"), [])
        self.assertTrue(any("Kısmen doğrulandı" in str(a) for a in fake.logged("info")))

    def test_dynamic_tab_shows_benchmark_result(self):
        fake = FakeStreamlit(pressed={"İzole ölçümü başlat"}, checked=True, page="nasil-calisir")
        result = {"ok": True, "before": {"median_ms": 2.0, "median_peak_bytes": 2048},
                  "after": {"median_ms": 1.0, "median_peak_bytes": 1024}}
        with mock.patch("quality_studio.benchmark.benchmark", return_value=result):
            _run_app(fake)
        self.assertEqual(fake.logged("error"), [])
        self.assertTrue(fake.session_state.get("bench_result"))

    def test_dynamic_tab_demo_and_local_mode_run(self):
        fake = FakeStreamlit(pressed={"Hazır örneği yükle (döngüde liste birleştirme)"}, checked=True,
                             page="nasil-calisir")
        _run_app(fake)
        self.assertIn("def build", fake.session_state["dyn_before"])
        self.assertEqual(fake.session_state["bench_args"], "[3000]")
        self.assertEqual(fake.logged("error"), [])

    def test_dynamic_tab_shows_static_vs_dynamic_table(self):
        fake = FakeStreamlit(pressed={"İzole ölçümü başlat"}, checked=True, page="nasil-calisir")
        result = {"ok": True, "mode": "docker", "before": {"median_ms": 4.0, "median_peak_bytes": 4096},
                  "after": {"median_ms": 1.0, "median_peak_bytes": 1024}}
        with mock.patch("quality_studio.benchmark.benchmark", return_value=result):
            _run_app(fake)
        tables = [str(a) for a in fake.logged("table")]
        self.assertTrue(any("Dinamik (çalıştırma)" in t for t in tables))
        self.assertEqual(fake.logged("error"), [])

    def test_hybrid_without_key_asks_for_key_but_static_layer_works(self):
        fake = FakeStreamlit(pressed={"İncelemeyi başlat"})
        with mock.patch.dict("os.environ", {}, clear=True):
            _run_app(fake)
        infos = " ".join(str(a) for a in fake.logged("info"))
        self.assertIn("API anahtar", infos)
        self.assertTrue(any("Statik" in str(a) for a in fake.logged("markdown")))
        self.assertEqual(fake.logged("error"), [])

    def _llm_data(self):
        return {"aciklamalar": {}, "reddedilen": 0, "reddedilen_test": 0, "fonksiyon": "process",
                "kod": "def process(value):\n    return 1\n", "degisiklikler": ["a"],
                "dogrulama": None,
                "test_girdileri": [{"label": "tipik", "args": [1], "kwargs": {}}]}

    def test_hybrid_llm_then_measure_flow_with_mocked_layers(self):
        from quality_studio import llm
        button = "Hibrit incelemeyi çalıştır (LLM doğrular, açıklar, düzeltir)"
        fake = FakeStreamlit(pressed={"İncelemeyi başlat", button, "Önerilen düzeltmeyi ölçerek doğrula"}, checked=True)
        fake.session_state["llm_key"] = "test-anahtari"
        result = {"ok": True, "mode": "docker", "cases_total": 1, "cases_same": 1, "headline_case": "tipik",
                  "cases": [{"label": "tipik", "same": True, "timed": True, "kind": "ok",
                             "before": {"median_ms": 2.0, "median_peak_bytes": 2048},
                             "after": {"median_ms": 1.0, "median_peak_bytes": 1024}}],
                  "before": {"median_ms": 2.0, "median_peak_bytes": 2048},
                  "after": {"median_ms": 1.0, "median_peak_bytes": 1024}}
        with mock.patch("quality_studio.hybrid.review_and_fix",
                        return_value=llm.Outcome(self._llm_data(), "canlı", "m")), \
                mock.patch("quality_studio.benchmark.benchmark", return_value=result):
            _run_app(fake)
            self.assertEqual(fake.session_state["hy_review"]["source"], "canlı")
            self.assertIn("return 1", fake.session_state["hy_after"])
            self.assertIn("tipik", fake.session_state["hy_cases"])
            _run_app(fake)  # ikinci tur: ölçüm düğmesi (Sonra sürümü artık dolu)
        self.assertEqual(fake.session_state["hy_bench"]["sources"][2], "process")
        self.assertTrue(fake.session_state["hy_bench"]["result"]["ok"])
        # sahte düzeltme find_user'ı sildiği için statik doğrulama kasıtlı olarak reddeder; başka hata olmamalı
        self.assertEqual([e for e in fake.logged("error") if "statik doğrulama" not in str(e).lower()], [])

    def test_hybrid_reports_unmeasurable_script_instead_of_failing(self):
        fake = FakeStreamlit(pressed={"İncelemeyi başlat"}, checked=True)
        fake.session_state["editor"] = "x = 1\nprint(x)\n"
        fake.session_state["hy_after"] = "x = 2\nprint(x)\n"
        _run_app(fake)
        warnings = " ".join(str(a) for a in fake.logged("warning"))
        self.assertIn("Dinamik ölçüm yapılamıyor", warnings)
        self.assertIn("fonksiyon yok", warnings)

    def test_hybrid_invalid_test_input_json_is_reported_not_run(self):
        fake = FakeStreamlit(pressed={"İncelemeyi başlat", "Önerilen düzeltmeyi ölçerek doğrula"}, checked=True)
        fake.session_state["hy_after"] = "def process(value):\n    return 1\n"
        fake.session_state["hy_cases"] = "[bozuk"
        with mock.patch("quality_studio.benchmark.benchmark") as bench:
            _run_app(fake)
        bench.assert_not_called()
        self.assertTrue(any("Geçersiz JSON" in str(a) for a in fake.logged("error")))


    def _headings(self, fake):
        return [a[0] for a in fake.logged("markdown") if a and isinstance(a[0], str) and a[0].startswith("##### ")]

    def test_fix_tab_has_its_three_sections_in_order(self):
        fake = FakeStreamlit(pressed={"İncelemeyi başlat"})
        fake.session_state["editor"] = "def run(v):\n    return eval(v)\n"
        _run_app(fake)
        wanted = ["Önerileri uygula", "Dinamik analiz", "Karar kartı"]
        found = [next(w for w in wanted if h[6:].startswith(w)) for h in self._headings(fake)
                 if any(h[6:].startswith(w) for w in wanted)]
        self.assertEqual(found, wanted)  # üç bölüm, bu sırayla, her biri bir kez
        self.assertFalse(any(h[6:7].isdigit() for h in self._headings(fake)))  # numaralı başlık kalmadı
        self.assertEqual(fake.logged("error"), [])

    def test_hybrid_old_sections_are_gone(self):
        fake = FakeStreamlit(pressed={"İncelemeyi başlat"})
        fake.session_state["editor"] = "def run(v):\n    return eval(v)\n"
        _run_app(fake)
        text = " ".join(str(a) for a in fake.logged("markdown")) + " ".join(str(a) for a in fake.logged("expander"))
        self.assertNotIn("ikinci görüş", text)
        self.assertNotIn("7) Reddedildiyse", text)

    def test_hybrid_shows_verdicts_grays_out_eliminations_and_lists_extra_issues(self):
        from quality_studio import llm
        from quality_studio.engine import analyze
        code = "def run(v):\n    return eval(v)\n"
        finding = next(f for f in analyze(code).issues if f["rule"] == "SEC101")
        notes = {f"{finding['rule']}:{finding['line']}": {"neden": "", "duzeltme": "", "karar": "yanlis_pozitif",
                                                           "gerekce": "Girdi sabit bir metin."}}
        extra = {"line": 2, "quote": "return eval(v)", "category": "Security", "title": "Yanıltıcı ad", "why": "w",
                 "fix": "f", "status": "unverified", "ast_rules": []}
        data = {**self._llm_data(), "kod": None, "degisiklik_yok": True, "test_girdileri": [], "fonksiyon": None,
                "aciklamalar": notes, "ek_sorunlar": [extra], "reddedilen_ek": 1, "reddedilen_karar": 0}
        button = "Hibrit incelemeyi çalıştır (LLM doğrular, açıklar, düzeltir)"
        fake = FakeStreamlit(pressed={"İncelemeyi başlat", button}, checked=True)
        fake.session_state.update(editor=code, llm_key="test-anahtari")
        with mock.patch("quality_studio.hybrid.review_and_fix", return_value=llm.Outcome(data, "canlı", "m")):
            _run_app(fake)
            _run_app(fake)
        markdown = " ".join(str(a) for a in fake.logged("markdown"))
        self.assertIn(":gray[**LLM bu bulguyu eledi", markdown)       # elenen bulgu gri ve gerekçeli
        self.assertIn("Girdi sabit bir metin.", markdown)
        self.assertIn("Elenen bulgular", markdown)                     # silinmedi, ayrı grupta duruyor
        self.assertTrue(any("Yüksek önemli bir bulgu elendi" in str(a) for a in fake.logged("warning")))
        tables = " ".join(str(a) for a in fake.logged("dataframe"))
        self.assertIn("Doğrulanmadı (öneri)", tables)                  # AST'nin kaçırdığı sorun etiketli
        self.assertTrue(any("kodda değişiklik önermedi" in str(a) for a in fake.logged("info")))
        self.assertEqual(fake.logged("error"), [])


if __name__ == "__main__":
    unittest.main()
