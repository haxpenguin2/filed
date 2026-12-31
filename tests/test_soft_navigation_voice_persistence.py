import unittest
from pathlib import Path

from filed import server


ROOT = Path(__file__).parents[1]


class SoftNavigationVoicePersistenceTests(unittest.TestCase):
    def test_authenticated_page_shell_has_soft_navigation_and_history_support(self):
        rendered = server.page("Files", '<div class="file-browser-shell">Files</div>')
        self.assertIn("function voiceSessionIsActive()", rendered)
        self.assertIn("function softNavigate(href, addHistory, options)", rendered)
        self.assertIn('!voiceSessionIsActive()', rendered)
        self.assertIn('window.fetch(href, {credentials: "same-origin"', rendered)
        self.assertIn('window.history.pushState({filedSoftPage: true}', rendered)
        self.assertIn('window.addEventListener("popstate"', rendered)
        self.assertIn('window.__filedPageReady()', rendered)

    def test_soft_navigation_keeps_the_existing_voice_client_when_call_is_active(self):
        rendered = server.page("Files", '<div class="file-browser-shell">Files</div>')
        self.assertIn('document.getElementById("filed-vc")', rendered)
        self.assertIn('activateCurrentVoiceDock(currentVoice)', rendered)
        self.assertIn('nextVoice.parentNode.removeChild(nextVoice)', rendered)
        self.assertIn('src.indexOf("/assets/voice.js")', rendered)

    def test_dirty_editor_blocks_soft_navigation_but_uploads_do_not(self):
        rendered = server.page("Files", "Files")
        self.assertIn('function hasPendingPageWork()', rendered)
        self.assertIn('indexOf(" is-dirty ")', rendered)
        self.assertNotIn('forms[i]._nasUploadActive', rendered)   # uploads live in the persistent tray

    def test_file_browser_pages_soft_navigate_without_a_voice_call(self):
        rendered = server.page("Files", '<table id="file-list"></table>')
        self.assertIn("function softNavigationAllowed()", rendered)
        self.assertIn('return !!document.getElementById("file-list");', rendered)
        self.assertIn("Not a file listing (chat, settings, ...): load it normally.", rendered)

    def test_hover_prefetch_and_in_place_refresh(self):
        rendered = server.page("Files", '<table id="file-list"></table>')
        for needle in (
            'document.addEventListener("mouseover", prefetchFromEvent', 'document.addEventListener("touchstart", prefetchFromEvent',
            "function prefetchPage(href)", "function takePrefetched(href)", "var PREFETCH_TTL = 15000;",
            "window.__filedRefreshListing = function ()", "window.__filedDropPrefetch = dropPrefetched;",
            "function checkPendingSizes()", 'document.getElementById("filed-sizes-pending")',
        ):
            self.assertIn(needle, rendered)

    def test_voice_client_can_promote_a_joined_room_without_reinitializing(self):
        script = (ROOT / "filed" / "assets" / "voice.js").read_text(encoding="utf-8")
        self.assertIn('window.__filedPromoteVoiceDock = promoteVoiceDock', script)
        self.assertIn('window.__filedVoiceIsJoined = function () { return joined; }', script)
        self.assertIn('function promoteVoiceDock()', script)
        self.assertIn('var dockPromoted = false', script)
        self.assertIn('if (persistentDock || dockPromoted) app.style.display = "none"', script)

    def test_document_level_zip_submit_handler_is_not_added_on_every_page_swap(self):
        server_source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('document.__filedZipExtractionInstalled', server_source)


if __name__ == "__main__":
    unittest.main()
