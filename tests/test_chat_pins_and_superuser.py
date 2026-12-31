import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urlencode, urlparse

from filed import server


SCHEMA = """
CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE UNIQUE);
CREATE TABLE chat_roles(role_id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_color TEXT NOT NULL,
    allow_avatar INTEGER NOT NULL, can_moderate INTEGER NOT NULL, created_at INTEGER NOT NULL,
    role_image_storage_name TEXT NOT NULL DEFAULT '', role_image_mime TEXT NOT NULL DEFAULT '');
CREATE TABLE chat_user_roles(user_id INTEGER NOT NULL, role_id INTEGER NOT NULL, assigned_at INTEGER NOT NULL,
    PRIMARY KEY(user_id, role_id));
CREATE TABLE chat_user_profiles(user_id INTEGER PRIMARY KEY, avatar_storage_name TEXT NOT NULL DEFAULT '',
    avatar_mime TEXT NOT NULL DEFAULT '', updated_at INTEGER NOT NULL DEFAULT 0,
    aboutme_path TEXT NOT NULL DEFAULT '', name_color_override TEXT NOT NULL DEFAULT '',
    theme_colors TEXT NOT NULL DEFAULT '', display_name TEXT NOT NULL DEFAULT '',
    display_name_enabled INTEGER NOT NULL DEFAULT 0);
CREATE TABLE chat_messages(message_id INTEGER PRIMARY KEY, chat_path TEXT NOT NULL, sender_name TEXT NOT NULL,
    sender_key TEXT NOT NULL, body TEXT NOT NULL, file_id TEXT);
CREATE TABLE chat_pins(message_id INTEGER PRIMARY KEY, chat_path TEXT NOT NULL, pinned_by TEXT NOT NULL DEFAULT '',
    pinned_at INTEGER NOT NULL DEFAULT 0,
    FOREIGN KEY(message_id) REFERENCES chat_messages(message_id) ON DELETE CASCADE);
CREATE TABLE file_owners(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL);
INSERT INTO chat_users VALUES(1,'alice');
INSERT INTO chat_users VALUES(2,'bob');
INSERT INTO chat_users VALUES(3,'carol');
INSERT INTO chat_roles VALUES(1,'Mod','#ffffff',0,1,1,'','');
INSERT INTO chat_user_roles VALUES(3,1,1);
INSERT INTO chat_messages VALUES(10,'chat/chat.txt','bob','u:2','first message',NULL);
INSERT INTO chat_messages VALUES(11,'chat/chat.txt','bob','u:2','second message',NULL);
INSERT INTO chat_messages VALUES(12,'chat/chat.txt','carol','u:3','third message',NULL);
"""


class SuperuserAndPinTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "chat.sqlite3"
        with closing(sqlite3.connect(self.db_path)) as connection:
            with connection as db:
                db.executescript(SCHEMA)
        self.files = self.root / "files"
        self.files.mkdir()
        self.patches = [
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
            mock.patch.object(server, "ROOT", self.files),
            mock.patch.dict(os.environ, {}, clear=False),
        ]
        for patch in self.patches:
            patch.start()
        # Superusers must now be named explicitly; there is no built-in default account.
        os.environ["FILED_SUPERUSERS"] = "alice"
        server.SUPERUSER_CACHE.clear()

    def tearDown(self):
        server.SUPERUSER_CACHE.clear()
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    # --- superuser -----------------------------------------------------
    def test_no_one_is_superuser_unless_configured(self):
        # Regression: releases up to 1.2.198 hardcoded "alice" as admin, so anyone who read the
        # source could register that name and take over. There must be no implicit superuser.
        os.environ.pop("FILED_SUPERUSERS", None)
        server.SUPERUSER_CACHE.clear()
        self.assertEqual(server.configured_superusers(), set())
        for user_id in (1, 2, 3):
            self.assertFalse(server.chat_user_is_superuser(user_id))

    def test_explicitly_configured_superuser_works_and_others_are_not(self):
        self.assertTrue(server.chat_user_is_superuser(1))
        self.assertFalse(server.chat_user_is_superuser(2))
        self.assertFalse(server.chat_user_is_superuser(None))
        self.assertFalse(server.chat_user_is_superuser(0))

    def test_superuser_list_can_be_changed_or_disabled(self):
        os.environ["FILED_SUPERUSERS"] = "Bob, carol"
        server.SUPERUSER_CACHE.clear()
        self.assertFalse(server.chat_user_is_superuser(1))
        self.assertTrue(server.chat_user_is_superuser(2))
        self.assertTrue(server.chat_user_is_superuser(3))
        os.environ["FILED_SUPERUSERS"] = ""
        self.assertFalse(server.chat_user_is_superuser(1))

    def test_superuser_can_moderate_without_a_role(self):
        self.assertTrue(server.chat_user_can_moderate(1))
        self.assertFalse(server.chat_user_can_moderate(2))
        self.assertTrue(server.chat_user_can_moderate(3))  # normal moderator role still works

    def test_superuser_can_edit_move_and_delete_other_peoples_files(self):
        folder = self.files / "bobs"
        folder.mkdir()
        (folder / "a.txt").write_text("x", encoding="utf-8")
        (folder / ".hidden").write_text("y", encoding="utf-8")
        loose = self.files / "loose.txt"
        loose.write_text("z", encoding="utf-8")
        with sqlite3.connect(self.db_path) as db:
            db.executemany("INSERT INTO file_owners VALUES(?,?)",
                           [("bobs", 2), ("bobs/a.txt", 2), ("bobs/.hidden", 2), ("loose.txt", 2)])
        self.assertTrue(server.file_item_editable(loose, 1))
        self.assertTrue(server.file_directory_writable(folder, 1))
        self.assertFalse(server.file_item_editable(loose, 3))
        self.assertFalse(server.file_directory_writable(folder, 3))
        self.assertFalse(server.file_item_editable(self.files, 1))  # the shared root is never editable
        permissions = server.file_browser_item_permissions([folder, loose], 1)
        for item in ("bobs", "loose.txt"):
            self.assertTrue(permissions[item]["editable"])
            self.assertTrue(permissions[item]["deletable"])
        self.assertTrue(permissions["bobs"]["writable"])
        # A regular user still cannot delete someone else's files.
        deleted, errors = server.delete_file_items(["loose.txt"], "user:3", 3)
        self.assertEqual(deleted, [])
        self.assertEqual(len(errors), 1)
        self.assertTrue(loose.exists())
        # Alice deletes both a file and a whole folder owned by bob, user-side (admin=False).
        with mock.patch.object(server, "record_file_activities"), \
             mock.patch.object(server, "remove_file_owner_prefix"), \
             mock.patch.object(server, "remove_entry_order_path"), \
             mock.patch.object(server, "remove_chat_file_settings"), \
             mock.patch.object(server, "delete_video_watch_progress"), \
             mock.patch.object(server, "delete_book_reading_progress"):
            deleted, errors = server.delete_file_items(["loose.txt", "bobs"], "user:1", 1)
        self.assertEqual(errors, [])
        self.assertCountEqual(deleted, ["loose.txt", "bobs"])
        self.assertFalse(loose.exists())
        self.assertFalse(folder.exists())

    def test_superuser_cannot_delete_the_shared_root(self):
        deleted, errors = server.delete_file_items([""], "user:1", 1)
        self.assertEqual(deleted, [])

    # --- pins ----------------------------------------------------------
    def make_handler(self, body):
        encoded = urlencode(body).encode()
        return SimpleNamespace(read_body=lambda _limit: encoded, headers={}, sent=[])

    def post_pin(self, uid, name, fields, owner=None):
        handler = self.make_handler(fields)
        captured = {}

        def fake_json(_handler, payload, status=200):
            captured["payload"], captured["status"] = payload, status
        session = {"uid": uid, "name": name, "key": "u:%d" % uid}
        handler.cookies = lambda: {server.CHAT_COOKIE_NAME: "token"}
        with mock.patch.object(server, "chat_session_read", return_value=session), \
             mock.patch.object(server, "chat_csrf_ok", return_value=True), \
             mock.patch.object(server, "require_chat_file_access"), \
             mock.patch.object(server, "chat_file_owner", return_value=owner), \
             mock.patch.object(server, "chat_json", side_effect=fake_json):
            server.chat_handle_post(handler, urlparse("/chat/pin"))
        return captured["payload"], captured["status"]

    def test_moderators_and_superuser_can_pin_several_messages(self):
        for message_id in (10, 11, 12):
            payload, status = self.post_pin(1, "alice", {"message_id": message_id, "pin": "1"})
            self.assertEqual(status, 200, payload)
        self.assertEqual({pin["id"] for pin in payload["pins"]}, {10, 11, 12})
        self.assertEqual(payload["pins"][0]["pinned_by"], "alice")
        # Moderator role (carol) can pin too; pinning twice keeps one row.
        payload, status = self.post_pin(3, "carol", {"message_id": 10, "pin": "1"})
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["pins"]), 3)

    def test_regular_users_cannot_pin(self):
        payload, status = self.post_pin(2, "bob", {"message_id": 10, "pin": "1"})
        self.assertEqual(status, 400)
        self.assertFalse(payload["ok"])
        with closing(sqlite3.connect(self.db_path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM chat_pins").fetchone()[0], 0)

    def test_chat_file_owner_can_pin(self):
        payload, status = self.post_pin(2, "bob", {"message_id": 11, "pin": "1"}, owner=2)
        self.assertEqual(status, 200)
        self.assertEqual([pin["id"] for pin in payload["pins"]], [11])

    def test_unpin_removes_only_that_message(self):
        self.post_pin(1, "alice", {"message_id": 10, "pin": "1"})
        self.post_pin(1, "alice", {"message_id": 11, "pin": "1"})
        payload, status = self.post_pin(1, "alice", {"message_id": 10, "pin": "0"})
        self.assertEqual(status, 200)
        self.assertEqual([pin["id"] for pin in payload["pins"]], [11])

    def test_cannot_pin_missing_message_or_past_the_limit(self):
        payload, status = self.post_pin(1, "alice", {"message_id": 999, "pin": "1"})
        self.assertEqual(status, 400)
        with mock.patch.object(server, "CHAT_MAX_PINS", 2):
            self.post_pin(1, "alice", {"message_id": 10, "pin": "1"})
            self.post_pin(1, "alice", {"message_id": 11, "pin": "1"})
            payload, status = self.post_pin(1, "alice", {"message_id": 12, "pin": "1"})
        self.assertEqual(status, 400)
        self.assertIn("up to 2", payload["error"])

    def test_deleting_a_pinned_message_removes_its_pin(self):
        self.post_pin(1, "alice", {"message_id": 10, "pin": "1"})
        with mock.patch.object(server, "remove_chat_line", return_value=True), \
             mock.patch.object(server, "chat_log_path_for", return_value=self.root / "chat.txt"):
            server.chat_delete_message("chat/chat.txt", 10)
        with server.chat_db() as db:
            self.assertEqual(server.chat_pins_payload(db, "chat/chat.txt"), [])

    def test_pins_payload_is_scoped_per_chat_and_shortens_long_bodies(self):
        with sqlite3.connect(self.db_path) as db:
            db.execute("INSERT INTO chat_messages VALUES(20,'chat/other.txt','bob','u:2',?,NULL)", ("word " * 100,))
            db.execute("INSERT INTO chat_pins VALUES(20,'chat/other.txt','alice',5)")
            db.execute("INSERT INTO chat_pins VALUES(10,'chat/chat.txt','alice',6)")
        with server.chat_db() as db:
            main = server.chat_pins_payload(db, "chat/chat.txt")
            other = server.chat_pins_payload(db, "chat/other.txt")
        self.assertEqual([pin["id"] for pin in main], [10])
        self.assertEqual([pin["id"] for pin in other], [20])
        self.assertLessEqual(len(other[0]["body"]), 200)

    def test_schema_and_frontend_wiring(self):
        source = Path(server.__file__).read_text(encoding="utf-8")
        self.assertIn("CREATE TABLE IF NOT EXISTS chat_pins", source)
        script = (Path(server.__file__).parent / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn('"/chat/pin"', script)
        self.assertIn("chat-pin-message", script)
        self.assertIn("renderPins(data.pins", script)


if __name__ == "__main__":
    unittest.main()
