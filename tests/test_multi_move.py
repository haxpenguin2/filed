import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from filed import server


class FakeHandler:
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


def metadata_patches(stack):
    for name in (
        "require_file_edit", "require_file_directory", "update_file_owner_prefix",
        "update_entry_order_after_move", "remap_chat_file_settings",
        "remap_video_watch_progress", "remap_book_reading_progress",
        "record_file_activities",
    ):
        stack.enter_context(mock.patch.object(server, name))


class MultiMoveTests(unittest.TestCase):
    def test_moves_multiple_files_and_folders_and_updates_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            destination = root / "destination"
            source.mkdir()
            destination.mkdir()
            (source / "one.txt").write_text("one", encoding="utf-8")
            (source / "two.txt").write_text("two", encoding="utf-8")
            (source / "Folder").mkdir()
            (source / "Folder" / "inside.txt").write_text("inside", encoding="utf-8")

            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(server, "ROOT", root))
                metadata_patches(stack)
                moved = server.move_file_items(
                    ["source/one.txt", "source/two.txt", "source/Folder"],
                    destination, owner_user_id=42, actor="user:42",
                )

            self.assertEqual(moved, ["destination/one.txt", "destination/two.txt", "destination/Folder"])
            self.assertFalse((source / "one.txt").exists())
            self.assertFalse((source / "two.txt").exists())
            self.assertTrue((destination / "one.txt").is_file())
            self.assertEqual((destination / "two.txt").read_text(encoding="utf-8"), "two")
            self.assertEqual((destination / "Folder" / "inside.txt").read_text(encoding="utf-8"), "inside")

    def test_validates_every_destination_before_moving_any_item(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            destination = root / "destination"
            source.mkdir()
            destination.mkdir()
            (source / "one.txt").write_text("one", encoding="utf-8")
            (source / "two.txt").write_text("two", encoding="utf-8")
            (destination / "two.txt").write_text("already here", encoding="utf-8")

            with mock.patch.object(server, "ROOT", root), \
                    mock.patch.object(server, "require_file_edit"), \
                    mock.patch.object(server, "require_file_directory"):
                with self.assertRaisesRegex(ValueError, "already exists"):
                    server.move_file_items(["source/one.txt", "source/two.txt"], destination, 42)

            self.assertTrue((source / "one.txt").exists())
            self.assertTrue((source / "two.txt").exists())
            self.assertEqual((destination / "two.txt").read_text(encoding="utf-8"), "already here")

    def test_later_filesystem_failure_rolls_back_items_already_moved(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            destination = root / "destination"
            source.mkdir()
            destination.mkdir()
            (source / "one.txt").write_text("one", encoding="utf-8")
            (source / "two.txt").write_text("two", encoding="utf-8")
            real_move = server.move_file_no_replace

            def fail_second_move(original, target):
                if original == source / "two.txt":
                    raise OSError("simulated second move failure")
                return real_move(original, target)

            with mock.patch.object(server, "ROOT", root), \
                    mock.patch.object(server, "require_file_edit"), \
                    mock.patch.object(server, "require_file_directory"), \
                    mock.patch.object(server, "move_file_no_replace", side_effect=fail_second_move):
                with self.assertRaisesRegex(OSError, "simulated second move failure"):
                    server.move_file_items(["source/one.txt", "source/two.txt"], destination, 42)

            self.assertEqual((source / "one.txt").read_text(encoding="utf-8"), "one")
            self.assertEqual((source / "two.txt").read_text(encoding="utf-8"), "two")
            self.assertFalse((destination / "one.txt").exists())
            self.assertFalse((destination / "two.txt").exists())

    def test_partial_metadata_failure_rolls_back_completed_steps_and_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source"
            destination = root / "destination"
            source.mkdir()
            destination.mkdir()
            item = source / "one.txt"
            item.write_text("one", encoding="utf-8")

            with ExitStack() as stack:
                stack.enter_context(mock.patch.object(server, "ROOT", root))
                stack.enter_context(mock.patch.object(server, "require_file_edit"))
                stack.enter_context(mock.patch.object(server, "require_file_directory"))
                owner = stack.enter_context(mock.patch.object(server, "update_file_owner_prefix"))
                order = stack.enter_context(mock.patch.object(server, "update_entry_order_after_move"))
                chat = stack.enter_context(mock.patch.object(server, "remap_chat_file_settings"))
                stack.enter_context(mock.patch.object(
                    server, "remap_video_watch_progress", side_effect=RuntimeError("metadata failure")
                ))
                stack.enter_context(mock.patch.object(server, "remap_book_reading_progress"))
                with self.assertRaisesRegex(RuntimeError, "metadata failure"):
                    server.move_file_items(["source/one.txt"], destination, 42)

            self.assertTrue(item.is_file())
            self.assertFalse((destination / "one.txt").exists())
            self.assertEqual(owner.call_count, 2)
            self.assertEqual(order.call_count, 2)
            self.assertEqual(chat.call_count, 2)
            self.assertEqual(owner.call_args_list[-1].args, (destination / "one.txt", item))
            self.assertEqual(order.call_args_list[-1].args, ("destination/one.txt", "source/one.txt"))
            self.assertEqual(chat.call_args_list[-1].args, ("destination/one.txt", "source/one.txt"))

    def test_rejects_moving_folder_into_itself_or_descendant(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "folder"
            destination = folder / "inside"
            destination.mkdir(parents=True)
            (folder / "file.txt").write_text("x", encoding="utf-8")
            with mock.patch.object(server, "ROOT", root), mock.patch.object(server, "require_file_edit"):
                with self.assertRaisesRegex(ValueError, "itself or one of its subfolders"):
                    server.move_file_items(["folder"], destination, 42)
            self.assertTrue((folder / "file.txt").exists())

    def test_user_move_handler_checks_csrf_and_redirects_with_clipboard_clear_marker(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            destination = root / "destination"
            destination.mkdir()
            handler = FakeHandler([
                ("csrf", "valid"), ("source", "one.txt"), ("source", "two.txt"),
                ("destination", "destination"),
            ])
            with mock.patch.object(server, "ROOT", root), \
                    mock.patch.object(server, "csrf_for", return_value="valid"), \
                    mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
                    mock.patch.object(server, "move_file_items") as move_items:
                server.Handler.handle_user_multi_move(handler, "token")
            move_items.assert_called_once_with(
                ["one.txt", "two.txt"], destination, 42, admin=False, actor="user:42"
            )
            self.assertIn("filed_cut_done=1", handler.redirected_to)
            self.assertIsNone(handler.error)

    def test_bad_csrf_never_calls_move_operation(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "destination").mkdir()
            handler = FakeHandler([
                ("csrf", "bad"), ("source", "one.txt"), ("destination", "destination"),
            ])
            with mock.patch.object(server, "ROOT", root), \
                    mock.patch.object(server, "csrf_for", return_value="valid"), \
                    mock.patch.object(server, "move_file_items") as move_items:
                server.Handler.handle_user_multi_move(handler, "token")
            move_items.assert_not_called()
            self.assertEqual(handler.error[2], 400)

    def test_admin_move_handler_uses_admin_csrf_and_admin_redirect(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            destination = root / "destination"
            destination.mkdir()
            handler = FakeHandler([
                ("csrf", "valid"), ("source", "one.txt"), ("destination", "destination"),
            ])
            with mock.patch.object(server, "ROOT", root), \
                    mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"secret"}), \
                    mock.patch.object(server, "csrf_for", return_value="valid"), \
                    mock.patch.object(server, "move_file_items") as move_items:
                server.Handler.handle_admin_multi_move(handler, "admin-token")
            move_items.assert_called_once_with(
                ["one.txt"], destination, 0, admin=True, actor="admin"
            )
            self.assertIn("/admin/files?path=destination", handler.redirected_to)
            self.assertIn("filed_cut_done=1", handler.redirected_to)
            self.assertIsNone(handler.error)


if __name__ == "__main__":
    unittest.main()
