import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from filed import server


class SharedFolderAndMetadataTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.base / "public"
        self.root.mkdir()
        self.manifest = self.base / "manifest"
        self.log_path = self.manifest / "log.txt"
        self.order_path = self.manifest / "entry-order.json"
        patchers = [
            mock.patch.object(server, "ROOT", self.root),
            mock.patch.object(server, "MANIFEST_DIR", self.manifest),
            mock.patch.object(server, "ACTIVITY_LOG_PATH", self.log_path),
            mock.patch.object(server, "ENTRY_ORDER_PATH", self.order_path),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_admin_created_folder_is_writable_by_any_registered_user(self):
        shared = self.root / "Shared"
        shared.mkdir()
        (shared / "created-by-another-user.txt").write_text("shared", encoding="utf-8")
        with mock.patch.object(server, "file_owner", return_value=0), \
             mock.patch.object(server, "file_tree_owned_by", return_value=False) as owned:
            self.assertTrue(server.file_directory_writable(shared, 42))
            server.require_file_directory(shared, 42)
        owned.assert_not_called()

    def test_non_admin_folder_still_requires_ownership(self):
        private = self.root / "Private"
        private.mkdir()
        with mock.patch.object(server, "file_owner", return_value=77), \
             mock.patch.object(server, "file_tree_owned_by", return_value=False):
            self.assertFalse(server.file_directory_writable(private, 42))
            with self.assertRaises(ValueError):
                server.require_file_directory(private, 42)

    def test_activity_log_appends_timestamped_entries_and_sanitizes_lines(self):
        server.record_file_activity("user:42", "UPLOAD_FILE", "Docs/a.txt", "line one\nline two")
        server.record_file_activity("admin", "CREATE_FOLDER", "Shared")
        content = server.read_file_activity()
        self.assertIn("user:42 | UPLOAD_FILE | Docs/a.txt | line one line two", content)
        self.assertIn("admin | CREATE_FOLDER | Shared", content)
        self.assertEqual(len(content.splitlines()), 2)

    def test_manual_order_persists_and_moves_items_across_file_folder_types(self):
        (self.root / "A-folder").mkdir()
        (self.root / "a.txt").write_text("a", encoding="utf-8")
        (self.root / "b.txt").write_text("b", encoding="utf-8")
        entries = [item for item in self.root.iterdir()]
        initial = server.order_directory_entries(self.root, entries)
        self.assertEqual([item.name for item in initial], ["A-folder", "a.txt", "b.txt"])

        self.assertTrue(server.reorder_directory_entry(self.root, "b.txt", "up"))
        after_one = server.order_directory_entries(self.root, entries)
        self.assertEqual([item.name for item in after_one], ["A-folder", "b.txt", "a.txt"])

        self.assertTrue(server.reorder_directory_entry(self.root, "b.txt", "up"))
        after_two = server.order_directory_entries(self.root, entries)
        self.assertEqual([item.name for item in after_two], ["b.txt", "A-folder", "a.txt"])

        # The order is persisted to disk and survives a fresh read.
        self.assertTrue(self.order_path.is_file())
        self.assertEqual(server.order_directory_entries(self.root, entries), after_two)


    def test_drag_order_can_insert_before_and_after_any_visible_item(self):
        for name in ("A", "B", "C"):
            (self.root / name).write_text(name, encoding="utf-8")
        self.assertTrue(server.reorder_directory_entry_position(self.root, "C", "A", "before"))
        items = server.order_directory_entries(self.root, list(self.root.iterdir()))
        self.assertEqual([item.name for item in items], ["C", "A", "B"])
        self.assertTrue(server.reorder_directory_entry_position(self.root, "A", "B", "after"))
        items = server.order_directory_entries(self.root, list(self.root.iterdir()))
        self.assertEqual([item.name for item in items], ["C", "B", "A"])

    def test_drag_order_rejects_hidden_or_missing_names(self):
        (self.root / "visible.txt").write_text("x", encoding="utf-8")
        with self.assertRaises(ValueError):
            server.reorder_directory_entry_position(self.root, ".hidden", "visible.txt", "before")
        with self.assertRaises(ValueError):
            server.reorder_directory_entry_position(self.root, "visible.txt", "missing.txt", "after")

    def test_text_display_reads_utf8_and_marks_truncated_files(self):
        path = self.root / "document.txt"
        path.write_text("hello\nworld", encoding="utf-8")
        self.assertEqual(server.read_text_for_display(path), "hello\nworld")
        self.assertIn("Preview truncated", server.read_text_for_display(path, max_bytes=5))


    def test_general_utf8_text_files_can_be_edited(self):
        path = self.root / "notes.md"
        path.write_text("# hello\nworld", encoding="utf-8")
        self.assertEqual(server.read_text_file_for_edit(path), "# hello\nworld")
        server.write_text_file_in_place(path, "# updated\ntext")
        self.assertEqual(path.read_text(encoding="utf-8"), "# updated\ntext")

    def test_non_text_files_are_rejected_by_editor(self):
        path = self.root / "binary.dat"
        path.write_bytes(b"\x00\x01\x02")
        with self.assertRaises(ValueError):
            server.read_text_file_for_edit(path)

    def test_text_preview_html_is_escaped(self):
        handler = object.__new__(server.Handler)
        rendered = handler.preview_body("note.html", "text/html", "/media", "/download", "/", text_content="<script>alert(1)</script>")
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", rendered)
        self.assertNotIn("<script>alert(1)</script>", rendered)

    def test_text_editor_has_save_status_wrap_and_file_actions(self):
        path = self.root / "notes.md"
        path.write_text("# hello", encoding="utf-8")
        handler = object.__new__(server.Handler)
        rendered = handler.text_editor_body(path, "notes.md", "csrf-token", "/edit", "/")
        for expected in ("text-file-editor-area", "text-editor-status", "text-editor-wrap", "Preview", "Download"):
            self.assertIn(expected, rendered)
        self.assertNotIn("Ctrl+S saves", rendered)
        self.assertNotIn("text-editor-hint", rendered)

    def test_user_drag_reorder_endpoint_allows_shared_folder_ordering(self):
        shared = self.root / "Shared"
        shared.mkdir()
        (shared / "a.txt").write_text("a", encoding="utf-8")
        (shared / "b.txt").write_text("b", encoding="utf-8")

        class FakeHandler:
            def __init__(self):
                self.body = urlencode({
                    "csrf": "valid", "path": "Shared/b.txt",
                    "target": "Shared/a.txt", "position": "before",
                }).encode("utf-8")
                self.redirected_to = None
                self.error = None

            def read_body(self, limit=16384):
                return self.body

            def redirect(self, location, headers=None):
                self.redirected_to = location

            def respond_page(self, title, body, status=200, headers=None):
                self.error = (title, body, status)

        handler = FakeHandler()
        with mock.patch.object(server, "csrf_for", return_value="valid"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
             mock.patch.object(server, "file_directory_writable", return_value=True):
            server.Handler.handle_user_reorder_position(handler, "session-token")

        ordered = server.order_directory_entries(shared, list(shared.iterdir()))
        self.assertEqual([item.name for item in ordered], ["b.txt", "a.txt"])
        self.assertEqual(handler.redirected_to, "/?path=Shared")
        self.assertIsNone(handler.error)

    def test_sort_links_offer_manual_and_modified_views(self):
        user_toolbar = server.file_sort_toolbar("Shared Folder", "modified")
        self.assertIn("Date modified (newest first)", user_toolbar)
        self.assertIn("ops-group ops-sort", user_toolbar)
        self.assertNotIn('class="file-sort-toolbar"', user_toolbar)
        self.assertIn("/?path=Shared+Folder", user_toolbar)
        self.assertIn("sort=modified", user_toolbar)
        admin_toolbar = server.file_sort_toolbar("Shared Folder", "manual", admin=True)
        self.assertIn("/admin/files?path=Shared+Folder", admin_toolbar)
        self.assertIn("ops-group ops-sort", admin_toolbar)

    def test_order_metadata_follows_renames_and_moves(self):
        old_folder = self.root / "Old"
        new_folder = self.root / "New"
        old_folder.mkdir()
        new_folder.mkdir()
        (old_folder / "item.txt").write_text("x", encoding="utf-8")
        with server.MANIFEST_LOCK:
            server._write_entry_order_locked({"": ["Old", "New"], "Old": ["item.txt"]})
        server.update_entry_order_after_move("Old", "New/Old")
        data = server._read_entry_order_locked()
        self.assertEqual(data[""], ["New"])
        self.assertEqual(data["New/Old"], ["item.txt"])
        server.remove_entry_order_path("New/Old")
        self.assertNotIn("New/Old", server._read_entry_order_locked())

    def test_user_folder_upload_can_add_files_inside_admin_owned_folder(self):
        shared = self.root / "Shared"
        shared.mkdir()
        staged = self.base / "stage-upload.txt"
        staged.write_text("shared upload", encoding="utf-8")
        stream = staged.open("r+b")

        class FakeMultipartHandler:
            def __init__(self):
                self.redirected_to = None
                self.error = None

            def parse_multipart(self):
                return ({"csrf": "valid", "path": "Shared"},
                        [("folder_files", "Nested/item.txt", stream)])

            def redirect(self, location, headers=None):
                self.redirected_to = location

            def respond_page(self, title, body, status=200, headers=None):
                self.error = (title, body, status)

        handler = FakeMultipartHandler()

        def owner_for(relative):
            return 0 if relative == "Shared" else None

        with mock.patch.object(server, "file_owner", side_effect=owner_for), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
             mock.patch.object(server, "csrf_for", return_value="valid"), \
             mock.patch.object(server, "MANIFEST_DIR", self.manifest), \
             mock.patch.object(server, "ACTIVITY_LOG_PATH", self.log_path), \
             mock.patch.object(server, "assign_file_owner") as assign_owner:
            server.Handler.handle_folder_upload(handler, "session-token")

        uploaded = shared / "Nested" / "item.txt"
        self.assertTrue(uploaded.is_file())
        self.assertEqual(uploaded.read_text(encoding="utf-8"), "shared upload")
        self.assertEqual(handler.redirected_to, "/?path=Shared")
        self.assertIsNone(handler.error)
        assigned = [call.args for call in assign_owner.call_args_list]
        self.assertIn((shared / "Nested", 42), assigned)
        self.assertIn((uploaded, 42), assigned)
        log = self.log_path.read_text(encoding="utf-8")
        self.assertIn("CREATE_FOLDER | Shared/Nested", log)
        self.assertIn("UPLOAD_FILE | Shared/Nested/item.txt", log)


    def test_folder_upload_does_not_claim_existing_unmarked_subfolders_in_shared_area(self):
        shared = self.root / "Shared"
        nested = shared / "Existing"
        nested.mkdir(parents=True)
        staged = self.base / "stage-existing-upload.txt"
        staged.write_text("still shared", encoding="utf-8")
        stream = staged.open("r+b")

        class FakeMultipartHandler:
            def __init__(self):
                self.redirected_to = None
                self.error = None

            def parse_multipart(self):
                return ({"csrf": "valid", "path": "Shared"},
                        [("folder_files", "Existing/item.txt", stream)])

            def redirect(self, location, headers=None):
                self.redirected_to = location

            def respond_page(self, title, body, status=200, headers=None):
                self.error = (title, body, status)

        handler = FakeMultipartHandler()
        with mock.patch.object(server, "file_directory_writable", return_value=True), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
             mock.patch.object(server, "csrf_for", return_value="valid"), \
             mock.patch.object(server, "MANIFEST_DIR", self.manifest), \
             mock.patch.object(server, "ACTIVITY_LOG_PATH", self.log_path), \
             mock.patch.object(server, "assign_file_owner") as assign_owner:
            server.Handler.handle_folder_upload(handler, "session-token")

        self.assertTrue((nested / "item.txt").is_file())
        self.assertEqual(handler.redirected_to, "/?path=Shared")
        self.assertIsNone(handler.error)
        self.assertEqual([call.args for call in assign_owner.call_args_list], [
            (nested / "item.txt", 42),
        ])


class ReorderHandlerTests(unittest.TestCase):
    def test_user_reorder_requires_csrf_and_writable_parent(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "public"
            root.mkdir()
            (root / "a.txt").write_text("a", encoding="utf-8")
            (root / "b.txt").write_text("b", encoding="utf-8")

            class FakeHandler:
                def __init__(self):
                    self.body = urlencode({"csrf": "valid", "path": "b.txt", "direction": "up"}).encode()
                    self.redirected_to = None
                    self.error = None

                def read_body(self, limit=16384):
                    return self.body

                def redirect(self, location, headers=None):
                    self.redirected_to = location

                def respond_page(self, title, body, status=200, headers=None):
                    self.error = (title, body, status)

            handler = FakeHandler()
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
                 mock.patch.object(server, "file_directory_writable", return_value=True), \
                 mock.patch.object(server, "MANIFEST_DIR", Path(temp) / "manifest"), \
                 mock.patch.object(server, "ENTRY_ORDER_PATH", Path(temp) / "manifest" / "order.json"), \
                 mock.patch.object(server, "ACTIVITY_LOG_PATH", Path(temp) / "manifest" / "log.txt"):
                server.Handler.handle_user_reorder(handler, "session-token")
            self.assertEqual(handler.redirected_to, "/")
            self.assertIsNone(handler.error)
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "MANIFEST_DIR", Path(temp) / "manifest"), \
                 mock.patch.object(server, "ENTRY_ORDER_PATH", Path(temp) / "manifest" / "order.json"):
                ordered = server.order_directory_entries(root, list(root.iterdir()))
            self.assertEqual([item.name for item in ordered], ["b.txt", "a.txt"])


if __name__ == "__main__":
    unittest.main()
