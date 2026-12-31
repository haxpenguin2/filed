import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode
from unittest import mock

from filed import server


class FakeHandler:
    def __init__(self, form):
        self.form = urlencode(form).encode("utf-8")
        self.redirected_to = None
        self.error = None

    def read_body(self, limit=16 * 1024):
        return self.form

    def redirect(self, location, headers=None):
        self.redirected_to = location

    def respond_page(self, title, body, status=200, headers=None):
        self.error = (title, body, status)


class UserFileDeleteTests(unittest.TestCase):
    def test_folder_label_has_space_before_slash(self):
        self.assertEqual(server.folder_display_name("Documents"), "Documents /")

    def test_owner_can_delete_own_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            file_path = root / "notes.txt"
            file_path.write_text("owned", encoding="utf-8")
            handler = FakeHandler({"csrf": "valid", "path": "notes.txt"})
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
                 mock.patch.object(server, "require_file_edit") as require_edit, \
                 mock.patch.object(server, "remove_file_owner_prefix") as remove_owner:
                server.Handler.handle_user_file_delete(handler, "session-token")
            self.assertFalse(file_path.exists())
            self.assertEqual(handler.redirected_to, "/")
            require_edit.assert_called_once_with(file_path, 42)
            remove_owner.assert_called_once_with(file_path)

    def test_non_owner_cannot_delete_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            file_path = root / "someone-elses-file.txt"
            file_path.write_text("keep", encoding="utf-8")
            handler = FakeHandler({"csrf": "valid", "path": file_path.name})
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
                 mock.patch.object(server, "require_file_edit", side_effect=ValueError("not yours")):
                server.Handler.handle_user_file_delete(handler, "session-token")
            self.assertTrue(file_path.exists())
            self.assertIsNotNone(handler.error)
            self.assertEqual(handler.error[2], 400)

    def test_owner_can_delete_own_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            folder = root / "Documents"
            folder.mkdir()
            (folder / "keep.txt").write_text("owned", encoding="utf-8")
            handler = FakeHandler({"csrf": "valid", "path": "Documents"})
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

    def test_bad_csrf_cannot_delete_file(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            file_path = root / "keep.txt"
            file_path.write_text("keep", encoding="utf-8")
            handler = FakeHandler({"csrf": "wrong", "path": file_path.name})
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "chat_session_read") as session_read:
                server.Handler.handle_user_file_delete(handler, "session-token")
            self.assertTrue(file_path.exists())
            self.assertEqual(handler.error[2], 400)
            session_read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
