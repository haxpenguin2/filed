import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 24
JPEG_BYTES = b"\xff\xd8\xff" + b"\x00" * 24


class AccountSonaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db_path = self.root / "chat.sqlite3"
        self.sona_root = self.root / "sonas"
        self.sona_root.mkdir()
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL, created_at INTEGER DEFAULT 1);
                INSERT INTO chat_users(user_id,username) VALUES(1,'alice'),(2,'bob');
                CREATE TABLE chat_user_profiles(
                    user_id INTEGER PRIMARY KEY, avatar_storage_name TEXT NOT NULL DEFAULT '',
                    avatar_mime TEXT NOT NULL DEFAULT '', updated_at INTEGER NOT NULL DEFAULT 0);
                INSERT INTO chat_user_profiles(user_id,avatar_storage_name,avatar_mime) VALUES(1,'avatar.png','image/png');
            """)
        for patcher in (mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
                        mock.patch.object(server, "CHAT_SONA_ROOT", self.sona_root)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def source(self, name, data=PNG_BYTES):
        path = self.root / name
        path.write_bytes(data)
        return path

    def row(self, uid=1):
        with server.chat_db() as db:
            return db.execute("SELECT * FROM chat_user_profiles WHERE user_id=?", (uid,)).fetchone()

    def test_migration_adds_sona_columns_and_keeps_avatar(self):
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
        row = self.row()
        self.assertEqual(row["avatar_storage_name"], "avatar.png")
        self.assertEqual(row["sona_storage_name"], "")
        self.assertEqual(row["sona_mime"], "")
        self.assertEqual(row["sona_updated_at"], 0)

    def test_store_replace_and_clear_sona_keeps_other_profile_fields(self):
        server.chat_store_sona(1, self.source("a.png"), "sona.png")
        first = self.row()["sona_storage_name"]
        self.assertTrue((self.sona_root / first).is_file())
        server.chat_store_sona(1, self.source("b.jpg", JPEG_BYTES), "pic.jpg")
        second = self.row()
        self.assertNotEqual(first, second["sona_storage_name"])
        self.assertEqual(second["sona_mime"], "image/jpeg")
        self.assertFalse((self.sona_root / first).exists())
        self.assertEqual(second["avatar_storage_name"], "avatar.png")
        server.chat_clear_sona(1)
        cleared = self.row()
        self.assertEqual(cleared["sona_storage_name"], "")
        self.assertEqual(list(self.sona_root.iterdir()), [])
        self.assertEqual(cleared["avatar_storage_name"], "avatar.png")

    def test_rejects_non_images_and_mismatched_content(self):
        with self.assertRaises(ValueError):
            server.chat_store_sona(1, self.source("fake.png", b"not a png at all"), "fake.png")
        with self.assertRaises(ValueError):
            server.chat_store_sona(1, self.source("clip.mp4", PNG_BYTES), "clip.mp4")
        self.assertEqual(list(self.sona_root.iterdir()), [])

    def test_sona_file_lookup_validates_name_and_symlinks(self):
        self.assertIsNone(server.chat_sona_file(1))
        server.chat_store_sona(1, self.source("a.png"), "a.png")
        found = server.chat_sona_file(1)
        self.assertEqual(found[1], "image/png")
        self.assertEqual(found[0].parent, self.sona_root)
        with server.chat_db() as db:
            db.execute("UPDATE chat_user_profiles SET sona_storage_name='../outside.png' WHERE user_id=1")
        self.assertIsNone(server.chat_sona_file(1))
        self.assertIsNone(server.chat_sona_file(2))

    def test_profile_payload_includes_sona_url_only_when_present(self):
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
        with mock.patch.object(server, "ROOT", self.root), \
             mock.patch.object(server, "chat_role_presentation", return_value={}):
            self.assertEqual(server.chat_user_aboutme_payload(1)["sona_url"], "")
            server.chat_store_sona(1, self.source("a.png"), "a.png")
            url = server.chat_user_aboutme_payload(1)["sona_url"]
        self.assertRegex(url, r"^/chat/sona\?id=1&v=\d+$")
        self.assertNotIn(str(self.sona_root), url)

    def test_account_page_has_cropper_and_assets_are_wired(self):
        markup = server.account_sona_markup("tok", "")
        self.assertIn('action="/account/sona"', markup)
        self.assertIn('name="sona_file"', markup)
        self.assertIn('id="account-sona-canvas"', markup)
        self.assertIn("/assets/sona-crop.js", markup)
        self.assertNotIn("Remove sona", markup)
        self.assertIn("Remove sona", server.account_sona_markup("tok", "/chat/sona?id=1&v=1"))
        src = Path(server.__file__).read_text(encoding="utf-8")
        # Asset URLs carry their cache key at render time (see ASSET_CACHE_KEY),
        # so editing the script alone gives browsers a fresh ?v= URL.
        self.assertIn('perf.version_assets(data.decode("utf-8"), ASSET_CACHE_KEY)', src)
        self.assertIn('"sona-crop.js": "application/javascript; charset=utf-8"', src)
        self.assertIn('parsed.path == "/chat/sona"', src)
        self.assertIn('parsed.path == "/account/sona"', src)
        chat_js = (Path(server.__file__).parent / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn("chat-profile-sona", chat_js)
        self.assertIn("sona_url", chat_js)
        crop_js = (Path(server.__file__).parent / "assets" / "sona-crop.js").read_text(encoding="utf-8")
        # The CSP has no blob: in img-src, so the cropper must load pictures as data URLs.
        self.assertNotIn("createObjectURL", crop_js)
        self.assertIn("readAsDataURL", crop_js)
        css = (Path(server.__file__).parent / "assets" / "site.css").read_text(encoding="utf-8")
        # The profile card body must scroll as a whole so a sona cannot push About Me out of reach.
        self.assertIn("#chat-profile-overlay .chat-profile-card .chat-profile-section", css)
        self.assertIn("overflow-y:auto !important;", css.split("Filed 1.2.185")[1])


if __name__ == "__main__":
    unittest.main()
