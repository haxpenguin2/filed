import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from filed import server


class ZipExtractionTests(unittest.TestCase):
    def make_zip(self, path, entries, compression=zipfile.ZIP_STORED):
        with zipfile.ZipFile(path, "w", compression=compression) as archive:
            for name, data in entries:
                archive.writestr(name, data)

    def test_extracts_nested_files_into_new_sibling_folder(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "Project.zip"
            self.make_zip(archive_path, [
                ("README.txt", "hello"),
                ("src/main.py", "print('hi')"),
                ("empty/", ""),
            ])
            folder_name, count = server.extract_zip_safely(archive_path)
            self.assertEqual(folder_name, "Project")
            self.assertEqual(count, 2)
            self.assertEqual((root / "Project/README.txt").read_text(), "hello")
            self.assertEqual((root / "Project/src/main.py").read_text(), "print('hi')")
            self.assertTrue((root / "Project/empty").is_dir())

    def test_extracts_desktop_zip_dot_segments_and_hidden_metadata(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "DesktopExport.zip"
            self.make_zip(archive_path, [
                ("./", ""),
                ("./Project/", ""),
                ("./Project/README.txt", "hello"),
                ("./Project/.DS_Store", "metadata"),
                ("./Project/.gitignore", "cache/\n"),
                ("./Project/src/./main.py", "print('hi')"),
            ], compression=zipfile.ZIP_DEFLATED)
            folder_name, count = server.extract_zip_safely(archive_path)
            self.assertEqual(folder_name, "DesktopExport")
            self.assertEqual(count, 4)
            self.assertEqual((root / "DesktopExport/Project/README.txt").read_text(), "hello")
            self.assertEqual((root / "DesktopExport/Project/.DS_Store").read_text(), "metadata")
            self.assertEqual((root / "DesktopExport/Project/.gitignore").read_text(), "cache/\n")
            self.assertEqual((root / "DesktopExport/Project/src/main.py").read_text(), "print('hi')")

    def clear_zip_filename_utf8_flag(self, path, header_kind):
        data = bytearray(path.read_bytes())
        if header_kind == "central":
            signature = b"PK\x01\x02"
            flags_offset = 8
        elif header_kind == "local":
            signature = b"PK\x03\x04"
            flags_offset = 6
        else:
            raise AssertionError("unknown ZIP header kind")
        index = data.find(signature)
        if index < 0:
            raise AssertionError("ZIP header not found")
        offset = index + flags_offset
        flags = int.from_bytes(data[offset:offset + 2], "little")
        if not (flags & 0x800):
            raise AssertionError("test archive did not mark its Unicode filename as UTF-8")
        data[offset:offset + 2] = (flags & ~0x800).to_bytes(2, "little")
        path.write_bytes(data)

    def make_unicode_filename_zip(self, path):
        filename = "Section 1/That’s What I Like - Bruno Mars.mp3"
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(filename, b"audio-data")
        return filename

    def test_extracts_when_local_header_is_utf8_but_central_directory_flag_is_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "UnicodeCentralFlag.zip"
            filename = self.make_unicode_filename_zip(archive_path)
            self.clear_zip_filename_utf8_flag(archive_path, "central")

            # This reproduces the reported Python zipfile error: the central name
            # decodes as CP437 while the local header declares the same bytes UTF-8.
            with zipfile.ZipFile(archive_path, "r") as archive:
                self.assertIn("ThatΓÇÖs", archive.infolist()[0].orig_filename)

            folder_name, count = server.extract_zip_safely(archive_path)
            self.assertEqual(folder_name, "UnicodeCentralFlag")
            self.assertEqual(count, 1)
            self.assertEqual((root / folder_name / filename).read_bytes(), b"audio-data")

    def test_extracts_when_central_directory_is_utf8_but_local_header_flag_is_missing(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "UnicodeLocalFlag.zip"
            filename = self.make_unicode_filename_zip(archive_path)
            self.clear_zip_filename_utf8_flag(archive_path, "local")

            folder_name, count = server.extract_zip_safely(archive_path)
            self.assertEqual(folder_name, "UnicodeLocalFlag")
            self.assertEqual(count, 1)
            self.assertEqual((root / folder_name / filename).read_bytes(), b"audio-data")

    def test_rejects_actual_local_and_central_filename_byte_mismatch(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "Mismatched.zip"
            self.make_zip(archive_path, [("original.txt", "hello")])
            data = bytearray(archive_path.read_bytes())
            local_name_offset = 30
            replacement = b"replaced.txt"
            original = b"original.txt"
            self.assertEqual(data[local_name_offset:local_name_offset + len(original)], original)
            data[local_name_offset:local_name_offset + len(original)] = replacement
            archive_path.write_bytes(data)

            with self.assertRaisesRegex(ValueError, "filename bytes.*differ"):
                server.extract_zip_safely(archive_path)
            self.assertFalse((root / "Mismatched").exists())

    def test_dot_prefix_does_not_make_parent_traversal_safe(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "unsafe.zip"
            self.make_zip(archive_path, [("./../outside.txt", "nope")])
            with self.assertRaisesRegex(ValueError, "unsafe path"):
                server.extract_zip_safely(archive_path)
            self.assertFalse((root.parent / "outside.txt").exists())
            self.assertFalse((root / "unsafe").exists())

    def test_reports_progress_while_extracting_entries(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "Progress.zip"
            self.make_zip(archive_path, [
                ("first.txt", "hello"),
                ("nested/second.txt", "world!"),
                ("empty/", ""),
            ])
            updates = []
            folder_name, count = server.extract_zip_safely(archive_path, progress_callback=lambda *args: updates.append(args))
            self.assertEqual(folder_name, "Progress")
            self.assertEqual(count, 2)
            self.assertGreaterEqual(len(updates), 4)
            self.assertEqual(updates[0][:4], (0, 11, 0, 3))
            self.assertEqual(updates[-1][:4], (11, 11, 3, 3))
            self.assertEqual(updates[-1][4], "empty/")

    def test_progress_percentage_includes_zero_byte_entries(self):
        self.assertEqual(server._zip_extract_progress(0, 0, 0, 4), 0)
        self.assertEqual(server._zip_extract_progress(0, 0, 2, 4), 49)
        self.assertEqual(server._zip_extract_progress(100, 100, 4, 4), 99)

    def test_background_job_finishes_and_records_a_pollable_result(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "Background.zip"
            self.make_zip(archive_path, [
                ("./README.txt", "hello"),
                ("./.DS_Store", "metadata"),
                ("./nested/two.txt", "world"),
            ], compression=zipfile.ZIP_DEFLATED)
            with mock.patch.object(server, "assign_tree_owner"), \
                    mock.patch.object(server, "record_file_activity"), \
                    mock.patch.object(server, "url_for", return_value="/Background/"):
                job_id = server.start_zip_extract_job(archive_path, "user", 42, ".")
                deadline = time.time() + 5
                snapshot = None
                while time.time() < deadline:
                    snapshot = server._zip_extract_job_snapshot(job_id, "user", 42)
                    if snapshot and snapshot.get("status") in ("complete", "error"):
                        break
                    time.sleep(0.01)
            self.assertIsNotNone(snapshot)
            self.assertEqual(snapshot["status"], "complete", snapshot.get("error"))
            self.assertEqual(snapshot["progress"], 100)
            self.assertEqual(snapshot["processed_entries"], 3)
            self.assertEqual(snapshot["total_entries"], 3)
            self.assertEqual(snapshot["location"], "/Background/")
            self.assertIsNone(server._zip_extract_job_snapshot(job_id, "user", 99))
            self.assertEqual((root / "Background/README.txt").read_text(), "hello")
            self.assertEqual((root / "Background/.DS_Store").read_text(), "metadata")
            self.assertEqual((root / "Background/nested/two.txt").read_text(), "world")

    def test_rejects_path_traversal_and_leaves_no_partial_folder(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "bad.zip"
            self.make_zip(archive_path, [("../outside.txt", "nope")])
            with self.assertRaisesRegex(ValueError, "unsafe path"):
                server.extract_zip_safely(archive_path)
            self.assertFalse((root / "bad").exists())
            self.assertFalse((root.parent / "outside.txt").exists())

    def test_rejects_existing_destination(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "Project.zip"
            (root / "Project").mkdir()
            self.make_zip(archive_path, [("file.txt", "hello")])
            with self.assertRaisesRegex(ValueError, "already exists"):
                server.extract_zip_safely(archive_path)

    def test_enforces_uncompressed_size_limit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "large.zip"
            self.make_zip(archive_path, [("large.bin", b"12345")])
            with mock.patch.object(server, "MAX_ZIP_EXTRACT_BYTES", 4):
                with self.assertRaisesRegex(ValueError, "50 GB limit"):
                    server.extract_zip_safely(archive_path)
            self.assertFalse((root / "large").exists())

    def test_enforces_entry_limit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "many.zip"
            self.make_zip(archive_path, [("one.txt", "1"), ("two.txt", "2")])
            with mock.patch.object(server, "MAX_ZIP_EXTRACT_ENTRIES", 1):
                with self.assertRaisesRegex(ValueError, "too many entries"):
                    server.extract_zip_safely(archive_path)


if __name__ == "__main__":
    unittest.main()
