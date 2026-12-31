import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class TabTitleAndLoaderTests(unittest.TestCase):
    def test_file_browser_tabs_say_filed_not_files(self):
        source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertNotIn('respond_page("Files"', source)
        self.assertNotIn('respond_page("Manage files"', source)
        self.assertIn('self.respond_page("Filed", body)', source)
        self.assertIn('self.respond_page("Filed admin", body)', source)
        self.assertIn('metadata.get("title") or "Filed"', source)

    def test_video_loader_spins_the_site_icon(self):
        script = (ROOT / "filed" / "assets" / "stream-player.js").read_text(encoding="utf-8")
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('link[rel~="icon"]', script)
        self.assertIn('"/favicon.png"', script)
        self.assertIn(".filed-vspinner img", css)
        self.assertIn("animation: filed-vspin", css)


if __name__ == "__main__":
    unittest.main()
