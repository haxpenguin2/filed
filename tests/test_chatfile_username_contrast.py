import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]


class ChatFileUsernameContrastTests(unittest.TestCase):
    def test_non_glowing_chatfile_names_get_theme_specific_shadows(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        for theme in ("win95", "light", "modern", "aero", "custom"):
            self.assertIn(f'html[data-filed-theme="{theme}"] .chat-document-panel .chat-message-head > strong:not(.chat-root-name):not(.chat-haxcat-name)', css)
            self.assertIn(f'html[data-filed-theme="{theme}"] .chat-document-panel .chat-online-user > .chat-online-name:not(.chat-root-name):not(.chat-haxcat-name)', css)
            self.assertIn(f'html[data-filed-theme="{theme}"] .chat-profile-card .chat-profile-title:not(.chat-root-name):not(.chat-haxcat-name)', css)
        self.assertIn('text-shadow:0 1px 2px rgba(0,10,24,.96), 0 0 4px rgba(0,10,24,.62) !important;', css)

    def test_default_and_animated_glow_names_are_excluded(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertNotIn('html[data-filed-theme="filed"] .chat-document-panel .chat-message-head', css)
        self.assertIn(':not(.chat-root-name):not(.chat-haxcat-name)', css)
        self.assertIn('Filed Default appearance stays byte-for-byte visually untouched', css)


if __name__ == "__main__":
    unittest.main()
