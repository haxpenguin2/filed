import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode
from unittest import mock

from filed import server


class FakeHandler:
    def __init__(self, pairs):
        self.body = urlencode(pairs)
        self.redirected_to = None
        self.page = None

    def read_body(self, limit=64 * 1024):
        return self.body.encode("utf-8")

    def redirect(self, location, headers=None):
        self.redirected_to = location

    def respond_page(self, title, body, status=200, headers=None):
        self.page = (title, body, status)

    def _admin_files_redirect(self, parent):
        self.redirected_to = "/admin/files" + ("?path=" + parent if parent and parent != "." else "")


class PlaylistFolderTests(unittest.TestCase):
    def test_mark_and_unmark_playlist_folder_uses_hidden_owned_marker(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Music"
            folder.mkdir()
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "assign_tree_owner") as assign_owner, \
                 mock.patch.object(server, "remove_file_owner_prefix") as remove_owner:
                self.assertTrue(server.set_playlist_folder(folder, True, 42))
                marker = folder / server.PLAYLIST_MARKER_NAME
                self.assertTrue(marker.is_file())
                self.assertTrue(server.is_playlist_folder(folder))
                assign_owner.assert_called_once_with(marker, 42)
                self.assertTrue(server.set_playlist_folder(folder, False, 42))
                self.assertFalse(marker.exists())
                self.assertFalse(server.is_playlist_folder(folder))
                remove_owner.assert_called_once_with(marker)

    def test_playlist_tracks_include_nested_audio_but_skip_hidden_and_non_audio(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Music"
            nested = folder / "Albums" / "One"
            nested.mkdir(parents=True)
            (folder / "01-first.mp3").write_bytes(b"mp3")
            (nested / "02-second.flac").write_bytes(b"flac")
            (folder / "cover.jpg").write_bytes(b"image")
            (folder / ".private.mp3").write_bytes(b"hidden")
            (folder / server.PLAYLIST_MARKER_NAME).write_text("v1", encoding="utf-8")
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "chat_file_enabled", return_value=False), \
                 mock.patch.object(server, "require_chat_file_access"):
                tracks = server.playlist_audio_tracks(folder, 42)
            self.assertEqual([track["name"] for track in tracks], [
                "Albums/One/02-second.flac", "01-first.mp3"
            ])
            self.assertTrue(all(track["path"].startswith("Music/") for track in tracks))

    def test_playlist_player_has_native_seek_audio_and_loop_shuffle_controls(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Music"
            folder.mkdir()
            (folder / "song.ogg").write_bytes(b"audio")
            (folder / server.PLAYLIST_MARKER_NAME).write_text("v1", encoding="utf-8")
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "chat_file_enabled", return_value=False), \
                 mock.patch.object(server, "require_chat_file_access"):
                body = server.playlist_player_html(folder, 42)
            for expected in (
                'id="filed-playlist"', 'data-playlist-audio', 'data-playlist-seek', 'data-playlist-volume', 'data-playlist-filter', 'data-playlist-prev',
                'data-playlist-next', 'data-playlist-repeat', 'data-playlist-shuffle',
                'audio.addEventListener("ended"', 'return repeat === "all" ? 0 : -1',
                'repeat === "all" && tracks.length === 1',
                '"/media?path=" + encodeURIComponent(track.path)',
            ):
                with self.subTest(expected=expected):
                    self.assertIn(expected, body)

    def test_playlist_setting_post_checks_csrf_and_folder_ownership(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Music"
            folder.mkdir()
            handler = FakeHandler([
                ("csrf", "valid"), ("path", "Music"), ("enabled", "1")
            ])
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
                 mock.patch.object(server, "require_file_edit") as require_edit, \
                 mock.patch.object(server, "assign_tree_owner"), \
                 mock.patch.object(server, "record_file_activity") as activity:
                server.Handler.handle_playlist_setting(handler, "token")
            require_edit.assert_called_once_with(folder, 42)
            self.assertTrue(server.is_playlist_folder(folder))
            self.assertEqual(handler.redirected_to, "/")
            self.assertEqual(activity.call_args.args[1], "MARK_PLAYLIST_FOLDER")

    def test_admin_playlist_setting_is_available_and_logged(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Music"
            folder.mkdir()
            handler = FakeHandler([
                ("csrf", "valid"), ("path", "Music"), ("enabled", "1")
            ])
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "ADMIN_CONFIG", {"secret": "secret"}), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "is_voice_directory", return_value=False), \
                 mock.patch.object(server, "assign_tree_owner"), \
                 mock.patch.object(server, "record_file_activity") as activity:
                server.Handler.handle_admin_playlist_setting(handler, "admin-token")
            self.assertTrue(server.is_playlist_folder(folder))
            self.assertEqual(handler.redirected_to, "/admin/files")
            self.assertEqual(activity.call_args.args[1], "MARK_PLAYLIST_FOLDER")

    def test_file_browser_shows_playlist_context_action_and_multi_select_controls(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "Music").mkdir()
            (root / "song.mp3").write_bytes(b"audio")
            handler = object.__new__(server.Handler)
            patches = (
                mock.patch.object(server, "ROOT", root),
                mock.patch.object(server, "chat_session_read", return_value={"uid": 42}),
                mock.patch.object(server, "file_directory_writable", return_value=True),
                mock.patch.object(server, "csrf_for", return_value="csrf"),
                mock.patch.object(server, "chat_csrf", return_value="chat-csrf"),
                mock.patch.object(server, "chat_emoji_preview_lookup", return_value={}),
                mock.patch.object(server, "file_browser_directory_snapshot", return_value={
                    "owners": {},
                    "items": {
                        "Music": {"chat": False, "private": False, "preview": False, "accessible": True},
                        "song.mp3": {"chat": False, "private": False, "preview": False, "accessible": True},
                    },
                }),
                mock.patch.object(server, "file_browser_item_permissions", return_value={
                    "Music": {"editable": True, "deletable": True, "writable": True},
                    "song.mp3": {"editable": True, "deletable": True, "writable": False},
                }),
                mock.patch.object(server, "is_voice_directory", return_value=False),
                mock.patch.object(server, "file_owner_usernames", return_value={}),
                mock.patch.object(server, "file_owner_display_name", return_value="Alice"),
                mock.patch.object(server, "effective_file_owner", return_value=42),
                mock.patch.object(server, "directory_content_size", return_value=0),
                mock.patch.object(server, "is_text_previewable", return_value=False),
                mock.patch.object(server, "order_directory_entries", side_effect=lambda _directory, items: items),
            )
            for patcher in patches:
                patcher.start()
            try:
                body = handler.browser_page(root, "token", "")
            finally:
                for patcher in reversed(patches):
                    patcher.stop()
            self.assertIn('action="/playlist-setting"', body)
            self.assertIn("Mark as playlist folder", body)
            self.assertIn('class="file-select-checkbox"', body)
            self.assertIn('data-file-select-toggle', body)
            self.assertIn('data-file-copy-selected', body)
            self.assertIn('data-file-cut-selected', body)
            self.assertIn('data-file-select-cuttable="yes"', body)
            self.assertIn('data-move-action="/move-multi"', body)
            # The checkbox must live inside the name cell, never in its own column.
            self.assertNotIn('file-select-col', body)
            self.assertIn('<thead><tr><th>Name</th>', body)
            self.assertIn('id="filed-copy-source-extra"', body)
            toolbar_start = body.index('<div class="file-toolbar" id="file-toolbar">')
            sort_start = body.index('class="ops-group ops-sort file-tools"')
            table_start = body.index('<table id="file-list"')
            self.assertLess(toolbar_start, sort_start)
            self.assertLess(sort_start, table_start)
            self.assertEqual(body.count('class="ops-group ops-sort file-tools"'), 1)


