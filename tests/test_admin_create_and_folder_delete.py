import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode
from unittest import mock

from filed import server


class FakeHandler:
    def __init__(self, fields=None, files=None):
        self.body = urlencode(fields or {}).encode("utf-8")
        self.multipart = (fields or {}, files or [])
        self.redirected_to = None
        self.error = None
        self.page = None

    def read_body(self, limit=16 * 1024):
        return self.body

    def parse_multipart(self):
        return self.multipart

    def redirect(self, location, headers=None):
        self.redirected_to = location

    def respond_page(self, title, body, status=200, headers=None):
        self.error = (title, body, status)
        self.page = (title, body, status)

    def _admin_files_redirect(self, parent):
        self.redirect("/admin/files" + ("?path=" + parent if parent and parent != "." else ""))

    def move_destination_folders(self, current_relative, source_relative=None, source_is_folder=False):
        return []


class FolderDeleteTests(unittest.TestCase):
    def test_owner_can_delete_own_folder_tree(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "my-folder"
            folder.mkdir()
            (folder / "inside.txt").write_text("owned", encoding="utf-8")
            handler = FakeHandler({"csrf": "valid", "path": "my-folder"})
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
                 mock.patch.object(server, "file_tree_deletable_by", return_value=True) as can_delete, \
                 mock.patch.object(server, "remove_file_owner_prefix") as remove_owner:
                server.Handler.handle_user_file_delete(handler, "session-token")
            self.assertFalse(folder.exists())
            self.assertEqual(handler.redirected_to, "/")
            can_delete.assert_called_once_with(folder, 42)
            remove_owner.assert_called_once_with(folder)

    def test_user_cannot_delete_folder_with_foreign_contents(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "mixed-folder"
            folder.mkdir()
            foreign = folder / "theirs.txt"
            foreign.write_text("not yours", encoding="utf-8")
            handler = FakeHandler({"csrf": "valid", "path": "mixed-folder"})
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
                 mock.patch.object(server, "file_tree_deletable_by", return_value=False):
                server.Handler.handle_user_file_delete(handler, "session-token")
            self.assertTrue(folder.exists())
            self.assertTrue(foreign.exists())
            self.assertEqual(handler.error[2], 400)

    def test_folder_delete_check_includes_hidden_foreign_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "owned-folder"
            folder.mkdir()
            hidden = folder / ".private-config"
            hidden.write_text("not owned", encoding="utf-8")
            def owner_for(relative):
                return 42 if relative == "owned-folder" else None
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "file_owner", side_effect=owner_for):
                self.assertFalse(server.file_tree_deletable_by(folder, 42))

    def test_bad_csrf_cannot_delete_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "keep"
            folder.mkdir()
            handler = FakeHandler({"csrf": "bad", "path": "keep"})
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "chat_session_read") as session_read:
                server.Handler.handle_user_file_delete(handler, "session-token")
            self.assertTrue(folder.exists())
            self.assertEqual(handler.error[2], 400)
            session_read.assert_not_called()


