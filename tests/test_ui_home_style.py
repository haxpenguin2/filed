import re
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


NEXT_LAYER = "/* ==========================================================================\n   Filed 1.2.15"


def layer_1_2_14(css):
    """The 1.2.14 consistency layer only; the 1.2.15 theme block follows it."""
    layer = css.split("/* Filed 1.2.14: secondary pages follow the existing homepage design.", 1)[1]
    return layer.split(NEXT_LAYER, 1)[0]



class HomepageLedUIConsistencyTests(unittest.TestCase):
    def test_release_version_matches_current_build(self):
        init = (ROOT / "filed" / "__init__.py").read_text(encoding="utf-8")
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn('__version__ = "1.2.214"', init)
        self.assertIn('ASSET_VERSION = "1.2.214"', server)
        self.assertIn("Current release: **1.2.214**.", readme)

    def test_root_names_keep_the_animated_pink_blue_glow_without_softening_neighbours(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        identity = css.split("/* Chat identity styling", 1)[1].split(".chat-document-panel .chat-help-message", 1)[0]
        self.assertIn(".chat-document-panel .chat-root-name { color:#f07cba; font-weight:800; }", identity)
        self.assertIn("linear-gradient(100deg,#ff77c8 0%,#e947a8 28%,#77aaff 68%,#b7a0ff 100%)", identity)
        self.assertIn("-webkit-background-clip:text", identity)
        self.assertIn("-webkit-text-fill-color:transparent", identity)
        self.assertIn("text-shadow:0 0 5px rgba(255,91,190,.42),0 0 10px rgba(91,151,255,.3)", identity)
        self.assertIn("animation:filed-root-name-shimmer 4.8s ease-in-out infinite alternate", identity)
        self.assertIn("@keyframes filed-root-name-shimmer", css)
        self.assertIn(".chat-document-panel .chat-message-head,", identity)
        self.assertIn(".chat-document-panel .chat-online-user { isolation:isolate; }", identity)
        self.assertNotIn("Root-role usernames inherit the same normal text color", identity)

    def test_homepage_base_rules_are_not_replaced_by_new_theme(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        homepage_prefix = (
            "body { background: #111111; color: #dddddd; font-family: Arial, Helvetica, sans-serif; font-size: 14px; margin: 20px; }\n"
            "a { color: #9bbcff; text-decoration: none; }\n"
            "a:visited { color: #b9a2d6; }\n"
            "a:hover { text-decoration: underline; }\n"
            "#page { width: 94%; margin: 0 auto; }\n"
        )
        self.assertTrue(css.startswith(homepage_prefix))
        layer = layer_1_2_14(css)
        layer = re.sub(r"/\*.*?\*/", "", layer, flags=re.S)
        self.assertNotIn("html, body", layer)
        self.assertNotIn("body {", layer)
        self.assertNotRegex(layer, r"(?m)^#page\s*\{")

    def test_secondary_pages_use_homepage_palette(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        for token in (
            "--filed-ui-bg: #111111", "--filed-ui-surface: #181818",
            "--filed-ui-control: #252525", "--filed-ui-border: #555555",
            "--filed-ui-text: #dddddd", "--filed-ui-link: #9bbcff",
        ):
            with self.subTest(token=token):
                self.assertIn(token, css)
        for selector in (
            ".chat-document-panel", ".admin-shell", ".account-card",
            ".soundboard-item", ".chat-emoji-choice", "#filed-vc",
        ):
            with self.subTest(selector=selector):
                self.assertIn(selector, css)

    def test_new_consistency_layer_does_not_rewrite_layout_geometry(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        layer = layer_1_2_14(css)
        layer = re.sub(r"/\*.*?\*/", "", layer, flags=re.S)
        for forbidden in ("position:", "display:", "width:", "height:", "overflow:", "grid-template", "flex:"):
            with self.subTest(forbidden=forbidden):
                self.assertNotIn(forbidden, layer)

    def test_legacy_purple_chat_controls_are_normalized(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        layer = css.split("/* Match the older standalone chat/access selectors", 1)[1]
        self.assertIn(".chat-page .chat-toolbar button", layer)
        self.assertIn(".chat-page #chat-send", layer)
        self.assertIn(".chat-page .chat-access-page", layer)
        self.assertIn("background: #252525", layer)
        self.assertIn("color: #9bbcff", layer)

    def test_standalone_chat_room_surfaces_match_homepage_palette(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        layer = css.split("/* Finish normalizing the standalone chat", 1)[1]
        self.assertIn(".chat-page .chat-header", layer)
        self.assertIn(".chat-page .chat-main", layer)
        self.assertIn(".chat-page .chat-files", layer)
        self.assertIn(".chat-page #chat-upload-bar { background: #9bbcff; }", layer)
        self.assertIn(".chat-page #chat-load-older", layer)

    def test_voice_palette_is_scoped_to_voice_component(self):
        css = (ROOT / "filed" / "assets" / "voice.css").read_text(encoding="utf-8")
        layer = css.split("/* Filed 1.2.14: voice controls inherit the homepage palette", 1)[1]
        self.assertIn("#filed-vc .vc-toolbar button", layer)
        self.assertIn("#filed-vc .vc-person", layer)
        self.assertNotIn("body {", layer)


if __name__ == "__main__":
    unittest.main()
