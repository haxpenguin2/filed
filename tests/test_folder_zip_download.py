import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from filed import server


class FolderZipDownloadTests(unittest.TestCase):
    def test_archive_keeps_nested_and_empty_directories_and_skips_hidden_or_private_items(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Project"
            (folder / "nested").mkdir(parents=True)
            (folder / "empty").mkdir()
            (folder / ".hidden-dir").mkdir()
            (folder / "readme.txt").write_text("hello", encoding="utf-8")
            (folder / "nested" / "public.txt").write_text("visible", encoding="utf-8")
            (folder / "nested" / "chat.txt").write_text("private transcript", encoding="utf-8")
            (folder / ".hidden.txt").write_text("hidden", encoding="utf-8")
            outside = root / "outside.txt"
            outside.write_text("outside", encoding="utf-8")
            try:
                (folder / "outside-link.txt").symlink_to(outside)
            except OSError:
                pass

            def access_check(relative, user_id):
                if relative == "Project/nested/chat.txt":
                    raise ValueError("File not found")

            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "require_chat_file_access", side_effect=access_check):
                archive_path = server.create_folder_zip(folder, user_id=42)
            try:
                with zipfile.ZipFile(archive_path) as archive:
                    names = set(archive.namelist())
                    self.assertIn("readme.txt", names)
                    self.assertIn("nested/public.txt", names)
                    self.assertIn("nested/", names)
                    self.assertIn("empty/", names)
                    self.assertNotIn("nested/chat.txt", names)
                    self.assertNotIn(".hidden.txt", names)
                    self.assertFalse(any("hidden" in name for name in names))
                    self.assertEqual(archive.read("nested/public.txt"), b"visible")
            finally:
                archive_path.unlink(missing_ok=True)

    def test_admin_archive_includes_private_chat_files(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "Private"
            folder.mkdir()
            (folder / "chat.txt").write_text("private transcript", encoding="utf-8")
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "require_chat_file_access") as access_check:
                archive_path = server.create_folder_zip(folder, admin=True)
            try:
                with zipfile.ZipFile(archive_path) as archive:
                    self.assertEqual(archive.namelist(), ["chat.txt"])
                    self.assertEqual(archive.read("chat.txt"), b"private transcript")
                access_check.assert_not_called()
            finally:
                archive_path.unlink(missing_ok=True)

    def test_archive_rejects_symlinked_or_out_of_root_folder(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "root"
            root.mkdir()
            outside = Path(temporary) / "outside"
            outside.mkdir()
            (outside / "file.txt").write_text("outside", encoding="utf-8")
            link = root / "link"
            try:
                link.symlink_to(outside, target_is_directory=True)
            except OSError:
                self.skipTest("Directory symlinks are unavailable")
            with mock.patch.object(server, "ROOT", root):
                with self.assertRaises(ValueError):
                    server.create_folder_zip(link)
                with self.assertRaises(ValueError):
                    server.create_folder_zip(outside)

    def test_archive_respects_file_and_byte_safety_limits(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "large"
            folder.mkdir()
            (folder / "payload.bin").write_bytes(b"12345")
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "MAX_FOLDER_ZIP_BYTES", 4):
                with self.assertRaisesRegex(ValueError, "50 GB limit"):
                    server.create_folder_zip(folder, admin=True)


if __name__ == "__main__":
    unittest.main()
