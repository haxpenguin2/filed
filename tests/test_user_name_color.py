import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


class UserNameColorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db_path = self.root / "chat.sqlite3"
        self.avatar_root = self.root / "avatars"
        self.role_image_root = self.root / "role-images"
        self.avatar_root.mkdir()
        self.role_image_root.mkdir()
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL, created_at INTEGER DEFAULT 1);
                INSERT INTO chat_users(user_id,username) VALUES(1,'alice'),(2,'root');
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
                INSERT INTO chat_roles(role_id,name,name_color) VALUES(1,'Member','#58a6ff'),(2,'Root','#ff69c8');
                INSERT INTO chat_user_roles(user_id,role_id,assigned_at) VALUES(1,1,1),(2,2,1);
            """)
        self.patches = [
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
            mock.patch.object(server, "CHAT_AVATAR_ROOT", self.avatar_root),
            mock.patch.object(server, "CHAT_ROLE_IMAGE_ROOT", self.role_image_root),
        ]
        for patcher in self.patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_profile_migration_adds_custom_color_without_replacing_existing_metadata(self):
        with server.chat_db() as db:
            db.execute(
                "INSERT INTO chat_user_profiles(user_id,avatar_storage_name,avatar_mime,updated_at) VALUES(1,'avatar.png','image/png',9)"
            )
            server.ensure_chat_user_profile_columns(db)
            row = db.execute(
                "SELECT avatar_storage_name,avatar_mime,aboutme_path,name_color_override FROM chat_user_profiles WHERE user_id=1"
            ).fetchone()
        self.assertEqual(row["avatar_storage_name"], "avatar.png")
        self.assertEqual(row["avatar_mime"], "image/png")
        self.assertEqual(row["aboutme_path"], "")
        self.assertEqual(row["name_color_override"], "")

    def test_personal_color_overrides_role_color_and_root_keeps_default_metadata(self):
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
            db.execute(
                "INSERT INTO chat_user_profiles(user_id,name_color_override,updated_at) VALUES(1,'#12abef',2)"
            )
        presentation = server.chat_role_presentation([1, 2])
        self.assertEqual(presentation[1]["name_color"], "#12abef")
        self.assertTrue(presentation[1]["name_color_override"])
        self.assertTrue(presentation[2]["is_root"])
        self.assertFalse(presentation[2]["name_color_override"])

    def test_name_color_form_saves_server_side_override(self):
        class FakeHandler:
            def read_body(self, _limit):
                return b"csrf=csrf&name_color_enabled=1&name_color=%23a1b2c3"
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1}):
            server.Handler.handle_account_name_color(handler, "token")
        self.assertEqual(handler.location, "/account")
        with server.chat_db() as db:
            row = db.execute("SELECT name_color_override FROM chat_user_profiles WHERE user_id=1").fetchone()
        self.assertEqual(row["name_color_override"], "#a1b2c3")

    def test_disabling_override_clears_custom_color(self):
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
            db.execute(
                "INSERT INTO chat_user_profiles(user_id,name_color_override,updated_at) VALUES(1,'#a1b2c3',2)"
            )

        class FakeHandler:
            def read_body(self, _limit):
                return b"csrf=csrf&name_color=%23a1b2c3"
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1}):
            server.Handler.handle_account_name_color(handler, "token")
        with server.chat_db() as db:
            row = db.execute("SELECT name_color_override FROM chat_user_profiles WHERE user_id=1").fetchone()
        self.assertEqual(row["name_color_override"], "")

    def test_invalid_color_is_rejected(self):
        class FakeHandler:
            def read_body(self, _limit):
                return b"csrf=csrf&name_color_enabled=1&name_color=red"
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1}):
            server.Handler.handle_account_name_color(handler, "token")
        self.assertEqual(handler.status, 400)
        self.assertIn("six-digit", handler.body)

    def test_account_page_exposes_color_picker_and_server_saved_toggle(self):
        class FakeHandler:
            def respond_page(self, title, body, status=200, headers=None):
                self.title, self.body, self.status = title, body, status
            def redirect(self, location):
                self.location = location

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"):
            server.Handler.account_page(handler, {"uid": 1}, "token")
        self.assertIn('action="/account/name-color"', handler.body)
        self.assertIn('type="color" name="name_color"', handler.body)
        self.assertIn('name="name_color_enabled"', handler.body)

    def test_chat_rendering_keeps_root_animation_until_custom_override_is_set(self):
        js = (Path(server.__file__).parent / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn('message.is_root && !hasCustomNameColor ? "chat-root-name" : "chat-user-name"', js)
        self.assertIn('onlineUsers[i].is_root && !onlineHasCustomNameColor ? "chat-root-name" : ""', js)
        self.assertIn('message.name_color_override', js)
        self.assertIn('onlineUsers[i].name_color_override', js)


if __name__ == "__main__":
    unittest.main()
