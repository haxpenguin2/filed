import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


class FolderOwnerVisibilityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "chat.sqlite3"
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL);
                CREATE TABLE file_owners(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL);
                INSERT INTO chat_users(user_id,username) VALUES(1,'alice'),(2,'bob');
            """)
        self.patches = [
            mock.patch.object(server, "ROOT", self.root),
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
        ]
        for patcher in self.patches:
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.temp.cleanup)

    def test_inventory_shows_effective_owner_and_nested_overrides(self):
        for path in ("alice-folder", "alice-folder/nested", "alice-folder/shared", "alice-folder/shared/bobs"):
            (self.root / path).mkdir(parents=True, exist_ok=True)
        with server.chat_db() as db:
            db.executemany(
                "INSERT INTO file_owners(relative_path,owner_user_id) VALUES(?,?)",
                [("alice-folder", 1), ("alice-folder/shared", 0), ("alice-folder/shared/bobs", 2)],
            )
        records, truncated = server.folder_owner_inventory()
        by_path = {record["path"]: record["owner"] for record in records}
        self.assertFalse(truncated)
        self.assertEqual(by_path["alice-folder"], "alice")
        self.assertEqual(by_path["alice-folder/nested"], "alice")
        self.assertEqual(by_path["alice-folder/shared"], "Shared")
        self.assertEqual(by_path["alice-folder/shared/bobs"], "bob")

    def test_owner_labels_distinguish_shared_unassigned_system_and_users(self):
        names = {1: "alice"}
        self.assertEqual(server.file_owner_display_name(1, names), "alice")
        self.assertEqual(server.file_owner_display_name(0, names), "Shared")
        self.assertEqual(server.file_owner_display_name(-1, names), "System")
        self.assertEqual(server.file_owner_display_name(None, names), "Unassigned")
        self.assertEqual(server.file_owner_display_name(99, names), "Unknown account (#99)")

    def test_admin_inventory_page_lists_paths_and_owners(self):
        folder = self.root / "alice-folder"
        folder.mkdir()
        with server.chat_db() as db:
            db.execute("INSERT INTO file_owners(relative_path,owner_user_id) VALUES('alice-folder',1)")

        class FakeHandler:
            def respond_page(self, title, body, status=200, headers=None):
                self.title = title
                self.body = body
                self.status = status

        handler = FakeHandler()
        server.Handler.admin_folder_owners_page(handler, "admin-token")
        self.assertEqual(handler.title, "Folder owners")
        self.assertIn("/alice-folder /", handler.body)
        self.assertIn("alice", handler.body)
        self.assertIn("/admin/files?path=alice-folder", handler.body)

    def test_user_and_admin_folder_rows_show_effective_owner(self):
        source = (Path(__file__).parents[1] / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertGreaterEqual(source.count('<th class="file-owner-col">Owner</th>'), 2)
        self.assertIn('class="file-owner-col">%s</td>', source)
        self.assertIn('file_owner_display_name(owner_id, file_owner_names)', source)
        self.assertIn('href="/admin/folder-owners"', source)


if __name__ == "__main__":
    unittest.main()
