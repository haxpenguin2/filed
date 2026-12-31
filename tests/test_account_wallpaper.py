import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode
from unittest import mock

from filed import server


PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
JPEG_BYTES = b"\xff\xd8\xff" + b"\x00" * 24


class AccountWallpaperTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db_path = self.root / "chat.sqlite3"
        self.wallpaper_root = self.root / "wallpapers"
        self.wallpaper_root.mkdir()
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL, created_at INTEGER DEFAULT 1);
                INSERT INTO chat_users(user_id,username) VALUES(1,'alice');
                CREATE TABLE chat_user_profiles(
                    user_id INTEGER PRIMARY KEY,
                    avatar_storage_name TEXT NOT NULL DEFAULT '',
                    avatar_mime TEXT NOT NULL DEFAULT '',
                    updated_at INTEGER NOT NULL DEFAULT 0
                );
                INSERT INTO chat_user_profiles(user_id,avatar_storage_name,avatar_mime,updated_at)
                    VALUES(1,'avatar.png','image/png',1);
                CREATE TABLE chat_roles(
                    role_id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_color TEXT NOT NULL,
                    self_assignable INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE chat_user_roles(user_id INTEGER NOT NULL, role_id INTEGER NOT NULL, assigned_at INTEGER NOT NULL);
                CREATE TABLE chat_user_preferences(user_id INTEGER PRIMARY KEY, sound_autoplay INTEGER NOT NULL DEFAULT 1, updated_at INTEGER NOT NULL DEFAULT 0);
            """)
        patches = [
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
            mock.patch.object(server, "CHAT_WALLPAPER_ROOT", self.wallpaper_root),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_profile_migration_adds_wallpaper_fields_without_dropping_avatar(self):
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
            row = db.execute(
                "SELECT avatar_storage_name,avatar_mime,wallpaper_storage_name,wallpaper_mime,wallpaper_updated_at "
                "FROM chat_user_profiles WHERE user_id=1"
            ).fetchone()
        self.assertEqual(row["avatar_storage_name"], "avatar.png")
        self.assertEqual(row["avatar_mime"], "image/png")
        self.assertEqual(row["wallpaper_storage_name"], "")
        self.assertEqual(row["wallpaper_mime"], "")
        self.assertEqual(row["wallpaper_updated_at"], 0)

    def test_store_replace_and_clear_wallpaper_preserves_other_profile_settings(self):
        source = self.root / "first.png"
        source.write_bytes(PNG_BYTES)
        first = server.chat_store_wallpaper(1, source, "first.png")
        self.assertEqual(first["mime"], "image/png")
        with server.chat_db() as db:
            row = db.execute("SELECT * FROM chat_user_profiles WHERE user_id=1").fetchone()
        first_name = row["wallpaper_storage_name"]
        first_path = self.wallpaper_root / first_name
        self.assertTrue(first_path.is_file())
        self.assertEqual(first_path.stat().st_mode & 0o777, 0o600)

        second_source = self.root / "second.jpg"
        second_source.write_bytes(JPEG_BYTES)
        server.chat_store_wallpaper(1, second_source, "second.jpg")
        with server.chat_db() as db:
            row = db.execute("SELECT * FROM chat_user_profiles WHERE user_id=1").fetchone()
        second_name = row["wallpaper_storage_name"]
        self.assertNotEqual(first_name, second_name)
        self.assertFalse(first_path.exists())
        self.assertTrue((self.wallpaper_root / second_name).is_file())
        self.assertEqual(row["avatar_storage_name"], "avatar.png")

        server.chat_clear_wallpaper(1)
        with server.chat_db() as db:
            row = db.execute("SELECT * FROM chat_user_profiles WHERE user_id=1").fetchone()
        self.assertEqual(row["wallpaper_storage_name"], "")
        self.assertEqual(row["wallpaper_mime"], "")
        self.assertEqual(row["avatar_storage_name"], "avatar.png")
        self.assertFalse((self.wallpaper_root / second_name).exists())

    def test_rejects_unsupported_or_mismatched_wallpaper_files(self):
        source = self.root / "not-an-image.png"
        source.write_text("hello", encoding="utf-8")
        with self.assertRaises(ValueError):
            server.chat_store_wallpaper(1, source, "not-an-image.png")
        with self.assertRaises(ValueError):
            server.chat_store_wallpaper(1, source, "movie.mp4")
        self.assertEqual(list(self.wallpaper_root.iterdir()), [])

    def test_wallpaper_style_requires_valid_private_file_and_builds_cover_background(self):
        source = self.root / "wall.png"
        source.write_bytes(PNG_BYTES)
        server.chat_store_wallpaper(1, source, "wall.png")
        style = server.account_wallpaper_style_for_user(1)
        self.assertIn('id="filed-account-wallpaper"', style)
        self.assertIn("/account/wallpaper-image?v=", style)
        self.assertIn("background-size:cover", style)
        self.assertIn("html body #page{background:transparent!important}", style)
        self.assertIn(".chat-page .chat-shell{background:transparent!important}", style)
        self.assertNotIn(str(self.wallpaper_root), style)

        with server.chat_db() as db:
            db.execute("UPDATE chat_user_profiles SET wallpaper_storage_name='../outside.png' WHERE user_id=1")
        self.assertEqual(server.account_wallpaper_style_for_user(1), "")

    def test_account_page_has_upload_preview_and_remove_controls(self):
        source = self.root / "wall.png"
        source.write_bytes(PNG_BYTES)
        server.chat_store_wallpaper(1, source, "wall.png")
        with mock.patch.object(server, "account_aboutme_candidates", return_value=[]), \
             mock.patch.object(server, "chat_csrf", return_value="csrf"):
            class FakeHandler:
                def respond_page(self, title, body, status=200, headers=None):
                    self.title, self.body, self.status = title, body, status
                def redirect(self, location):
                    self.location = location
            handler = FakeHandler()
            server.Handler.account_page(handler, {"uid": 1}, "token")
        self.assertIn('id="wallpaper"', handler.body)
        self.assertIn('action="/account/wallpaper"', handler.body)
        self.assertIn('name="wallpaper_file"', handler.body)
        self.assertIn('id="account-wallpaper-preview"', handler.body)
        self.assertIn("Remove wallpaper", handler.body)
        self.assertIn("URL.createObjectURL", handler.body)

    def test_upload_handler_saves_one_csrf_protected_image_and_closes_temp_file(self):
        staged = self.wallpaper_root / ".staged-wallpaper"
        staged.write_bytes(PNG_BYTES)
        stream = staged.open("rb+")

        class FakeHandler:
            headers = {"Content-Type": "multipart/form-data; boundary=test"}
            def parse_multipart(self):
                return ({"csrf": "csrf", "action": "upload"}, [("wallpaper_file", "wall.png", stream)])
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "kind": "user"}):
            server.Handler.handle_account_wallpaper(handler, "token")
        self.assertEqual(handler.location, "/account?wallpaper=saved#wallpaper")
        self.assertTrue(stream.closed)
        with server.chat_db() as db:
            row = db.execute("SELECT wallpaper_storage_name,wallpaper_mime FROM chat_user_profiles WHERE user_id=1").fetchone()
        self.assertEqual(row["wallpaper_mime"], "image/png")
        self.assertTrue((self.wallpaper_root / row["wallpaper_storage_name"]).is_file())

    def test_clear_handler_uses_csrf_and_preserves_profile(self):
        source = self.root / "wall.png"
        source.write_bytes(PNG_BYTES)
        server.chat_store_wallpaper(1, source, "wall.png")
        body = urlencode({"csrf": "csrf", "action": "clear"}).encode()

        class FakeHandler:
            headers = {"Content-Type": "application/x-www-form-urlencoded"}
            def read_body(self, _limit):
                return body
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "kind": "user"}):
            server.Handler.handle_account_wallpaper(handler, "token")
        self.assertEqual(handler.location, "/account?wallpaper=cleared#wallpaper")
        with server.chat_db() as db:
            row = db.execute("SELECT avatar_storage_name,wallpaper_storage_name FROM chat_user_profiles WHERE user_id=1").fetchone()
        self.assertEqual(row["avatar_storage_name"], "avatar.png")
        self.assertEqual(row["wallpaper_storage_name"], "")

    def test_bad_csrf_does_not_clear_wallpaper(self):
        source = self.root / "wall.png"
        source.write_bytes(PNG_BYTES)
        server.chat_store_wallpaper(1, source, "wall.png")
        body = urlencode({"csrf": "bad", "action": "clear"}).encode()

        class FakeHandler:
            headers = {"Content-Type": "application/x-www-form-urlencoded"}
            def read_body(self, _limit):
                return body
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "kind": "user"}):
            server.Handler.handle_account_wallpaper(handler, "token")
        self.assertEqual(handler.status, 400)
        with server.chat_db() as db:
            row = db.execute("SELECT wallpaper_storage_name FROM chat_user_profiles WHERE user_id=1").fetchone()
        self.assertTrue(row["wallpaper_storage_name"])


if __name__ == "__main__":
    unittest.main()
