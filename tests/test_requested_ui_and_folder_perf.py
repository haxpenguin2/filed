import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


class RequestedUIAndFolderPerformanceTests(unittest.TestCase):
    def make_owner_db(self, path, owners):
        with sqlite3.connect(path) as db:
            db.execute(
                "CREATE TABLE file_owners (relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL)"
            )
            db.executemany(
                "INSERT INTO file_owners(relative_path, owner_user_id) VALUES (?, ?)",
                list(owners.items()),
            )

    def test_chat_controls_are_above_messages_and_online_panel_is_user_list_only(self):
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_file_owner", return_value=7):
            panel = server.chat_document_panel_html(
                {"uid": 7, "name": "alice"}, "token", "chat/chat.txt", "/"
            )
        self.assertLess(panel.index('class="chat-action-toolbar"'), panel.index('class="chat-transcript-wrap"'))
        self.assertIn('<div id="chat-online-list" class="chat-online-list"></div>', panel)
        self.assertNotIn('chat-online-title', panel)
        self.assertNotIn('chat-online-count', panel)
        self.assertIn('id="chat-send" class="quiet-button"', panel)
        self.assertIn('id="chat-server-file-close"', panel)

    def test_chat_utility_panels_attach_to_toolbar_and_send_looks_like_a_link(self):
        css = (Path(__file__).parents[1] / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        chat_js = (Path(__file__).parents[1] / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        dock = css.split("/* Filed 1.2.17: chat utility windows", 1)[1]
        self.assertIn("top: 100% !important", dock)
        self.assertIn("border-top: 0 !important", dock)
        self.assertIn("text-decoration: underline !important", dock)
        self.assertIn("if (onlineCount) onlineCount.textContent", chat_js)
        self.assertIn("function syncChatUtilityDock()", chat_js)
        self.assertIn('area.className += " chat-utility-open"', chat_js)

    def test_chat_utility_panels_close_on_outside_click_and_escape(self):
        script = (Path(__file__).parents[1] / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn('document.addEventListener("click"', script)
        self.assertIn('document.addEventListener("keydown"', script)
        self.assertIn('event.key === "Escape"', script)
        self.assertIn('clickedOnUtilityTrigger(target)', script)
        self.assertIn('closeChatUtilityPanels();', script)

    def test_voice_dock_is_full_width_and_anchored_to_viewport_bottom(self):
        css = (Path(__file__).parents[1] / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        voice_js = (Path(__file__).parents[1] / "filed" / "assets" / "voice.js").read_text(encoding="utf-8")
        dock = css.split("/* Filed 1.2.16: persistent voice", 1)[1]
        self.assertIn("left: 0 !important", dock)
        self.assertIn("right: 0 !important", dock)
        self.assertIn("bottom: 0 !important", dock)
        self.assertIn("body.vc-dock-open #page", dock)
        self.assertIn('document.body.className += " vc-dock-open"', voice_js)
        self.assertIn('replace(" vc-dock-open ", " ")', voice_js)
        compact = css.split("/* Filed 1.2.32: the persistent VC dock uses only the space its visible content needs. */", 1)[1]
        self.assertIn("height: auto !important", compact)
        self.assertIn("max-height: none !important", compact)
        self.assertIn("flex-flow: row nowrap !important", compact)
        self.assertIn("overflow-x: auto !important", compact)
        self.assertIn(".vc-note:empty { display: none !important; }", compact)
        self.assertIn("padding-bottom: var(--vc-dock-space, 0px) !important", compact)
        self.assertIn('document.documentElement.style.setProperty("--vc-dock-space", dockHeight + "px")', voice_js)
        self.assertNotIn("padding-bottom: 144px !important", compact)

    def test_file_permissions_use_one_owner_query_and_preserve_hidden_file_rules(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            db_path = root / "chat.sqlite3"
            files_root = root / "files"
            files_root.mkdir()

            owned = files_root / "owned"
            owned.mkdir()
            (owned / "visible.txt").write_text("mine", encoding="utf-8")
            (owned / ".private.txt").write_text("hidden", encoding="utf-8")

            mixed = files_root / "mixed"
            mixed.mkdir()
            (mixed / "foreign.txt").write_text("not mine", encoding="utf-8")

            symlinked = files_root / "symlinked"
            symlinked.mkdir()
            target = files_root / "target.txt"
            target.write_text("target", encoding="utf-8")
            (symlinked / "link.txt").symlink_to(target)

            admin = files_root / "admin"
            admin.mkdir()
            direct_file = files_root / "direct.txt"
            direct_file.write_text("mine", encoding="utf-8")

            self.make_owner_db(db_path, {
                "owned": 7,
                "owned/visible.txt": 7,
                "owned/.private.txt": 9,
                "mixed": 7,
                "mixed/foreign.txt": 9,
                "symlinked": 7,
                "target.txt": 7,
                "admin": 0,
                "direct.txt": 7,
            })

            with mock.patch.object(server, "ROOT", files_root), \
                 mock.patch.object(server, "CHAT_DB_PATH", db_path), \
                 mock.patch.object(server, "chat_user_is_superuser", return_value=False), \
                 mock.patch.object(server, "chat_db", wraps=server.chat_db) as db_context:
                permissions = server.file_browser_item_permissions(
                    [owned, mixed, symlinked, admin, direct_file], 7
                )

            db_context.assert_called_once()
            self.assertTrue(permissions["owned"]["editable"])
            self.assertFalse(permissions["owned"]["deletable"])
            self.assertTrue(permissions["mixed"]["editable"])
            self.assertFalse(permissions["mixed"]["deletable"])
            self.assertTrue(permissions["symlinked"]["editable"])
            self.assertFalse(permissions["symlinked"]["deletable"])
            self.assertFalse(permissions["admin"]["editable"])
            self.assertTrue(permissions["admin"]["writable"])
            self.assertTrue(permissions["direct.txt"]["editable"])
            self.assertTrue(permissions["direct.txt"]["deletable"])

    def test_owned_folder_controls_nested_files_even_with_stale_child_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "files"
            nested = root / "Owned" / "Nested"
            nested.mkdir(parents=True)
            item = nested / "notes.txt"
            item.write_text("editable", encoding="utf-8")
            db_path = base / "chat.sqlite3"
            self.make_owner_db(db_path, {
                "Owned": 42,
                "Owned/Nested": 42,
                "Owned/Nested/notes.txt": 9,
            })
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "CHAT_DB_PATH", db_path):
                self.assertTrue(server.file_item_editable(item, 42))
                self.assertTrue(server.file_directory_writable(nested, 42))
                self.assertFalse(server.file_item_editable(item, 9))

    def test_nested_folder_can_have_its_own_transfer_boundary(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "files"
            nested = root / "Parent" / "Transferred"
            nested.mkdir(parents=True)
            item = nested / "notes.txt"
            item.write_text("new owner", encoding="utf-8")
            db_path = base / "chat.sqlite3"
            self.make_owner_db(db_path, {
                "Parent": 42,
                "Parent/Transferred": 77,
                "Parent/Transferred/notes.txt": 42,
            })
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "CHAT_DB_PATH", db_path):
                self.assertTrue(server.file_item_editable(item, 77))
                self.assertTrue(server.file_directory_writable(nested, 77))
                self.assertFalse(server.file_item_editable(item, 42))

    def test_nearest_owner_boundary_preserves_admin_shared_and_other_user_folders(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            root = base / "files"
            shared = root / "Parent" / "Shared"
            other = root / "Parent" / "OtherUser"
            shared.mkdir(parents=True)
            other.mkdir()
            shared_file = shared / "shared.txt"
            shared_file.write_text("shared", encoding="utf-8")
            other_file = other / "private.txt"
            other_file.write_text("private", encoding="utf-8")
            stale_file = root / "Parent" / "stale.txt"
            stale_file.write_text("parent-owned", encoding="utf-8")
            db_path = base / "chat.sqlite3"
            self.make_owner_db(db_path, {
                "Parent": 42,
                "Parent/Shared": 0,
                "Parent/OtherUser": 77,
                # A stale row must not let Parent's owner take over the
                # explicitly separate folder owned by user 77.
                "Parent/OtherUser/private.txt": 42,
                # Inside a user-owned folder, the folder remains authoritative.
                "Parent/stale.txt": 77,
                # A file directly inside an admin-shared folder retains its
                # own explicit owner if one exists.
                "Parent/Shared/shared.txt": 88,
            })
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "CHAT_DB_PATH", db_path):
                owners = server.file_ownership_map()
                self.assertEqual(server.effective_file_owner("Parent/stale.txt", owners), 42)
                self.assertEqual(server.effective_file_owner("Parent/OtherUser/private.txt", owners), 77)
                self.assertEqual(server.effective_file_owner("Parent/Shared", owners), 0)
                self.assertEqual(server.effective_file_owner("Parent/Shared/shared.txt", owners), 88)
                self.assertTrue(server.file_directory_writable(shared, 9))
                self.assertFalse(server.file_item_editable(shared_file, 9))
                self.assertTrue(server.file_item_editable(other_file, 77))
                self.assertFalse(server.file_item_editable(other_file, 42))

    def test_user_move_destinations_are_filtered_with_one_tree_walk(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            db_path = root / "chat.sqlite3"
            files_root = root / "files"
            (files_root / "mine" / "child").mkdir(parents=True)
            (files_root / "mine" / "child" / "item.txt").write_text("mine", encoding="utf-8")
            (files_root / "mixed").mkdir()
            (files_root / "mixed" / "foreign.txt").write_text("other", encoding="utf-8")
            (files_root / "admin-folder").mkdir()
            (files_root / ".hidden-folder").mkdir()
            self.make_owner_db(db_path, {
                "mine": 7,
                "mine/child": 7,
                "mine/child/item.txt": 7,
                "mixed": 7,
                "mixed/foreign.txt": 9,
                "admin-folder": 0,
            })
            handler = object.__new__(server.Handler)
            with mock.patch.object(server, "ROOT", files_root), \
                 mock.patch.object(server, "CHAT_DB_PATH", db_path), \
                 mock.patch.object(server, "file_directory_writable", side_effect=AssertionError("per-folder walk used")):
                destinations = handler.move_destination_folders("source", owner_user_id=7)

            self.assertEqual(
                destinations,
                [("", "/"), ("admin-folder", "/admin-folder/"),
                 ("mine", "/mine/"), ("mine/child", "/mine/child/"),
                 ("mixed", "/mixed/")],
            )

    def test_large_folder_listing_is_paginated_to_one_hundred_rows(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for number in range(105):
                (root / ("file-%03d.txt" % number)).write_text("x", encoding="utf-8")
            handler = object.__new__(server.Handler)
            common_patches = (
                mock.patch.object(server, "ROOT", root),
                mock.patch.object(server, "chat_session_read", return_value=None),
                mock.patch.object(server, "file_directory_writable", return_value=False),
                mock.patch.object(server, "csrf_for", return_value="csrf"),
                mock.patch.object(server, "chat_csrf", return_value="chat-csrf"),
                mock.patch.object(server, "chat_emoji_preview_lookup", return_value={}),
                mock.patch.object(server, "file_sort_toolbar", return_value=""),
                mock.patch.object(server, "can_access_chat_file", return_value=True),
                mock.patch.object(server, "chat_file_enabled", return_value=False),
                mock.patch.object(server, "is_text_previewable", return_value=False),
                mock.patch.object(server, "inline_text_preview_enabled", return_value=False),
                mock.patch.object(server, "file_browser_item_permissions", return_value={}),
                mock.patch.object(
                    server, "order_directory_entries",
                    side_effect=lambda _directory, entries: sorted(entries, key=lambda item: item.name),
                ),
            )
            for patcher in common_patches:
                patcher.start()
            try:
                first = handler.browser_page(root, "token", "", page_number=1)
                second = handler.browser_page(root, "token", "", page_number=2)
            finally:
                for patcher in reversed(common_patches):
                    patcher.stop()

        self.assertEqual(first.count('<tr class="file-row"'), 100)
        self.assertEqual(second.count('<tr class="file-row"'), 5)
        self.assertIn("Showing 1–100 of 105 · page 1 of 2", first)
        self.assertIn("Showing 101–105 of 105 · page 2 of 2", second)
        self.assertIn('href="/?page=2"', first)
        self.assertIn("file-104.txt", second)

    def test_slow_folder_sizes_never_block_the_listing(self):
        import threading
        import time
        release = threading.Event()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "library").mkdir()
            (root / "library" / "a.bin").write_bytes(b"x" * 2048)
            handler = object.__new__(server.Handler)
            patchers = (
                mock.patch.object(server, "ROOT", root),
                mock.patch.object(server, "chat_session_read", return_value=None),
                mock.patch.object(server, "file_directory_writable", return_value=False),
                mock.patch.object(server, "csrf_for", return_value="csrf"),
                mock.patch.object(server, "chat_csrf", return_value="chat-csrf"),
                mock.patch.object(server, "chat_emoji_preview_lookup", return_value={}),
                mock.patch.object(server, "file_sort_toolbar", return_value=""),
                mock.patch.object(server, "can_access_chat_file", return_value=True),
                mock.patch.object(server, "chat_file_enabled", return_value=False),
                mock.patch.object(server, "is_text_previewable", return_value=False),
                mock.patch.object(server, "inline_text_preview_enabled", return_value=False),
                mock.patch.object(server, "file_browser_item_permissions", return_value={}),
                mock.patch.object(server, "order_directory_entries",
                                  side_effect=lambda _d, entries: sorted(entries, key=lambda item: item.name)),
                mock.patch.object(server, "_directory_content_size_uncached",
                                  side_effect=lambda _d: (release.wait(5), 2048)[1]),
            )
            server.FOLDER_SIZE_CACHE.clear()
            server.FOLDER_SIZE_LAST.clear()
            for patcher in patchers:
                patcher.start()
            try:
                started = time.monotonic()
                first = handler.browser_page(root, "token", "")
                elapsed = time.monotonic() - started
                release.set()
                deadline = time.monotonic() + 3
                second = first
                while 'id="filed-sizes-pending"' in second and time.monotonic() < deadline:
                    time.sleep(0.05)
                    second = handler.browser_page(root, "token", "")
            finally:
                release.set()
                for patcher in reversed(patchers):
                    patcher.stop()
        self.assertLess(elapsed, 2.0)
        self.assertIn('id="filed-sizes-pending"', first)
        self.assertIn("…", first)
        self.assertNotIn('id="filed-sizes-pending"', second)
        self.assertIn("2.0 KB", second)


if __name__ == "__main__":
    unittest.main()
