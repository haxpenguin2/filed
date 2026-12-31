import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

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

    def _admin_files_redirect(self, parent):
        self.redirected_to = "/admin/files" + ("?path=" + parent if parent else "")


class CleanTagTests(unittest.TestCase):
    def test_splits_trims_and_dedupes_case_insensitively(self):
        self.assertEqual(server.clean_file_tags(" Work, #important ,work\nTODO;  two   words "),
                         ["Work", "important", "TODO", "two words"])

    def test_empty_input_means_no_tags(self):
        self.assertEqual(server.clean_file_tags(""), [])
        self.assertEqual(server.clean_file_tags(" , ,"), [])

    def test_limits(self):
        with self.assertRaises(ValueError):
            server.clean_file_tags("x" * (server.MAX_FILE_TAG_LENGTH + 1))
        with self.assertRaises(ValueError):
            server.clean_file_tags(",".join("t%d" % i for i in range(server.MAX_FILE_TAGS + 1)))

    def test_chips_escape_html(self):
        markup = server.file_tag_chips_html(['<b>"x"</b>'])
        self.assertNotIn("<b>", markup)
        self.assertIn("file-tag", markup)


class FileTagStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "root"
        self.root.mkdir()
        self.db_path = Path(self.temp.name) / "chat.sqlite3"
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE file_owners(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL);
                CREATE TABLE file_preview_settings(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL, updated_at INTEGER NOT NULL);
                CREATE TABLE chat_files(file_id INTEGER PRIMARY KEY, source_path TEXT NOT NULL DEFAULT '', chat_path TEXT NOT NULL DEFAULT '');
                CREATE TABLE chat_messages(message_id INTEGER PRIMARY KEY, chat_path TEXT NOT NULL DEFAULT '');
                CREATE TABLE chat_user_profiles(user_id INTEGER PRIMARY KEY, aboutme_path TEXT NOT NULL DEFAULT '');
            """)
        for patcher in (mock.patch.object(server, "ROOT", self.root),
                        mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
                        mock.patch.object(server, "ensure_chat_user_profile_columns")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def tags(self):
        with server.chat_db() as db:
            return server.load_file_tags(db)

    def test_set_replace_and_clear(self):
        server.set_file_tags("a.txt", ["One", "Two"])
        self.assertEqual(self.tags(), {"a.txt": ["One", "Two"]})
        server.set_file_tags("a.txt", ["Two", "Three"])
        self.assertEqual(self.tags(), {"a.txt": ["Two", "Three"]})
        server.set_file_tags("a.txt", [])
        self.assertEqual(self.tags(), {})

    def test_tags_follow_rename_and_move_including_folder_contents(self):
        server.set_file_tags("Docs", ["folder"])
        server.set_file_tags("Docs/a.txt", ["inside"])
        server.set_file_tags("Docsx", ["lookalike"])
        server.update_file_owner_prefix(self.root / "Docs", self.root / "Archive" / "Docs2")
        self.assertEqual(self.tags(), {
            "Archive/Docs2": ["folder"], "Archive/Docs2/a.txt": ["inside"], "Docsx": ["lookalike"],
        })

    def test_tags_removed_on_delete_without_touching_lookalikes(self):
        server.set_file_tags("Docs", ["folder"])
        server.set_file_tags("Docs/a.txt", ["inside"])
        server.set_file_tags("Docsx", ["lookalike"])
        server.remove_file_owner_prefix(self.root / "Docs")
        self.assertEqual(self.tags(), {"Docsx": ["lookalike"]})

    def test_snapshot_exposes_tags(self):
        (self.root / "a.txt").write_text("x", encoding="utf-8")
        server.set_file_tags("a.txt", ["red", "blue"])
        snapshot = server.file_browser_directory_snapshot([self.root / "a.txt"], 1)
        self.assertEqual(snapshot["items"]["a.txt"]["tags"], ["red", "blue"])

    def test_handler_saves_tags_for_editable_item(self):
        (self.root / "a.txt").write_text("x", encoding="utf-8")
        handler = FakeHandler({"csrf": "ok", "path": "a.txt", "tags": "Work, Urgent"})
        with mock.patch.object(server, "csrf_for", return_value="ok"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 7}), \
             mock.patch.object(server, "require_file_edit"), \
             mock.patch.object(server, "record_file_activity") as log:
            server.Handler.handle_file_tags(handler, "token")
        self.assertEqual(handler.redirected_to, "/")
        self.assertEqual(self.tags(), {"a.txt": ["Work", "Urgent"]})
        log.assert_called_once()

    def test_handler_rejects_non_owner_and_bad_csrf(self):
        (self.root / "a.txt").write_text("x", encoding="utf-8")
        handler = FakeHandler({"csrf": "ok", "path": "a.txt", "tags": "Work"})
        with mock.patch.object(server, "csrf_for", return_value="ok"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 7}), \
             mock.patch.object(server, "require_file_edit", side_effect=ValueError("not yours")):
            server.Handler.handle_file_tags(handler, "token")
        self.assertEqual(handler.error[2], 400)
        self.assertEqual(self.tags(), {})
        handler = FakeHandler({"csrf": "bad", "path": "a.txt", "tags": "Work"})
        with mock.patch.object(server, "csrf_for", return_value="ok"):
            server.Handler.handle_file_tags(handler, "token")
        self.assertEqual(handler.error[2], 400)
        self.assertEqual(self.tags(), {})

    def test_admin_handler_can_tag_folders(self):
        (self.root / "Docs").mkdir()
        handler = FakeHandler({"csrf": "ok", "path": "Docs", "tags": "Shared"})
        with mock.patch.object(server, "csrf_for", return_value="ok"), \
             mock.patch.object(server, "ADMIN_CONFIG", {"secret": "s"}), \
             mock.patch.object(server, "record_file_activity"):
            server.Handler.handle_file_tags(handler, "admin-token", admin=True)
        self.assertEqual(handler.redirected_to, "/admin/files")
        self.assertEqual(self.tags(), {"Docs": ["Shared"]})


class FileTagRenderTests(unittest.TestCase):
    def test_browser_page_shows_chips_and_edit_form(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "note.txt").write_text("hi", encoding="utf-8")
            (root / "Docs").mkdir()
            tags = {"note.txt": ["Work", "<x>"], "Docs": ["Archive"]}
            items = {k: {"tags": v} for k, v in tags.items()}
            handler = object.__new__(server.Handler)
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "name": "alice"}), \
                 mock.patch.object(server, "file_directory_writable", return_value=True), \
                 mock.patch.object(server, "csrf_for", return_value="csrf"), \
                 mock.patch.object(server, "chat_csrf", return_value="chat-csrf"), \
                 mock.patch.object(server, "chat_emoji_preview_lookup", return_value={}), \
                 mock.patch.object(server, "file_browser_directory_snapshot", return_value={"items": items, "owners": {}}), \
                 mock.patch.object(server, "file_owner_usernames", return_value={}), \
                 mock.patch.object(server, "file_browser_item_permissions", return_value={
                     "note.txt": {"editable": True}, "Docs": {"editable": True}}), \
                 mock.patch.object(server, "file_sort_toolbar", return_value=""), \
                 mock.patch.object(server, "order_directory_entries", side_effect=lambda _d, e: e), \
                 mock.patch.object(server, "file_item_editable", return_value=True), \
                 mock.patch.object(server, "file_tree_deletable_by", return_value=True):
                body = handler.browser_page(root, "token", "", sort_mode="modified")
        self.assertIn('<span class="vc-folder-badge file-tag">Work</span>', body)
        self.assertIn('<span class="vc-folder-badge file-tag">Archive</span>', body)
        self.assertIn("&lt;x&gt;", body)
        self.assertNotIn("<x>", body)
        self.assertIn('action="/tags"', body)
        self.assertIn('value="Work, &lt;x&gt;"', body)


if __name__ == "__main__":
    unittest.main()
