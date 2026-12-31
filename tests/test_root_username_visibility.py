import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class RootUsernameVisibilityTests(unittest.TestCase):
    def test_root_username_keeps_real_text_fill_beneath_gradient(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn("-webkit-text-fill-color:#f07cba !important", css)
        self.assertIn(".chat-page .chat-root-name[data-glow-text]::after", css)
        self.assertIn(".chat-document-panel .chat-root-name[data-glow-text]::after", css)
        self.assertIn("content:attr(data-glow-text)", css)
        self.assertIn(".chat-page .chat-root-name,", css)
        self.assertIn("visibility:visible !important", css)
        self.assertIn("opacity:1 !important", css)
        self.assertIn("linear-gradient(100deg,#ff77c8 0%,#e947a8 28%,#77aaff 68%,#b7a0ff 100%)", css)

    def test_every_chat_root_name_surface_gets_overlay_text(self):
        js = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn('setRootNameGlowText(title, name, !isHaxCat && profile.is_root && !profile.name_color_override)', js)
        self.assertIn('setRootNameGlowText(name, message.sender, !isHaxCat && message.is_root && !hasCustomNameColor)', js)
        self.assertIn('setRootNameGlowText(onlineName, onlineUsers[i].name, !onlineIsHaxCat && onlineUsers[i].is_root && !onlineHasCustomNameColor)', js)
        self.assertIn('node.style.setProperty("color", "#f07cba", "important")', js)
        self.assertIn('node.style.setProperty("-webkit-text-fill-color", "#f07cba", "important")', js)
        self.assertIn('node.style.setProperty("visibility", "visible", "important")', js)

    def test_voice_roster_gets_same_visible_fallback(self):
        js = (ROOT / "filed" / "assets" / "voice.js").read_text(encoding="utf-8")
        css = (ROOT / "filed" / "assets" / "voice.css").read_text(encoding="utf-8")
        self.assertIn('name.setAttribute("data-glow-text", visibleName)', js)
        self.assertIn("#filed-vc .vc-person-name.chat-root-name", css)
        self.assertIn("-webkit-text-fill-color:#f07cba !important", css)

    def test_release_metadata_matches(self):
        init = (ROOT / "filed" / "__init__.py").read_text(encoding="utf-8")
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('__version__ = "1.2.214"', init)
        self.assertIn('ASSET_VERSION = "1.2.214"', server)
        self.assertIn('ASSET_VERSION = "1.2.214"', server)


if __name__ == "__main__":
    unittest.main()
