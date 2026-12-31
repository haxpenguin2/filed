import unittest

from filed import server
from pathlib import Path

ROOT = Path(__file__).parents[1]


class ZipContextMenuTests(unittest.TestCase):
    def setUp(self):
        self.server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")

    def test_regular_file_context_menu_offers_unzip_for_editable_zip_files(self):
        self.assertIn('and item.name.lower().endswith(".zip")):', self.server)
        self.assertIn('method="post" action="/extract"', self.server)
        self.assertIn('type="submit">Unzip</button>', self.server)

    def test_admin_file_context_menu_offers_unzip_for_zip_files(self):
        self.assertIn('method="post" action="/admin/files/extract"', self.server)
        self.assertIn('not is_chat_surface and not item_metadata.get("private") and item.name.lower().endswith(".zip")', self.server)

    def test_admin_unzip_route_uses_admin_session(self):
        self.assertIn('if parsed.path == "/admin/files/extract":\n            self.handle_extract(token, admin=True)', self.server)
        self.assertIn('secret = ADMIN_CONFIG["secret"] if admin else None', self.server)
        self.assertIn('require_file_edit(archive_path, user_id, admin=admin)', self.server)

    def test_unzip_progress_is_polled_and_reported_in_the_page(self):
        self.assertIn('zip_extract_progress_page(archive_path.name, status_url, back_url)', self.server)
        self.assertIn('extract_zip_safely(archive_path, progress_callback=report_progress)', self.server)
        self.assertIn('"processed_bytes": int(snapshot.get("processed_bytes", 0))', self.server)
        self.assertIn('"total_entries": int(snapshot.get("total_entries", 0))', self.server)
        self.assertIn('window.setTimeout(poll, 450)', self.server)
        self.assertIn('Extraction complete. Opening folder...', self.server)

    def test_progress_page_renders_safe_labels_and_live_bar(self):
        rendered = server.zip_extract_progress_page('archive".zip', '/extract/status/' + ('a' * 32), '/')
        self.assertIn('Unzipping archive&quot;.zip', rendered)
        self.assertIn('role="progressbar"', rendered)
        self.assertIn('progress + "%"', rendered)
        self.assertIn('processed_bytes', self.server)
        self.assertIn('Your session expired or this extraction is no longer available', rendered)

    def test_user_and_admin_progress_endpoints_are_session_scoped(self):
        self.assertIn('r"/extract/status/([a-f0-9]{32})"', self.server)
        self.assertIn('r"/admin/files/extract-status/([a-f0-9]{32})"', self.server)
        self.assertIn('_zip_extract_job_snapshot(job_id, owner_type, 0 if admin else user_id)', self.server)

    def test_zip_progress_runs_in_an_in_page_overlay_without_opening_a_window(self):
        rendered = server.page("Files", '<form class="menu-form" method="post" action="/extract"></form>')
        self.assertIn('function setupZipExtraction()', rendered)
        self.assertIn('document.addEventListener("submit"', rendered)
        self.assertIn('role", "dialog"', rendered)
        self.assertIn('window.location.href = data.location || window.location.href', rendered)
        script_start = rendered.index('function setupZipExtraction()')
        script_end = rendered.index('function ready() {', script_start)
        self.assertNotIn('window.open(', rendered[script_start:script_end])

    def test_extract_route_returns_json_job_ticket_for_ajax_requests(self):
        import tempfile
        from pathlib import Path
        from unittest import mock

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive_path = root / "archive.zip"
            archive_path.write_bytes(b"not read by the mocked job")
            handler = object.__new__(server.Handler)
            handler.headers = {"Accept": "application/json"}
            handler.read_body = lambda _limit: b"csrf=good&path=archive.zip"
            captured = {}
            def capture_json(_handler, payload, status=200):
                captured["payload"] = payload
                captured["status"] = status
            with mock.patch.object(server, "ROOT", root), \
                    mock.patch.object(server, "csrf_for", return_value="good"), \
                    mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
                    mock.patch.object(server, "require_file_edit"), \
                    mock.patch.object(server, "require_file_directory"), \
                    mock.patch.object(server, "start_zip_extract_job", return_value="a" * 32), \
                    mock.patch.object(server, "url_for", return_value="/"), \
                    mock.patch.object(server, "stream_json", side_effect=capture_json):
                handler.handle_extract("session-token")
            self.assertEqual(captured["status"], 202)
            self.assertTrue(captured["payload"]["ok"])
            self.assertEqual(captured["payload"]["status_url"], "/extract/status/" + ("a" * 32))

    def test_playlist_player_does_not_capture_file_menu_submissions(self):
        start = self.server.index('document.addEventListener("submit", function (event) {')
        end = self.server.index('window.addEventListener("popstate"', start)
        submit_handler = self.server[start:end]
        self.assertIn('formClasses.indexOf(" menu-form ") !== -1', submit_handler)
        self.assertLess(submit_handler.index('formClasses.indexOf(" menu-form ") !== -1'),
                        submit_handler.index('form.setAttribute("target", HOST_FRAME)'))


if __name__ == "__main__":
    unittest.main()
