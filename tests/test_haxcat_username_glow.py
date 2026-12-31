import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class HaxCatUsernameGlowTests(unittest.TestCase):
    def test_release_metadata_matches_current_build(self):
        init = (ROOT / "filed" / "__init__.py").read_text(encoding="utf-8")
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn('__version__ = "1.2.214"', init)
        self.assertIn('ASSET_VERSION = "1.2.214"', server)
        self.assertIn('ASSET_VERSION = "1.2.214"', server)
        self.assertIn("Current release: **1.2.214**.", readme)

    def test_chat_identity_uses_account_username_not_display_name(self):
        js = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn('String(username || "").trim().toLowerCase() === "haxcat"', js)
        self.assertIn('isHaxCatUsername(message.sender_username || message.sender)', js)
        self.assertIn('isHaxCatUsername(onlineUsers[i].username)', js)
        self.assertIn('isHaxCatUsername(profile.username)', js)

    def test_purple_glow_is_scoped_to_haxcat_class(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('.chat-haxcat-name', css)
        self.assertIn('linear-gradient(100deg,#4c1d95 0%,#7137b8 30%,#c9a6ff 66%,#6d28a8 100%)', css)
        self.assertIn('rgba(126,58,196,.58)', css)
        self.assertIn('animation:filed-root-name-shimmer 4.8s ease-in-out infinite alternate', css)
        self.assertIn('.chat-root-name', css)

    def test_voice_roster_uses_the_same_username_identity(self):
        js = (ROOT / "filed" / "assets" / "voice.js").read_text(encoding="utf-8")
        css = (ROOT / "filed" / "assets" / "voice.css").read_text(encoding="utf-8")
        self.assertIn('String(person.username || "").trim().toLowerCase() === "haxcat"', js)
        self.assertIn('var nameClass = isHaxCat ? " vc-haxcat-name"', js)
        self.assertIn('"vc-person-name" + nameClass', js)
        self.assertIn('.vc-person-name.vc-haxcat-name', css)


if __name__ == "__main__":
    unittest.main()
