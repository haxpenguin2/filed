import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class ProgressBarLinkColorTests(unittest.TestCase):
    def test_progress_bars_use_account_link_color(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn(
            ".upload-progress-bar, .chat-progress-bar, .stream-progress-bar, .chat-page #chat-upload-bar { background-color:var(--theme-link,#9bbcff) !important; }",
            css,
        )

    def test_existing_navigation_loader_is_one_solid_blue_bar(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        loader_rule = css.split("#filed-navigation-loader {", 1)[1].split("}", 1)[0]
        child_rule = css.split("#filed-navigation-loader span {", 1)[1].split("}", 1)[0]
        self.assertIn("background: #9bbcff !important;", loader_rule)
        self.assertIn("background-color: #9bbcff !important;", loader_rule)
        self.assertIn("background-image: none !important;", loader_rule)
        self.assertIn("display: none !important;", child_rule)
        self.assertIn('style="background:#9bbcff !important;', server)
        self.assertEqual(server.count('<div id="filed-navigation-loader"'), 1)
        self.assertNotIn("@keyframes filed-navigation-loading", css)

    def test_zip_extraction_uses_shared_upload_progress_bar(self):
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('class="upload-progress-bar" id="zip-extract-bar"', server)

    def test_static_fallbacks_match_default_link_blue(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn(".upload-progress-bar { width: 0%; height: 10px; background: #9bbcff; }", css)
        self.assertIn(".stream-progress-bar { display: block; width: 0%; height: 6px; background: #9bbcff; }", css)
        self.assertIn(".chat-progress-bar { height: 9px; width: 0; background: #9bbcff; }", css)
        self.assertIn(".chat-page #chat-upload-bar { background: #9bbcff; }", css)


if __name__ == "__main__":
    unittest.main()
