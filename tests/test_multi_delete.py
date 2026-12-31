import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from filed import server


class FakeHandler:
    _multi_delete_response = server.Handler._multi_delete_response

    def __init__(self, pairs):
        self.form = urlencode(pairs).encode("utf-8")
        self.redirected_to = None
        self.error = None

    def read_body(self, limit=16 * 1024):
        return self.form

    def redirect(self, location, headers=None):
        self.redirected_to = location

    def respond_page(self, title, body, status=200, headers=None):
        self.error = (title, body, status)


def patched(root, owners):
    return (
        mock.patch.object(server, "ROOT", root),
        mock.patch.object(server, "csrf_for", return_value="ok"),
        mock.patch.object(server, "chat_session_read", return_value={"uid": 42}),
        mock.patch.object(server, "file_ownership_map", return_value=owners),
        mock.patch.object(server, "remove_file_owner_prefix"),
        mock.patch.object(server, "remove_entry_order_path"),
        mock.patch.object(server, "remove_chat_file_settings"),
        mock.patch.object(server, "delete_video_watch_progress"),
        mock.patch.object(server, "delete_book_reading_progress"),
        mock.patch.object(server, "record_file_activities"),
    )


class MultiDeleteTests(unittest.TestCase):
    def test_deletes_files_and_folder_with_contents(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "a.txt").write_text("a")
            (root / "dir" / "sub").mkdir(parents=True)
            (root / "dir" / "sub" / "deep.txt").write_text("d")
            (root / "dir" / ".hidden").write_text("h")
            owners = {"a.txt": 42, "dir": 42, "dir/sub": 42, "dir/sub/deep.txt": 42, "dir/.hidden": 42}
            handler = FakeHandler([("csrf", "ok"), ("current", ""), ("path", "a.txt"), ("path", "dir")])
            ps = patched(root, owners)
            with ps[0], ps[1], ps[2], ps[3], ps[4], ps[5], ps[6], ps[7], ps[8], ps[9] as log, \
                    mock.patch.object(server, "require_file_edit"):
                server.Handler.handle_user_multi_delete(handler, "tok")
            self.assertFalse((root / "a.txt").exists())
            self.assertFalse((root / "dir").exists())
            self.assertEqual(handler.redirected_to, "/")
            self.assertEqual(log.call_count, 1)  # one batched log write
            actions = [entry[0] for entry in log.call_args[0][1]]
            self.assertEqual(actions.count("DELETE_FILE"), 3)
            self.assertEqual(actions.count("DELETE_FOLDER"), 2)

    def test_unowned_folder_is_kept_but_others_still_deleted(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "mine.txt").write_text("m")
            (root / "mixed").mkdir()
            (root / "mixed" / "theirs.txt").write_text("t")
            owners = {"mine.txt": 42, "mixed": 42, "mixed/theirs.txt": 7}
            handler = FakeHandler([("csrf", "ok"), ("path", "mine.txt"), ("path", "mixed")])
            ps = patched(root, owners)
            with ps[0], ps[1], ps[2], ps[3], ps[4], ps[5], ps[6], ps[7], ps[8], ps[9], \
                    mock.patch.object(server, "require_file_edit"):
                server.Handler.handle_user_multi_delete(handler, "tok")
            self.assertFalse((root / "mine.txt").exists())
            self.assertTrue((root / "mixed" / "theirs.txt").exists())
            self.assertEqual(handler.error[2], 400)
            self.assertIn("mixed", handler.error[1])

    def test_bad_csrf_deletes_nothing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "keep.txt").write_text("k")
            handler = FakeHandler([("csrf", "bad"), ("path", "keep.txt")])
            with mock.patch.object(server, "ROOT", root), \
                    mock.patch.object(server, "csrf_for", return_value="ok"):
                server.Handler.handle_user_multi_delete(handler, "tok")
            self.assertTrue((root / "keep.txt").exists())
            self.assertEqual(handler.error[2], 400)

    def test_nested_selection_and_traversal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "root"
            root.mkdir()
            (root / "d").mkdir()
            (root / "d" / "f.txt").write_text("x")
            (Path(temp) / "outside.txt").write_text("o")
            with mock.patch.object(server, "ROOT", root), \
                    mock.patch.object(server, "file_ownership_map", return_value={}), \
                    mock.patch.object(server, "record_file_activities"), \
                    mock.patch.object(server, "remove_file_owner_prefix"), \
                    mock.patch.object(server, "remove_entry_order_path"), \
                    mock.patch.object(server, "remove_chat_file_settings"), \
                    mock.patch.object(server, "delete_video_watch_progress"), \
                    mock.patch.object(server, "delete_book_reading_progress"):
                deleted, errors = server.delete_file_items(["d/f.txt", "d", "../outside.txt"], "admin", admin=True)
            self.assertEqual(deleted, ["d"])
            self.assertEqual(len(errors), 1)
            self.assertTrue((Path(temp) / "outside.txt").exists())


class BatchedLogTests(unittest.TestCase):
    def test_one_sync_for_many_entries(self):
        with tempfile.TemporaryDirectory() as temp:
            manifest = Path(temp)
            with mock.patch.object(server, "MANIFEST_DIR", manifest), \
                    mock.patch.object(server, "ACTIVITY_LOG_PATH", manifest / "log.txt"), \
                    mock.patch.object(server, "sync_logs_activity_file") as sync, \
                    mock.patch.object(server, "mirror_note_activity"):
                server.record_file_activities("admin", [("DELETE_FILE", "f%d" % i, "") for i in range(500)])
            self.assertEqual(sync.call_count, 1)
            self.assertEqual(len((manifest / "log.txt").read_text().splitlines()), 500)


if __name__ == "__main__":
    unittest.main()
