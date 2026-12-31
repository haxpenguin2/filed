import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


class DisplayNameTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.db_path = root / "chat.sqlite3"
        (root / "avatars").mkdir()
        (root / "role-images").mkdir()
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL, created_at INTEGER DEFAULT 1);
                INSERT INTO chat_users(user_id,username) VALUES(1,'alice'),(2,'bob');
                CREATE TABLE chat_user_profiles(
                    user_id INTEGER PRIMARY KEY, avatar_storage_name TEXT NOT NULL DEFAULT '',
                    avatar_mime TEXT NOT NULL DEFAULT '', updated_at INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE chat_roles(
                    role_id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_color TEXT NOT NULL,
                    allow_avatar INTEGER NOT NULL DEFAULT 0, can_moderate INTEGER NOT NULL DEFAULT 0,
                    created_at INTEGER NOT NULL DEFAULT 1, role_image_storage_name TEXT NOT NULL DEFAULT '',
                    self_assignable INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE chat_user_roles(user_id INTEGER NOT NULL, role_id INTEGER NOT NULL, assigned_at INTEGER NOT NULL);
                CREATE TABLE chat_presence(user_id INTEGER PRIMARY KEY, last_seen INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE chat_notifications(notification_id INTEGER PRIMARY KEY, recipient_id INTEGER, message_id INTEGER, created_at INTEGER, read_at INTEGER DEFAULT 0);
                CREATE TABLE chat_messages(message_id INTEGER PRIMARY KEY, sender_name TEXT, sender_key TEXT, body TEXT, chat_path TEXT);
            """)
        for name, value in (("CHAT_DB_PATH", self.db_path), ("CHAT_AVATAR_ROOT", root / "avatars"),
                            ("CHAT_ROLE_IMAGE_ROOT", root / "role-images")):
            patcher = mock.patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def save(self, uid, name, enabled):
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
            db.execute(
                "INSERT INTO chat_user_profiles(user_id,display_name,display_name_enabled) VALUES(?,?,?) "
                "ON CONFLICT(user_id) DO UPDATE SET display_name=excluded.display_name,"
                "display_name_enabled=excluded.display_name_enabled", (uid, name, enabled))

    def test_migration_adds_columns_and_keeps_avatar(self):
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_user_profiles(user_id,avatar_storage_name) VALUES(1,'a.png')")
            server.ensure_chat_user_profile_columns(db)
            row = db.execute("SELECT avatar_storage_name,display_name,display_name_enabled FROM chat_user_profiles").fetchone()
        self.assertEqual((row[0], row[1], row[2]), ("a.png", "", 0))

    def test_switching_on_and_off_keeps_saved_name(self):
        self.save(1, "Ally", 1)
        self.assertEqual(server.chat_display_names([1, 2]), {1: "Ally"})
        self.assertEqual(server.chat_role_presentation([1])[1]["display_name"], "Ally")
        self.save(1, "Ally", 0)
        self.assertEqual(server.chat_display_names([1]), {})
        self.assertEqual(server.chat_role_presentation([1])[1]["display_name"], "")
        self.save(1, "Ally", 1)
        self.assertEqual(server.chat_display_names([1]), {1: "Ally"})

    def test_profile_payload_uses_display_name_but_exposes_username(self):
        self.save(1, "Ally", 1)
        payload = server.chat_user_aboutme_payload(1)
        self.assertEqual(payload["name"], "Ally")
        self.assertEqual(payload["username"], "alice")

    def test_presence_keeps_username_for_mentions(self):
        self.save(2, "Robert", 1)
        with mock.patch.object(server, "touch_chat_presence"), \
                mock.patch.object(server, "chat_file_access", return_value=None):
            users = {u["id"]: u for u in server.chat_presence_payload(1)["mentionable_users"]}
        self.assertEqual((users[2]["name"], users[2]["username"]), ("Robert", "bob"))
        self.assertEqual(users[1]["name"], "alice")

    def test_validation(self):
        self.assertEqual(server.clean_display_name("  Cool   Name "), "Cool Name")
        for bad in ("", "   ", "x" * 33, "bad\x00name", "a‮b\x07"):
            with self.assertRaises(ValueError):
                server.clean_display_name(bad)

    def test_cannot_impersonate_other_accounts(self):
        self.save(2, "Robert", 1)
        with server.chat_db() as db:
            self.assertTrue(server.display_name_conflict(db, 1, "BOB"))
            self.assertTrue(server.display_name_conflict(db, 1, "robert"))
            self.assertFalse(server.display_name_conflict(db, 2, "robert"))
            self.assertFalse(server.display_name_conflict(db, 1, "Ally"))

    def test_account_form_and_route_exist(self):
        source = Path(server.__file__).read_text(encoding="utf-8")
        self.assertIn("/account/display-name", source)
        self.assertIn("handle_account_display_name", source)


if __name__ == "__main__":
    unittest.main()
