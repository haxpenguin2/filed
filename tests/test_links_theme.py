import unittest
from pathlib import Path

from filed import server

ROOT = Path(__file__).parents[1]
CSS = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
THEME = CSS.split("Filed 1.2.15: one site, one look", 1)[1]


class LinksThemeTests(unittest.TestCase):
    def test_homepage_rules_are_untouched(self):
        self.assertTrue(CSS.startswith("body { background: #111111; color: #dddddd; font-family: Arial"))

    def test_theme_is_the_last_block(self):
        self.assertEqual(CSS.count("Filed 1.2.15: one site, one look"), 1)
        self.assertGreater(CSS.index("Filed 1.2.15: one site, one look"), CSS.index("Filed 1.2.14:"))

    def test_theme_covers_every_secondary_page(self):
        for selector in (".admin-shell", ".account-shell", ".soundboard-shell", ".role-files-shell",
                         ".file-browser-top", ".chat-toolbar button", ".text-document-actions button",
                         "#filed-vc", ".chat-join", ".soundboard-item", ".account-card", ".admin-settings"):
            with self.subTest(selector=selector):
                self.assertIn(selector, THEME)

    def test_chips_become_links_and_cards_become_rules(self):
        self.assertIn("text-decoration: underline", THEME)
        self.assertIn("border-top: 1px solid var(--links-rule)", THEME)
        self.assertIn("color-scheme: dark", THEME)

    def test_top_bar_helper_matches_file_browser_markup(self):
        bar = server.top_bar('<a href="/">Files</a> / Theme', '<a href="/account">Account</a>')
        self.assertIn('class="file-browser-top"', bar)
        self.assertIn('class="path"', bar)
        self.assertIn('class="file-browser-nav"', bar)
        self.assertNotIn("file-browser-nav", server.top_bar("Filed / access"))

    def test_error_pages_get_a_way_back(self):
        html_out = server.page("Not found", '<p class="error">Page not found.</p>', 404)
        self.assertIn('class="file-browser-top"', html_out)
        self.assertIn('href="/"', html_out)

    def test_ok_pages_are_not_wrapped_twice(self):
        body = server.top_bar("Files") + "<p>hi</p>"
        self.assertEqual(server.page("X", body, 404).count('class="file-browser-top"'), 1)
        self.assertNotIn('class="file-browser-top"', server.page("Plain", "<p>hi</p>"))

    def test_only_public_shell_assets_are_available_before_entry(self):
        self.assertEqual(set(server.PRE_ENTRY_STATIC_PATHS), {
            "/assets/site.css", "/assets/audio-compat.js", "/assets/chat-notification.wav",
            "/favicon.png", "/favicon.ico", "/filed-icon"
        })
        for private in ("/assets/chat.js", "/assets/voice.js", "/assets/emoji-library.json"):
            self.assertNotIn(private, server.PRE_ENTRY_STATIC_PATHS)


if __name__ == "__main__":
    unittest.main()
