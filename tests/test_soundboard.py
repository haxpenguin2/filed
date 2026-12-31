import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


class SoundboardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.memes = self.root / "memes"
        self.sounds = self.memes / "sounds"
        self.sounds.mkdir(parents=True)
        self.sound = self.sounds / "bruh.mp3"
        self.sound.write_bytes(b"fake audio bytes")
        self.patches = [
            mock.patch.object(server, "ROOT", self.root),
            mock.patch.object(server, "MEME_SOUNDS_ROOT", self.sounds),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def test_sound_library_is_created_at_memes_sounds(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with mock.patch.object(server, "ROOT", root), mock.patch.object(server, "MEME_SOUNDS_ROOT", None):
                target = server.initialize_meme_sound_storage()
            self.assertEqual(target, root / "memes" / "sounds")
            self.assertTrue(target.is_dir())

    def test_sound_file_path_only_allows_audio_inside_sound_library(self):
        self.assertEqual(server.sound_file_path("memes/sounds/bruh.mp3"), self.sound)
        for path in (
            "memes/other/bruh.mp3",
            "memes/sounds/../bruh.mp3",
            "memes/sounds/.hidden.mp3",
            "memes/sounds/not-audio.txt",
            "memes/sounds/../../secret.mp3",
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                server.sound_file_path(path)

    def test_sound_library_search_finds_nested_audio_files(self):
        nested = self.sounds / "memes" / "classic.wav"
        nested.parent.mkdir()
        nested.write_bytes(b"audio")
        items = server.sound_library_items("classic")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["path"], "memes/sounds/memes/classic.wav")

    def test_chat_sound_picker_lists_searchable_accessible_sound_files(self):
        nested = self.sounds / "memes" / "classic.wav"
        nested.parent.mkdir()
        nested.write_bytes(b"audio")
        with mock.patch.object(server, "can_access_chat_file", side_effect=lambda path, uid: not path.endswith("bruh.mp3")):
            items = server.chat_sound_library_payload("classic", user_id=42)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["name"], "classic.wav")
        self.assertEqual(items[0]["path"], "memes/sounds/memes/classic.wav")
        self.assertIn("/chat/sound?path=", items[0]["url"])

    def test_chat_document_panel_has_sound_picker_button_and_search(self):
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_file_owner", return_value=1):
            body = server.chat_document_panel_html({"uid": 1, "name": "alice"}, "token", "chat/chat.txt", "/")
        self.assertIn('id="chat-sound-toggle"', body)
        self.assertIn('id="chat-sound-search"', body)
        self.assertIn('id="chat-sound-results"', body)
        self.assertIn('id="chat-sound-picker"', body)

    def test_soundboard_has_preview_and_copy_embed_controls(self):
        class FakeHandler:
            def respond_page(self, title, body, status=200, headers=None):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "can_access_chat_file", return_value=True):
            server.Handler.soundboard_page(handler, "bruh", user_id=1)
        self.assertEqual(handler.title, "Sound effects")
        self.assertIn("/sound?path=memes%2Fsounds%2Fbruh.mp3", handler.body)
        self.assertIn("[[sound:memes/sounds/bruh.mp3]]", handler.body)
        self.assertIn("Copy chat embed", handler.body)

    def test_account_page_shows_sound_autoplay_setting_for_legacy_and_new_db(self):
        class FakeHandler:
            def respond_page(self, title, body, status=200, headers=None):
                self.title, self.body, self.status = title, body, status

            def redirect(self, location):
                self.location = location

        db_path = self.root / "chat.sqlite3"
        with sqlite3.connect(db_path) as db:
            db.executescript("""
                CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT, created_at INTEGER);
                CREATE TABLE chat_roles(role_id INTEGER PRIMARY KEY, name TEXT, name_color TEXT, self_assignable INTEGER);
                CREATE TABLE chat_user_roles(user_id INTEGER, role_id INTEGER);
                INSERT INTO chat_users VALUES(1, 'alice', 1);
            """)
        with mock.patch.object(server, "CHAT_DB_PATH", db_path), mock.patch.object(server, "chat_csrf", return_value="csrf"):
            handler = FakeHandler()
            server.Handler.account_page(handler, {"uid": 1}, "token")
        self.assertIn("Automatically play chat sound effects", handler.body)
        self.assertIn('name="sound_autoplay"', handler.body)
        self.assertIn('checked', handler.body)

    def test_chat_script_supports_sound_markers_and_user_preference(self):
        js_path = Path(server.__file__).parent / "assets" / "chat.js"
        js = js_path.read_text(encoding="utf-8")
        self.assertIn("[[sound:", js)
        self.assertIn("soundAutoplayEnabled", js)
        self.assertIn("/chat/sound?path=", js)
        self.assertIn('"/chat/sounds?q="', js)
        self.assertIn('id="chat-sound-toggle"', Path(server.__file__).read_text(encoding="utf-8"))

    def test_styles_remove_rounded_corners_everywhere(self):
        css_path = Path(server.__file__).parent / "assets" / "site.css"
        css = css_path.read_text(encoding="utf-8")
        self.assertIn("*, *::before, *::after { border-radius: 0 !important; }", css)


if __name__ == "__main__":
    unittest.main()
