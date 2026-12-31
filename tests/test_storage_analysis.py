import tempfile
import unittest
from pathlib import Path

from filed import server


class StorageAnalysisTests(unittest.TestCase):
    def test_recursive_folder_usage_and_effective_user_ownership(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "alice" / "nested").mkdir(parents=True)
            (root / "shared").mkdir()
            (root / "misc").mkdir()
            (root / "alice" / "one.bin").write_bytes(b"12345678")
            (root / "alice" / "nested" / "two.bin").write_bytes(b"1234")
            (root / "shared" / "public.bin").write_bytes(b"abc")
            (root / "shared" / "owned.bin").write_bytes(b"1234567")
            (root / "misc" / "loose.bin").write_bytes(b"xy")
            outside = root.parent / (root.name + "-external")
            outside.mkdir()
            (outside / "not-counted.bin").write_bytes(b"outside")
            try:
                (root / "linked").symlink_to(outside, target_is_directory=True)
            except (OSError, NotImplementedError):
                pass
            try:
                result = server.compute_storage_analysis(
                    root,
                    owners={"alice": 1, "shared": 0, "shared/owned.bin": 2},
                    usernames={1: "alice", 2: "thebloxer"},
                )
            finally:
                import shutil
                shutil.rmtree(outside, ignore_errors=True)

        self.assertEqual((result["bytes"], result["files"]), (24, 5))
        folders = {item["path"]: item for item in result["folders"]}
        self.assertEqual(folders["alice"]["bytes"], 12)
        self.assertEqual(folders["alice"]["files"], 2)
        self.assertEqual(folders["alice/nested"]["bytes"], 4)
        self.assertEqual(folders["shared"]["bytes"], 10)
        users = {item["name"]: item for item in result["users"]}
        self.assertEqual(users["alice"]["bytes"], 12)
        self.assertEqual(users["Shared"]["bytes"], 3)
        self.assertEqual(users["thebloxer"]["bytes"], 7)
        self.assertEqual(users["Unassigned"]["bytes"], 2)

    def test_storage_size_labels_scale_readably(self):
        self.assertEqual(server.storage_size_label(512), "512 B")
        self.assertEqual(server.storage_size_label(1024), "1.0 KB")
        self.assertEqual(server.storage_size_label(1024 ** 3), "1.0 GB")

    def test_storage_page_is_available_to_users_and_admins(self):
        source = (Path(__file__).parents[1] / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('if parsed.path in ("/diagnostics", "/storage"):', source)
        self.assertIn('self.storage_analysis_page("/api/storage-analysis", "/api/diagnostics-activity")', source)
        self.assertIn('if parsed.path in ("/admin/diagnostics", "/admin/storage"):', source)
        self.assertIn('self.storage_analysis_page("/admin/storage-data", "/admin/diagnostics-activity")', source)
        self.assertIn('if parsed.path == "/admin/storage-data":', source)
        self.assertIn('if parsed.path == "/api/storage-analysis":', source)
        self.assertIn('if not self.authenticated():', source)

    def test_storage_page_omits_explanatory_and_failed_load_copy(self):
        captured = {}
        handler = object.__new__(server.Handler)
        handler.respond_page = lambda title, body, **kwargs: captured.update(title=title, body=body)
        handler.storage_analysis_page("/api/storage-analysis")
        body = captured["body"]
        self.assertEqual(captured["title"], "Diagnostics")
        self.assertIn("Largest folders", body)
        self.assertIn("Storage by user", body)
        self.assertIn("Most likely online", body)
        self.assertIn('var endpoint = "/api/diagnostics-activity";', body)
        self.assertNotIn("Usage totals for regular files", body)
        self.assertNotIn("Symbolic links are excluded", body)
        self.assertNotIn("Rescan storage", body)
        self.assertNotIn("Unable to load storage analysis", body)
        self.assertIn('var endpoint = "/api/storage-analysis";', body)
        stylesheet = (Path(__file__).parents[1] / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('.filed-storage-panel { margin-top:24px; padding-top:14px; border-top:1px solid #333; width:100%; max-width:none; }', stylesheet)

    def test_analysis_api_has_admin_scoped_route_for_admin_cookie(self):
        source = (Path(__file__).parents[1] / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('if parsed.path == "/admin/storage-data":', source)
        self.assertIn('if parsed.path == "/admin/storage-usage":', source)


if __name__ == "__main__":
    unittest.main()
