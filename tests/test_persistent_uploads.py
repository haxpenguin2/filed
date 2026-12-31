import shutil
import subprocess
import unittest
from pathlib import Path

from filed import server


ROOT = Path(__file__).parents[1]
SERVER = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
TRAY = (ROOT / "filed" / "assets" / "upload-manager.js").read_text(encoding="utf-8")


class InPageUploadTrayTests(unittest.TestCase):
    def test_picker_upload_forms_use_the_in_page_tray_and_start_on_selection(self):
        for form_id in (
            "filed-upload-file-form", "filed-upload-folder-form",
            "admin-upload-file-form", "admin-upload-folder-form",
        ):
            marker = 'id="%s" class="upload-form' % form_id
            self.assertIn(marker, SERVER)
            start = SERVER.rfind("<form", 0, SERVER.index(marker))
            end = SERVER.index(">", SERVER.index(marker))
            tag = SERVER[start:end]
            self.assertIn('data-persistent-upload="yes"', tag, form_id)
            self.assertIn('data-auto-upload="yes"', tag, form_id)
        self.assertIn("window.FiledUploads.enqueue(batch)", SERVER)
        self.assertIn('class="upload-progress-label"', SERVER)

    def test_there_is_no_popup_upload_window_any_more(self):
        persistent = SERVER.split("function startPersistentUpload", 1)[1].split("function startUpload", 1)[0]
        self.assertNotIn("window.open(", persistent)
        self.assertNotIn('"/upload-manager"', SERVER)
        self.assertFalse(hasattr(server.Handler, "upload_manager_page"))
        self.assertNotIn("window.opener", TRAY)
        self.assertNotIn("postMessage", TRAY)

    def test_dropped_uploads_restore_their_previous_setting_and_use_the_tray(self):
        self.assertIn('originalPersistentUpload: form.getAttribute("data-persistent-upload") || "no"', SERVER)
        self.assertIn('form.setAttribute("data-persistent-upload", state.originalPersistentUpload);', SERVER)
        self.assertIn("restoreDroppedUploadForm(form);\n        clearUploadInputs(form);", SERVER)
        self.assertIn("droppedFiles.push", SERVER)

    def test_shell_loads_the_tray_once_outside_the_swapped_page_region(self):
        rendered = server.page("Files", '<div id="file-list"></div>')
        script_at = rendered.index("/assets/upload-manager.js")
        self.assertGreater(script_at, rendered.index('<div id="page">'))
        self.assertEqual(rendered.count("/assets/upload-manager.js"), 1)
        self.assertGreater(script_at, rendered.index("function softNavigate(href, addHistory, options)"))

    def test_tray_script_is_served_as_javascript(self):
        self.assertIn('"upload-manager.js": "application/javascript; charset=utf-8"', SERVER)

    def test_tray_features(self):
        for needle in (
            "window.FiledUploads = { enqueue: enqueue, active: active }",
            'xhr.setRequestHeader("X-Filed-CSRF", job.csrf)',
            "window.__filedRefreshListing", "window.__filedDropPrefetch",
            '"beforeunload"', "Retry", "Cancel", "Saving on the server",
        ):
            self.assertIn(needle, TRAY)

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_tray_behaviour_harness_passes(self):
        result = subprocess.run(
            ["node", str(ROOT / "tests" / "js" / "upload_tray_harness.js")],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("FAIL", result.stdout)
        self.assertGreaterEqual(result.stdout.count("ok   - "), 10)


if __name__ == "__main__":
    unittest.main()
