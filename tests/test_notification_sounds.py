import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server

ROOT = Path(__file__).parents[1]


class FakeHandler:
    def respond_page(self, title, body, status=200, headers=None):
        self.title, self.body, self.status = title, body, status

    def redirect(self, location):
        self.location = location


class NotificationSoundTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.sounds = self.root / "memes" / "sounds"
        self.sounds.mkdir(parents=True)
        (self.sounds / "bruh.mp3").write_bytes(b"audio")
        (self.sounds / "vine-boom.wav").write_bytes(b"audio")
        self.db_path = self.root / "chat.sqlite3"
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT, created_at INTEGER);
                CREATE TABLE chat_roles(role_id INTEGER PRIMARY KEY, name TEXT, name_color TEXT, self_assignable INTEGER);
                CREATE TABLE chat_user_roles(user_id INTEGER, role_id INTEGER);
                INSERT INTO chat_users VALUES(1, 'alice', 1);
                CREATE TABLE chat_user_preferences(user_id INTEGER PRIMARY KEY, sound_autoplay INTEGER NOT NULL DEFAULT 1,
                    updated_at INTEGER NOT NULL DEFAULT 0);
                INSERT INTO chat_user_preferences VALUES(1, 0, 5);
            """)
        self.patches = [
            mock.patch.object(server, "ROOT", self.root),
            mock.patch.object(server, "MEME_SOUNDS_ROOT", self.sounds),
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
            mock.patch.object(server, "can_access_chat_file", return_value=True),
            mock.patch.object(server, "chat_csrf", return_value="csrf"),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def test_defaults_when_nothing_saved_and_legacy_columns_missing(self):
        self.assertEqual(server.notification_sound_paths(1), {"message": "", "ping": ""})
        self.assertEqual(server.notification_sound_urls(1), {"message": "", "ping": ""})

    def test_save_migrates_legacy_table_and_keeps_autoplay_setting(self):
        server.save_notification_sounds(1, "memes/sounds/bruh.mp3", "memes/sounds/vine-boom.wav")
        self.assertEqual(server.notification_sound_paths(1),
                         {"message": "memes/sounds/bruh.mp3", "ping": "memes/sounds/vine-boom.wav"})
        with sqlite3.connect(self.db_path) as db:
            self.assertEqual(db.execute("SELECT sound_autoplay FROM chat_user_preferences WHERE user_id=1").fetchone()[0], 0)
        urls = server.notification_sound_urls(1)
        self.assertIn("/chat/sound?path=memes%2Fsounds%2Fbruh.mp3", urls["message"])

    def test_empty_value_restores_default(self):
        server.save_notification_sounds(1, "memes/sounds/bruh.mp3", "memes/sounds/bruh.mp3")
        server.save_notification_sounds(1, "", "")
        self.assertEqual(server.notification_sound_paths(1), {"message": "", "ping": ""})

    def test_rejects_paths_outside_sound_library_or_inaccessible_files(self):
        for bad in ("memes/sounds/../secret.mp3", "other/bruh.mp3", "memes/sounds/missing.mp3", "memes/sounds/.hidden.mp3"):
            with self.subTest(path=bad), self.assertRaises(ValueError):
                server.save_notification_sounds(1, bad, "")
        with mock.patch.object(server, "can_access_chat_file", return_value=False):
            with self.assertRaises(ValueError):
                server.save_notification_sounds(1, "memes/sounds/bruh.mp3", "")

    def test_deleted_sound_falls_back_to_default_url(self):
        server.save_notification_sounds(1, "memes/sounds/bruh.mp3", "")
        (self.sounds / "bruh.mp3").unlink()
        self.assertEqual(server.notification_sound_urls(1)["message"], "")

    def test_account_page_has_notification_sound_section(self):
        server.save_notification_sounds(1, "memes/sounds/bruh.mp3", "")
        handler = FakeHandler()
        server.Handler.account_page(handler, {"uid": 1}, "token")
        self.assertIn('id="notification-sounds"', handler.body)
        self.assertIn('action="/account/notification-sounds"', handler.body)
        self.assertIn('name="message_sound"', handler.body)
        self.assertIn('name="ping_sound"', handler.body)
        self.assertIn('value="memes/sounds/bruh.mp3" data-url=', handler.body)
        self.assertIn("selected>bruh.mp3", handler.body)
        self.assertIn("Automatically play chat sound effects", handler.body)

    def test_scripts_wire_up_custom_sounds(self):
        chat = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn('"/chat/notification-sounds"', chat)
        self.assertIn("customMessageSoundUrl", chat)
        self.assertIn("customPingSoundUrl", chat)
        self.assertIn("FiledPingedMessages", chat)
        source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn("function playPingSound(item)", source)
        self.assertIn('"notification-sounds.js"', source)
        self.assertTrue((ROOT / "filed" / "assets" / "notification-sounds.js").is_file())


if __name__ == "__main__":
    unittest.main()
