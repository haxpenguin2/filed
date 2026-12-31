import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


class FakeUploadHandler:
    def __init__(self, fields, files):
        self.multipart = (fields, files)
        self.redirected_to = None
        self.error = None

    def parse_multipart(self):
        return self.multipart

    def redirect(self, location, headers=None):
        self.redirected_to = location

    def _admin_files_redirect(self, parent):
        self.redirected_to = "/admin/files" + ("?path=" + parent if parent and parent != "." else "")

    def respond_page(self, title, body, status=200, headers=None):
        self.error = (title, body, status)


def make_staged_file(directory, name, content):
    path = Path(directory) / ("stage-" + name)
    path.write_bytes(content)
    return path.open("rb")


class MultiFileUploadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "public"
        self.root.mkdir()
        self.parent = self.root / "Shared"
        self.parent.mkdir()
        self.staging = Path(self.temp.name) / "staging"
        self.staging.mkdir()
        self.root_patch = mock.patch.object(server, "ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)

    def test_user_upload_button_handler_accepts_multiple_files(self):
        streams = [
            make_staged_file(self.staging, "one.txt", b"one"),
            make_staged_file(self.staging, "two.txt", b"two"),
        ]
        files = [("file", "one.txt", streams[0]), ("file", "two.txt", streams[1])]
        handler = FakeUploadHandler({"csrf": "valid", "path": "Shared"}, files)
        with mock.patch.object(server, "csrf_for", return_value="valid"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
             mock.patch.object(server, "require_file_directory"), \
             mock.patch.object(server, "assign_file_owner") as assign_owner, \
             mock.patch.object(server, "record_file_activity") as activity:
            server.Handler.handle_upload(handler, "session-token")
        self.assertEqual((self.parent / "one.txt").read_bytes(), b"one")
        self.assertEqual((self.parent / "two.txt").read_bytes(), b"two")
        self.assertEqual(assign_owner.call_count, 2)
        self.assertEqual(activity.call_count, 2)
        self.assertEqual(handler.redirected_to, "/?path=Shared")
        self.assertIsNone(handler.error)

    def test_duplicate_names_abort_the_whole_batch_before_writing(self):
        streams = [
            make_staged_file(self.staging, "same-a.txt", b"first"),
            make_staged_file(self.staging, "same-b.txt", b"second"),
        ]
        with mock.patch.object(server, "assign_file_owner"), mock.patch.object(server, "record_file_activity"):
            with self.assertRaisesRegex(ValueError, "duplicate filenames"):
                server.commit_multiple_uploads(
                    self.parent,
                    [("same.txt", streams[0]), ("same.txt", streams[1])],
                    42,
                    "user:42",
                )
        self.assertFalse((self.parent / "same.txt").exists())
        for stream in streams:
            stream.close()

    def test_existing_destination_aborts_the_whole_batch_before_writing(self):
        (self.parent / "exists.txt").write_text("keep", encoding="utf-8")
        streams = [
            make_staged_file(self.staging, "new.txt", b"new"),
            make_staged_file(self.staging, "exists.txt", b"replace"),
        ]
        with mock.patch.object(server, "assign_file_owner"), mock.patch.object(server, "record_file_activity"):
            with self.assertRaisesRegex(ValueError, "already exists"):
                server.commit_multiple_uploads(
                    self.parent,
                    [("new.txt", streams[0]), ("exists.txt", streams[1])],
                    42,
                    "user:42",
                )
        self.assertFalse((self.parent / "new.txt").exists())
        self.assertEqual((self.parent / "exists.txt").read_text(encoding="utf-8"), "keep")
        for stream in streams:
            stream.close()

    def test_batch_rolls_back_earlier_files_if_a_later_commit_fails(self):
        streams = [
            make_staged_file(self.staging, "first.txt", b"first"),
            make_staged_file(self.staging, "second.txt", b"second"),
        ]
        original_commit = server.commit_uploaded_file
        calls = {"count": 0}

        def fail_second(stream, destination):
            calls["count"] += 1
            if calls["count"] == 2:
                raise OSError("simulated storage failure")
            return original_commit(stream, destination)

        with mock.patch.object(server, "commit_uploaded_file", side_effect=fail_second), \
             mock.patch.object(server, "assign_file_owner"), \
             mock.patch.object(server, "record_file_activity") as activity:
            with self.assertRaisesRegex(OSError, "simulated storage failure"):
                server.commit_multiple_uploads(
                    self.parent,
                    [("first.txt", streams[0]), ("second.txt", streams[1])],
                    42,
                    "user:42",
                )
        self.assertFalse((self.parent / "first.txt").exists())
        self.assertFalse((self.parent / "second.txt").exists())
        activity.assert_not_called()
        for stream in streams:
            stream.close()

    def test_admin_upload_handler_accepts_multiple_files(self):
        streams = [
            make_staged_file(self.staging, "admin-one.txt", b"one"),
            make_staged_file(self.staging, "admin-two.txt", b"two"),
        ]
        files = [("file", "admin-one.txt", streams[0]), ("file", "admin-two.txt", streams[1])]
        handler = FakeUploadHandler({"csrf": "valid", "path": "Shared"}, files)
        with mock.patch.object(server, "ADMIN_CONFIG", {"secret": "admin-secret"}), \
             mock.patch.object(server, "csrf_for", return_value="valid"), \
             mock.patch.object(server, "assign_file_owner") as assign_owner, \
             mock.patch.object(server, "record_file_activity"):
            server.Handler.handle_admin_upload(handler, "admin-token")
        self.assertEqual((self.parent / "admin-one.txt").read_bytes(), b"one")
        self.assertEqual((self.parent / "admin-two.txt").read_bytes(), b"two")
        self.assertEqual(assign_owner.call_count, 2)
        self.assertEqual(handler.redirected_to, "/admin/files?path=Shared")
        self.assertIsNone(handler.error)

    def test_user_and_admin_upload_inputs_enable_multiple_selection(self):
        source = Path(server.__file__).read_text(encoding="utf-8")
        self.assertIn('id="filed-upload-file" class="upload-file-input" type="file" name="file" multiple="multiple"', source)
        self.assertIn('id="admin-upload-file" class="upload-file-input" type="file" name="file" multiple="multiple"', source)


if __name__ == "__main__":
    unittest.main()
