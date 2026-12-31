import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode
from unittest import mock

from filed import server


class FakeHandler:
    def __init__(self, fields=None):
        self.body = urlencode(fields or {}).encode("utf-8")
        self.redirected_to = None
        self.error = None
        self.page = None

    def read_body(self, limit=64 * 1024):
        return self.body

    def redirect(self, location, headers=None):
        self.redirected_to = location

    def respond_page(self, title, body, status=200, headers=None):
        self.page = (title, body, status)
        self.error = self.page

    def _admin_files_redirect(self, parent):
        self.redirect("/admin/files" + ("?path=" + parent if parent and parent != "." else ""))

    def move_destination_folders(self, current_relative, source_relative=None, source_is_folder=False,
                                 owner_user_id=None):
        return []


class CopyAndFolderSizeTests(unittest.TestCase):
    def test_folder_size_includes_nested_regular_files_and_skips_symlinks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "folder"
            nested = folder / "nested"
            nested.mkdir(parents=True)
            (folder / "one.bin").write_bytes(b"1234")
            (nested / "two.bin").write_bytes(b"567890")
            target = root / "target.bin"
            target.write_bytes(b"not part of the folder")
            (nested / "link.bin").symlink_to(target)

            self.assertEqual(server.directory_content_size(folder), 10)
            self.assertEqual(server.display_size(server.directory_content_size(folder)), "10 B")

    def test_copy_helper_copies_file_and_folder_without_changing_source(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_dir = root / "source"
            nested = source_dir / "nested"
            nested.mkdir(parents=True)
            (source_dir / "readme.txt").write_text("hello", encoding="utf-8")
            (nested / "data.bin").write_bytes(b"payload")
            destination = root / "target"
            destination.mkdir()

            with mock.patch.object(server, "tree_has_chat_associations", return_value=False):
                copied = server.copy_item_no_replace(source_dir, destination / source_dir.name)

            self.assertEqual((copied / "readme.txt").read_text(encoding="utf-8"), "hello")
            self.assertEqual((copied / "nested" / "data.bin").read_bytes(), b"payload")
            self.assertTrue(source_dir.is_dir())

    def test_copy_helper_refuses_to_overwrite_existing_item(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "same.txt"
            source.write_text("source", encoding="utf-8")
            destination = root / "destination"
            destination.mkdir()
            existing = destination / source.name
            existing.write_text("keep me", encoding="utf-8")

            with mock.patch.object(server, "tree_has_chat_associations", return_value=False):
                with self.assertRaisesRegex(ValueError, "already exists"):
                    server.copy_item_no_replace(source, existing)

            self.assertEqual(existing.read_text(encoding="utf-8"), "keep me")

    def test_copy_helper_rejects_symlinks_inside_folders(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            source.mkdir()
            target = root / "target.txt"
            target.write_text("outside", encoding="utf-8")
            (source / "link.txt").symlink_to(target)
            destination = root / "destination"
            destination.mkdir()

            with self.assertRaisesRegex(ValueError, "symbolic links"):
                server.copy_item_no_replace(source, destination / "source")
            self.assertFalse((destination / "source").exists())

    def test_user_can_copy_a_public_file_to_a_writable_folder(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "admin-upload.txt"
            source.write_text("public data", encoding="utf-8")
            destination = root / "destination"
            destination.mkdir()
            handler = FakeHandler({"csrf": "valid", "source": source.name, "destination": "destination"})
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
                 mock.patch.object(server, "require_chat_file_access") as access_check, \
                 mock.patch.object(server, "require_file_directory") as writable_check, \
                 mock.patch.object(server, "tree_has_chat_associations", return_value=False), \
                 mock.patch.object(server, "assign_tree_owner") as assign_owner, \
                 mock.patch.object(server, "record_file_activity") as activity:
                server.Handler.handle_copy(handler, "session-token")

            copied = destination / source.name
            self.assertEqual(copied.read_text(encoding="utf-8"), "public data")
            access_check.assert_called_once_with("admin-upload.txt", 42)
            writable_check.assert_called_once_with(destination, 42)
            assign_owner.assert_called_once_with(copied, 42)
            self.assertEqual(activity.call_args.args[1], "COPY_FILE")
            self.assertEqual(handler.redirected_to, "/?path=destination")

    def test_user_copy_requires_folder_ownership_and_csrf(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "folder"
            source.mkdir()
            (source / "item.txt").write_text("data", encoding="utf-8")
            destination = root / "destination"
            destination.mkdir()
            handler = FakeHandler({"csrf": "valid", "source": "folder", "destination": "destination"})
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
                 mock.patch.object(server, "require_file_edit", side_effect=ValueError("not yours")) as can_edit:
                server.Handler.handle_copy(handler, "session-token")

            can_edit.assert_called_once_with(source, 42)
            self.assertFalse((destination / "folder").exists())
            self.assertEqual(handler.page[2], 400)

    def test_admin_can_copy_file_to_another_folder(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.bin"
            source.write_bytes(b"admin copy")
            destination = root / "destination"
            destination.mkdir()
            handler = FakeHandler({"csrf": "valid", "source": "source.bin", "destination": "destination"})
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"secret"}), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "tree_has_chat_associations", return_value=False), \
                 mock.patch.object(server, "assign_tree_owner") as assign_owner, \
                 mock.patch.object(server, "record_file_activity") as activity:
                server.Handler.handle_admin_file_copy(handler, "admin-token")

            copied = destination / source.name
            self.assertEqual(copied.read_bytes(), b"admin copy")
            assign_owner.assert_called_once_with(copied, 0)
            self.assertEqual(activity.call_args.args[1], "COPY_FILE")
            self.assertEqual(handler.redirected_to, "/admin/files?path=destination")

    def test_normal_browser_shows_copy_for_public_files_and_paste_control(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "public.txt").write_text("shared", encoding="utf-8")
            (root / "folder").mkdir()
            handler = object.__new__(server.Handler)
            patches = (
                mock.patch.object(server, "ROOT", root),
                mock.patch.object(server, "chat_session_read", return_value={"uid": 42}),
                mock.patch.object(server, "file_directory_writable", return_value=True),
                mock.patch.object(server, "csrf_for", return_value="csrf"),
                mock.patch.object(server, "chat_csrf", return_value="chat-csrf"),
                mock.patch.object(server, "chat_emoji_preview_lookup", return_value={}),
                mock.patch.object(server, "file_sort_toolbar", return_value=""),
                mock.patch.object(server, "file_browser_directory_snapshot", return_value={
                    "owners": {},
                    "items": {
                        "public.txt": {"chat": False, "private": False, "preview": False},
                        "folder": {"chat": False, "private": False, "preview": False},
                    },
                }),
                mock.patch.object(server, "file_browser_item_permissions", return_value={
                    "public.txt": {"editable": False},
                    "folder": {"editable": False},
                }),
                mock.patch.object(server, "is_voice_directory", return_value=False),
                mock.patch.object(server, "can_access_chat_file", return_value=True),
                mock.patch.object(server, "chat_file_enabled", return_value=False),
                mock.patch.object(server, "is_text_previewable", return_value=False),
                mock.patch.object(server, "inline_text_preview_enabled", return_value=False),
                mock.patch.object(server, "order_directory_entries", side_effect=lambda _directory, entries: entries),
            )
            for patcher in patches:
                patcher.start()
            try:
                body = handler.browser_page(root, "token", "")
            finally:
                for patcher in reversed(patches):
                    patcher.stop()

            self.assertIn('action="/copy"', body)
            self.assertIn('id="filed-paste-form"', body)
            self.assertIn('class="menu-action-button file-copy-action"', body)
            self.assertIn('Download as ZIP', body)
            self.assertIn('/download-folder?path=folder', body)

    def test_copy_and_owner_assignment_failure_removes_staged_copy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.txt"
            source.write_text("source", encoding="utf-8")
            destination = root / "copy.txt"
            with mock.patch.object(server, "tree_has_chat_associations", return_value=False), \
                 mock.patch.object(server, "assign_tree_owner", side_effect=RuntimeError("db unavailable")):
                with self.assertRaisesRegex(RuntimeError, "db unavailable"):
                    server.copy_item_with_owner(source, destination, 42)
            self.assertFalse(destination.exists())

    def test_admin_browser_exposes_copy_paste_and_recursive_folder_size(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Folder"
            folder.mkdir()
            (folder / "large.bin").write_bytes(b"x" * 2048)
            handler = FakeHandler()
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"secret"}), \
                 mock.patch.object(server, "csrf_for", return_value="csrf"), \
                 mock.patch.object(server, "file_browser_directory_snapshot", return_value={
                     "owners": {"Folder": 0}, "items": {}
                 }):
                server.Handler.admin_files_page(handler, "admin-token", "")

            body = handler.page[1]
            self.assertIn('action="/admin/files/copy"', body)
            self.assertIn('id="filed-paste-form"', body)
            self.assertIn('class="menu-action-button file-copy-action"', body)
            self.assertIn("Download as ZIP", body)
            self.assertIn("/admin/download-folder?path=Folder", body)
            self.assertIn("2.0 KB", body)


class NonBlockingFolderSizeTests(unittest.TestCase):
    def setUp(self):
        server.FOLDER_SIZE_CACHE.clear()
        server.FOLDER_SIZE_LAST.clear()

    def test_small_folders_are_exact_on_first_paint(self):
        import time
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "f"
            folder.mkdir()
            (folder / "a.bin").write_bytes(b"x" * 123)
            size, current = server.directory_content_size_nonblocking(folder, time.monotonic() + 1.0)
            self.assertEqual((size, current), (123, True))

    def test_slow_folder_does_not_block_the_page_and_is_filled_in_later(self):
        import threading
        import time
        release = threading.Event()
        original = server._directory_content_size_uncached

        def slow(directory):
            release.wait(5)
            return 777

        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary) / "big"
            folder.mkdir()
            server._directory_content_size_uncached = slow
            try:
                started = time.monotonic()
                size, current = server.directory_content_size_nonblocking(folder, time.monotonic() + 0.05)
                self.assertLess(time.monotonic() - started, 1.0)
                self.assertEqual((size, current), (None, False))
                release.set()
                for _ in range(100):
                    size, current = server.directory_content_size_nonblocking(folder, time.monotonic() + 0.05)
                    if current:
                        break
                    time.sleep(0.02)
                self.assertEqual((size, current), (777, True))
                # After invalidation the old value is shown instantly while it recounts.
                server.FOLDER_SIZE_CACHE.clear()
                release.clear()
                size, current = server.directory_content_size_nonblocking(folder, time.monotonic())
                self.assertEqual(size, 777)
            finally:
                server._directory_content_size_uncached = original
                release.set()

    def test_listing_marks_pending_sizes_for_the_browser_to_refresh(self):
        source = (Path(__file__).parents[1] / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertEqual(source.count('id="filed-sizes-pending"'), 2)
        self.assertEqual(source.count("directory_content_size_nonblocking(item, size_deadline)"), 2)


if __name__ == "__main__":
    unittest.main()
