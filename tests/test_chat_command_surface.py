import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


class ChatCommandSurfaceTests(unittest.TestCase):
    def test_chat_preview_redirects_to_parent_folder_with_inline_selection(self):
        class FakeHandler:
            def redirect(self, location, headers=None):
                self.location = location
                self.headers = headers or []
        handler = FakeHandler()
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "rooms").mkdir()
            chat_file = root / "rooms" / "chat.txt"
            chat_file.write_text("", encoding="utf-8")
            with mock.patch.object(server, "ROOT", root), mock.patch.object(server, "chat_cookie", return_value="cookie-test"):
                server.chat_page(handler, {"uid": 7, "name": "alice"}, "token", "rooms/chat.txt", "/")
        self.assertEqual(handler.location, "/?chat=rooms%2Fchat.txt&path=rooms")
        self.assertIn(("Set-Cookie", "cookie-test"), handler.headers)

    def test_chat_panel_is_a_text_document_embed_with_controls(self):
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), mock.patch.object(server, "chat_file_owner", return_value=7):
            panel = server.chat_document_panel_html({"uid": 7, "name": "alice"}, "token", "chat.txt", "/")
        self.assertIn('class="text-document-panel chat-document-panel"', panel)
        self.assertIn('id="chat-messages" class="text-document chat-transcript"', panel)
        self.assertIn('id="chat-compose"', panel)
        self.assertNotIn('id="chat-help-panel"', panel)
        self.assertIn('id="chat-messages"', panel)
        self.assertNotIn('chat-filesystem-layout', panel)

    def test_real_file_browser_keeps_chat_in_a_separate_panel_below_the_table(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "chat.txt").write_text("", encoding="utf-8")
            handler = object.__new__(server.Handler)
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "chat_session_read", return_value={"uid": 7, "name": "alice"}), \
                 mock.patch.object(server, "file_directory_writable", return_value=False), \
                 mock.patch.object(server, "can_access_chat_file", return_value=True), \
                 mock.patch.object(server, "file_item_editable", return_value=False), \
                 mock.patch.object(server, "file_tree_deletable_by", return_value=False), \
                 mock.patch.object(server, "csrf_for", return_value="csrf"), \
                 mock.patch.object(server, "chat_csrf", return_value="chat-csrf"), \
                 mock.patch.object(server, "chat_file_enabled", side_effect=lambda path: path == "chat.txt"), \
                 mock.patch.object(server, "chat_file_owner", return_value=7), \
                 mock.patch.object(server, "require_chat_file_access", return_value=None), \
                 mock.patch.object(server, "file_sort_toolbar", return_value="<div></div>"), \
                 mock.patch.object(server, "order_directory_entries", side_effect=lambda _directory, entries: entries):
                body = handler.browser_page(root, "token", "", active_chat_path="chat.txt")
        self.assertIn('class="file-browser-shell"', body)
        self.assertIn('class="file-table"', body)
        self.assertNotIn('chat-active-file-table', body)
        self.assertIn('id="file-list"', body)
        self.assertNotIn('chat-file-inline-row', body)
        self.assertIn('class="chat-file-open-panel"', body)
        self.assertIn('class="text-document-panel chat-document-panel"', body)
        self.assertIn('id="chat-compose"', body)
        self.assertNotIn('chat-filesystem-layout', body)
        table_end = body.index('</table>')
        panel_start = body.index('<div class="chat-file-open-panel">')
        self.assertGreater(panel_start, table_end)
        self.assertIn('<th class="file-owner-col">Owner</th>', body)

    def test_normal_page_shell_is_kept_for_chat_embed(self):
        rendered = server.page("Files", '<section id="chat-app" class="chat-document-panel"></section>')
        self.assertIn('<div id="page">', rendered)
        self.assertNotIn('<body class="chat-page">', rendered)

    def test_chat_sends_slash_prefixed_text_literally_and_has_no_command_help(self):
        assets = Path(__file__).parents[1] / "filed" / "assets"
        script = (assets / "chat.js").read_text(encoding="utf-8")
        send_message = script[script.index("function sendMessage()") : script.index('byId("chat-send").onclick')]
        self.assertNotIn("runCommand", send_message)
        self.assertNotIn('body.indexOf("//")', send_message)
        self.assertIn('body: body', send_message)
        server_text = (Path(__file__).parents[1] / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertNotIn('id="chat-help-button"', server_text)
        self.assertNotIn('byId("chat-help-button")', script)

    def test_embedded_chat_uses_full_width_layout_and_one_shared_utility_tray(self):
        assets = Path(__file__).parents[1] / "filed" / "assets"
        script = (assets / "chat.js").read_text(encoding="utf-8")
        styles = (assets / "site.css").read_text(encoding="utf-8")
        self.assertIn("function openChatUtilityPanel(id)", script)
        self.assertIn("function toggleChatUtilityPanel(id)", script)
        self.assertIn('var chatUtilityPanelIds = ["chat-emoji-picker", "chat-server-picker", "chat-sound-picker", "chat-meme-picker", "chat-online", "chat-upload-search"]', script)
        self.assertIn(".chat-file-open-panel > .chat-document-panel", styles)
        self.assertIn(".chat-file-open-panel .chat-transcript-wrap", styles)
        self.assertNotIn('class="file-table chat-active-file-table"', (Path(__file__).parents[1] / "filed" / "server.py").read_text(encoding="utf-8"))
        self.assertIn("bottom:calc(100% + 8px)", styles)
        self.assertIn("max-height:min(58vh,460px)", styles)
        self.assertNotIn('.chat-document-panel .chat-notification-panel,\n.chat-document-panel .chat-server-picker,.chat-document-panel #chat-emoji-picker {\n    position:relative', styles)


if __name__ == "__main__":
    unittest.main()