class MultiCopyTests(unittest.TestCase):
    def test_multiple_files_copy_as_one_batch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "one.txt").write_text("one", encoding="utf-8")
            (root / "two.txt").write_text("two", encoding="utf-8")
            destination = root / "destination"
            destination.mkdir()
            pairs = [
                ("csrf", "valid"), ("source", "one.txt"), ("source", "two.txt"),
                ("destination", "destination"),
            ]
            handler = FakeHandler(pairs)
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
                 mock.patch.object(server, "require_chat_file_access"), \
                 mock.patch.object(server, "require_file_directory"), \
                 mock.patch.object(server, "tree_has_chat_associations", return_value=False), \
                 mock.patch.object(server, "assign_tree_owner"), \
                 mock.patch.object(server, "record_file_activity") as activity:
                server.Handler.handle_copy(handler, "token")
            self.assertEqual((destination / "one.txt").read_text(encoding="utf-8"), "one")
            self.assertEqual((destination / "two.txt").read_text(encoding="utf-8"), "two")
            self.assertEqual(activity.call_count, 2)
            self.assertEqual(handler.redirected_to, "/?path=destination")

    def test_batch_copy_rolls_back_earlier_items_if_a_later_copy_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            first = root / "one.txt"
            second = root / "two.txt"
            first.write_text("one", encoding="utf-8")
            second.write_text("two", encoding="utf-8")
            destination = root / "destination"
            destination.mkdir()
            handler = FakeHandler([
                ("csrf", "valid"), ("source", "one.txt"), ("source", "two.txt"),
                ("destination", "destination"),
            ])
            def copy_then_fail(source, target, owner_id):
                if Path(source).name == "two.txt":
                    raise OSError("disk full")
                Path(target).write_text(Path(source).read_text(encoding="utf-8"), encoding="utf-8")
                return Path(target)
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
                 mock.patch.object(server, "require_chat_file_access"), \
                 mock.patch.object(server, "require_file_directory"), \
                 mock.patch.object(server, "tree_has_chat_associations", return_value=False), \
                 mock.patch.object(server, "copy_item_with_owner", side_effect=copy_then_fail), \
                 mock.patch.object(server, "remove_file_owner_prefix"):
                server.Handler.handle_copy(handler, "token")
            self.assertFalse((destination / "one.txt").exists())
            self.assertFalse((destination / "two.txt").exists())
            self.assertEqual(handler.page[2], 400)

    def test_batch_copy_rejects_duplicate_destination_names_before_copying(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            one_dir = root / "one"
            two_dir = root / "two"
            one_dir.mkdir()
            two_dir.mkdir()
            (one_dir / "same.txt").write_text("one", encoding="utf-8")
            (two_dir / "same.txt").write_text("two", encoding="utf-8")
            destination = root / "destination"
            destination.mkdir()
            handler = FakeHandler([
                ("csrf", "valid"), ("source", "one/same.txt"), ("source", "two/same.txt"),
                ("destination", "destination"),
            ])
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
                 mock.patch.object(server, "require_chat_file_access"), \
                 mock.patch.object(server, "require_file_directory"), \
                 mock.patch.object(server, "tree_has_chat_associations", return_value=False), \
                 mock.patch.object(server, "copy_item_with_owner") as copy_item:
                server.Handler.handle_copy(handler, "token")
            copy_item.assert_not_called()
            self.assertEqual(handler.page[2], 400)

    def test_admin_multiple_copy_accepts_repeated_source_fields(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "one.txt").write_text("one", encoding="utf-8")
            (root / "two.txt").write_text("two", encoding="utf-8")
            destination = root / "destination"
            destination.mkdir()
            handler = FakeHandler([
                ("csrf", "valid"), ("source", "one.txt"), ("source", "two.txt"),
                ("destination", "destination"),
            ])
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "ADMIN_CONFIG", {"secret": "secret"}), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "tree_has_chat_associations", return_value=False), \
                 mock.patch.object(server, "assign_tree_owner"), \
                 mock.patch.object(server, "record_file_activity") as activity:
                server.Handler.handle_admin_file_copy(handler, "admin-token")
            self.assertEqual((destination / "one.txt").read_text(encoding="utf-8"), "one")
            self.assertEqual((destination / "two.txt").read_text(encoding="utf-8"), "two")
            self.assertEqual(activity.call_count, 2)
            self.assertEqual(handler.redirected_to, "/admin/files?path=destination")

    def test_admin_multi_copy_rolls_back_if_a_later_item_fails(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "one.txt").write_text("one", encoding="utf-8")
            (root / "two.txt").write_text("two", encoding="utf-8")
            destination = root / "destination"
            destination.mkdir()
            handler = FakeHandler([
                ("csrf", "valid"), ("source", "one.txt"), ("source", "two.txt"),
                ("destination", "destination"),
            ])

            def copy_then_fail(source, target, owner_id):
                if Path(source).name == "two.txt":
                    raise OSError("disk full")
                Path(target).write_text(Path(source).read_text(encoding="utf-8"), encoding="utf-8")
                return Path(target)

            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "ADMIN_CONFIG", {"secret": "secret"}), \
                 mock.patch.object(server, "csrf_for", return_value="valid"), \
                 mock.patch.object(server, "tree_has_chat_associations", return_value=False), \
                 mock.patch.object(server, "copy_item_with_owner", side_effect=copy_then_fail), \
                 mock.patch.object(server, "remove_file_owner_prefix"):
                server.Handler.handle_admin_file_copy(handler, "admin-token")
            self.assertFalse((destination / "one.txt").exists())
            self.assertFalse((destination / "two.txt").exists())
            self.assertEqual(handler.page[2], 400)


if __name__ == "__main__":
    unittest.main()