class AdminFileCreationTests(unittest.TestCase):
    def test_admin_file_browser_has_create_and_upload_controls(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "example.txt").write_text("example", encoding="utf-8")
            (root / "Music").mkdir()
            handler = FakeHandler()
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"admin-secret"}), \
                 mock.patch.object(server, "csrf_for", return_value="admin-csrf"):
                server.Handler.admin_files_page(handler, "admin-token", "")
            body = handler.page[1]
            for text in ("+ Create", "New folder", "New text file", "/admin/files/upload", "/admin/files/upload-folder", "Move up", "Move down", "Date modified", "data-file-select-toggle", "data-file-copy-selected", 'class="file-select-checkbox"', 'id="filed-copy-source-extra"', 'action="/admin/files/playlist-setting"', "Mark as playlist folder"):
                self.assertIn(text, body)
            toolbar_start = body.index('<div class="file-toolbar" id="file-toolbar">')
            sort_start = body.index('class="ops-group ops-sort file-tools"')
            table_start = body.index('<table id="file-list"')
            self.assertLess(toolbar_start, sort_start)
            self.assertLess(sort_start, table_start)
            self.assertEqual(body.count('class="ops-group ops-sort file-tools"'), 1)

    def test_admin_transfer_handler_changes_the_whole_folder_tree(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "public"
            folder = root / "Transfer"
            (folder / "inside").mkdir(parents=True)
            (folder / "inside" / "note.txt").write_text("hi", encoding="utf-8")
            db_path = base / "chat.sqlite3"
            with sqlite3.connect(db_path) as db:
                db.executescript("""
                    CREATE TABLE file_owners(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL);
                    CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL);
                    CREATE TABLE chat_file_settings(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL, updated_at INTEGER NOT NULL);
                    CREATE TABLE chat_file_access(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL, updated_at INTEGER NOT NULL);
                    CREATE TABLE file_preview_settings(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL, updated_at INTEGER NOT NULL);
                    INSERT INTO chat_users(user_id,username) VALUES(42,'alice');
                    INSERT INTO file_owners(relative_path,owner_user_id) VALUES
                        ('Transfer',7),('Transfer/inside',7),('Transfer/inside/note.txt',7);
                """)
            manifest = base / "manifest"
            manifest.mkdir()
            handler = FakeHandler({"csrf": "valid", "path": "Transfer", "owner_user_id": "42"})
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "CHAT_DB_PATH", db_path), \
                 mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"admin-secret"}), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "MANIFEST_DIR", manifest), \
                 mock.patch.object(server, "ACTIVITY_LOG_PATH", manifest / "log.txt"):
                server.Handler.handle_admin_transfer_folder_owner(handler, "admin-token")
            self.assertEqual(handler.redirected_to, "/admin/files")
            with sqlite3.connect(db_path) as db:
                owners = dict(db.execute("SELECT relative_path,owner_user_id FROM file_owners").fetchall())
            self.assertEqual(set(owners.values()), {42})

    def test_admin_can_create_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            handler = FakeHandler({"csrf": "valid", "path": "", "name": "Admin Stuff"})
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"admin-secret"}), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "assign_file_owner") as assign_owner:
                server.Handler.handle_admin_mkdir(handler, "admin-token")
            created = root / "Admin Stuff"
            self.assertTrue(created.is_dir())
            assign_owner.assert_called_once_with(created, 0)
            self.assertEqual(handler.redirected_to, "/admin/files")

    def test_admin_files_context_menu_offers_folder_ownership_transfer(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "public"
            root.mkdir()
            (root / "Shared folder").mkdir()
            db_path = base / "chat.sqlite3"
            with sqlite3.connect(db_path) as db:
                db.execute("CREATE TABLE file_owners(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL)")
                db.execute("CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL)")
                db.execute("INSERT INTO chat_users(user_id,username) VALUES(42,'alice')")
            handler = FakeHandler()
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "CHAT_DB_PATH", db_path), \
                 mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"admin-secret"}), \
                 mock.patch.object(server, "csrf_for", return_value="admin-csrf"):
                server.Handler.admin_files_page(handler, "admin-token", "")
            body = handler.page[1]
            self.assertIn("Transfer ownership", body)
            self.assertIn('action="/admin/files/transfer-owner"', body)
            self.assertIn('value="42">alice</option>', body)

    def test_admin_can_create_text_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            handler = FakeHandler({"csrf": "valid", "path": "", "name": "hello", "content": "hello\nworld"})
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"admin-secret"}), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "assign_file_owner") as assign_owner:
                server.Handler.handle_admin_create_text(handler, "admin-token")
            created = root / "hello.txt"
            self.assertEqual(created.read_text(encoding="utf-8"), "hello\nworld")
            assign_owner.assert_called_once_with(created, 0)
            self.assertEqual(handler.redirected_to, "/admin/files")

    def test_admin_can_upload_folder_tree(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            staged = root / ".folder-upload-stage"
            staged.write_bytes(b"nested content")
            stream = staged.open("r+b")
            handler = FakeHandler(
                {"csrf": "valid", "path": ""},
                [("folder_files", "Music/Albums/track.txt", stream)],
            )
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"admin-secret"}), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "assign_file_owner") as assign_owner:
                server.Handler.handle_admin_folder_upload(handler, "admin-token")
            created = root / "Music" / "Albums" / "track.txt"
            self.assertEqual(created.read_bytes(), b"nested content")
            self.assertTrue((root / "Music" / "Albums").is_dir())
            assigned = [call.args for call in assign_owner.call_args_list]
            self.assertIn((root / "Music", 0), assigned)
            self.assertIn((root / "Music" / "Albums", 0), assigned)
            self.assertIn((created, 0), assigned)
            self.assertEqual(handler.redirected_to, "/admin/files")

    def test_admin_can_upload_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            staged = root / ".upload-stage"
            staged.write_bytes(b"admin upload")
            stream = staged.open("r+b")
            handler = FakeHandler({"csrf": "valid", "path": ""}, [("file", "upload.bin", stream)])
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"admin-secret"}), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "assign_file_owner") as assign_owner:
                server.Handler.handle_admin_upload(handler, "admin-token")
            created = root / "upload.bin"
            self.assertEqual(created.read_bytes(), b"admin upload")
            assign_owner.assert_called_once_with(created, 0)
            self.assertEqual(handler.redirected_to, "/admin/files")


if __name__ == "__main__":
    unittest.main()
