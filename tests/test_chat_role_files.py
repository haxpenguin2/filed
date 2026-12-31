import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from filed import server


class ChatRoleFilesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "chat.sqlite3"
        self.roles_root = self.root / "chat" / "roles"
        with closing(sqlite3.connect(self.db_path)) as connection:
            with connection as db:
                db.executescript("""
                    CREATE TABLE chat_roles (
                        role_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                        name_color TEXT NOT NULL DEFAULT '#d8d8d8',
                        allow_avatar INTEGER NOT NULL DEFAULT 0,
                        can_moderate INTEGER NOT NULL DEFAULT 0,
                        created_at INTEGER NOT NULL,
                        role_image_storage_name TEXT NOT NULL DEFAULT '',
                        role_image_mime TEXT NOT NULL DEFAULT '',
                        self_assignable INTEGER NOT NULL DEFAULT 0
                    );
                    INSERT INTO chat_roles(name,name_color,allow_avatar,can_moderate,created_at,self_assignable)
                    VALUES('Community Helper','#58a6ff',1,0,100,1);
                """)
        self.patches = [
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
            mock.patch.object(server, "CHAT_ROLE_FILES_ROOT", self.roles_root),
            mock.patch.object(server, "ADMIN_CONFIG", {"secret": "test-secret"}),
            mock.patch.object(server, "csrf_for", return_value="test-csrf"),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def test_existing_roles_are_written_as_individual_readable_files(self):
        server.chat_sync_role_files()
        files = list(self.roles_root.glob("role-*.json"))
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0].name, "role-1-community-helper.json")
        data = json.loads(files[0].read_text(encoding="utf-8"))
        self.assertEqual(data["name"], "Community Helper")
        self.assertTrue(data["permissions"]["allow_avatar"])
        self.assertTrue(data["self_assignable"])
        self.assertEqual(files[0].stat().st_mode & 0o777, 0o644)
        self.assertEqual(self.roles_root.stat().st_mode & 0o777, 0o755)

    def test_role_rename_updates_file_name_without_touching_unrelated_files(self):
        server.chat_sync_role_files()
        unrelated = self.roles_root / "notes.txt"
        unrelated.write_text("keep me", encoding="utf-8")
        with server.chat_db() as db:
            db.execute("UPDATE chat_roles SET name='Community Guide' WHERE role_id=1")
        server.chat_sync_role_files()
        self.assertTrue((self.roles_root / "role-1-community-guide.json").is_file())
        self.assertFalse((self.roles_root / "role-1-community-helper.json").exists())
        self.assertEqual(unrelated.read_text(encoding="utf-8"), "keep me")

    def test_admin_create_role_file_registers_runtime_role_and_json_file(self):
        class FakeHandler:
            def read_body(self, _limit):
                return (b"csrf=test-csrf&role_name=Event+Host&role_color=%23aabbcc&"
                        b"allow_avatar=1&self_assignable=1")

            def redirect(self, location):
                self.location = location

            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        server.chat_admin_role_file_create(handler, "admin-token")
        self.assertEqual(handler.location, "/admin/chat/roles/files")
        with server.chat_db() as db:
            role = db.execute("SELECT role_id,self_assignable FROM chat_roles WHERE name='Event Host'").fetchone()
        self.assertIsNotNone(role)
        role_file = self.roles_root / ("role-%d-event-host.json" % int(role["role_id"]))
        data = json.loads(role_file.read_text(encoding="utf-8"))
        self.assertEqual(data["color"], "#aabbcc")
        self.assertTrue(data["permissions"]["allow_avatar"])
        self.assertTrue(data["self_assignable"])

    def test_directory_page_lists_role_files_and_creation_form(self):
        server.chat_sync_role_files()

        class FakeHandler:
            def respond_page(self, title, body, status=200, headers=None):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        server.chat_admin_roles_files_page(handler, "admin-token")
        self.assertEqual(handler.title, "chat / roles /")
        self.assertIn("role-1-community-helper.json", handler.body)
        self.assertIn('action="/admin/chat/roles/files/create"', handler.body)
        self.assertIn("New role file", handler.body)

    def test_role_directory_rejects_symlinks(self):
        self.roles_root.parent.mkdir(parents=True, exist_ok=True)
        self.roles_root.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(OSError):
            server.chat_sync_role_files()


if __name__ == "__main__":
    unittest.main()
