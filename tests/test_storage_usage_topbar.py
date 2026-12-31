import tempfile
import unittest
from pathlib import Path

from filed import server


class StorageUsageTopbarTests(unittest.TestCase):
    def test_storage_inventory_counts_regular_files_without_following_symlinks(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "one.bin").write_bytes(b"12345")
            nested = root / "nested"
            nested.mkdir()
            (nested / "two.bin").write_bytes(b"abc")
            external = root.parent / (root.name + "-external")
            external.mkdir()
            (external / "outside.bin").write_bytes(b"outside")
            try:
                (root / "outside-link").symlink_to(external, target_is_directory=True)
                (root / "file-link").symlink_to(external / "outside.bin")
            except (OSError, NotImplementedError):
                pass
            try:
                self.assertEqual(server.compute_storage_usage(root), (8, 2))
            finally:
                import shutil
                shutil.rmtree(external, ignore_errors=True)

    def test_injects_storage_indicator_into_existing_topbar_navigation(self):
        body = ('<div class="file-browser-top"><div class="path">Files</div>'
                '<div class="file-browser-nav"><a href="/account">Account</a></div></div>')
        result = server.inject_storage_usage_widget(body)
        self.assertIn('id="filed-storage-usage"', result)
        self.assertIn('href="/account">Account</a>', result)
        self.assertIn('GET", "/api/storage-usage"', result)
        self.assertLess(result.index('href="/account"'), result.index('id="filed-storage-usage"'))

    def test_keeps_logout_form_as_the_rightmost_topbar_control(self):
        body = ('<div class="file-browser-top"><div class="path">Files</div>'
                '<div class="file-browser-nav"><a href="/split">Split view</a>'
                '<form action="/logout"><button>Log out</button></form></div></div>')
        result = server.inject_storage_usage_widget(body)
        self.assertLess(result.index('id="filed-storage-usage"'), result.index('<form action="/logout">'))
        self.assertGreater(result.index('Log out'), result.index('id="filed-storage-usage"'))

    def test_every_signed_in_role_gets_a_storage_page_link_and_matching_api(self):
        body = ('<div class="file-browser-top"><div class="path">Files</div>'
                '<div class="file-browser-nav"><a href="/account">Account</a></div></div>')
        admin_result = server.inject_storage_usage_widget(body, admin=True)
        user_result = server.inject_storage_usage_widget(body, admin=False)
        self.assertIn('<a class="filed-storage-usage filed-storage-usage-link" id="filed-storage-usage" href="/admin/diagnostics"', admin_result)
        self.assertIn('request.open("GET", "/admin/storage-usage", true)', admin_result)
        self.assertIn('<a class="filed-storage-usage filed-storage-usage-link" id="filed-storage-usage" href="/diagnostics"', user_result)
        self.assertIn('request.open("GET", "/api/storage-usage", true)', user_result)
        self.assertNotIn('<span class="filed-storage-usage"', user_result)

    def test_adds_navigation_for_topbar_without_existing_nav(self):
        body = '<div class="file-browser-top"><div class="path">Files</div></div>'
        result = server.inject_storage_usage_widget(body)
        self.assertIn('<div class="file-browser-nav">', result)
        self.assertIn('id="filed-storage-usage"', result)

    def test_does_not_duplicate_storage_indicator(self):
        body = '<div class="file-browser-top"><div class="path">Files</div></div>'
        once = server.inject_storage_usage_widget(body)
        twice = server.inject_storage_usage_widget(once)
        self.assertEqual(twice.count('id="filed-storage-usage"'), 1)
        self.assertEqual(twice.count('/api/storage-usage'), 1)


if __name__ == "__main__":
    unittest.main()
