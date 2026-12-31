import importlib
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
CSS = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
VOICE_CSS = (ROOT / "filed" / "assets" / "voice.css").read_text(encoding="utf-8")


class HttpListenerDefaultTests(unittest.TestCase):
    def test_default_port_and_off_words(self):
        server = importlib.import_module("filed.server")
        # Secure default: the unencrypted listener must be opt-in, never on by default.
        self.assertEqual(server.HTTP_PORT_TEXT, "off")
        self.assertEqual(server.HTTP_HOST, "127.0.0.1")
        for word in ("off", "0", "false", ""):
            self.assertIn(word, server.HTTP_PORT_OFF_WORDS)

    def test_listener_problems_never_exit(self):
        server = importlib.import_module("filed.server")
        saved = (server.HTTP_PORT_TEXT, server.PORT, server.HOST)
        try:
            server.HTTP_PORT_TEXT = "not-a-port"
            self.assertIsNone(server.start_http_listener())
            server.HTTP_PORT_TEXT = "off"
            self.assertIsNone(server.start_http_listener())
            server.HTTP_PORT_TEXT = "70000"
            self.assertIsNone(server.start_http_listener())
            server.HTTP_PORT_TEXT = str(server.PORT)
            self.assertIsNone(server.start_http_listener())
        finally:
            server.HTTP_PORT_TEXT, server.PORT, server.HOST = saved

    def test_busy_port_is_a_warning(self):
        import socket
        server = importlib.import_module("filed.server")
        blocker = socket.socket()
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        saved = (server.HTTP_PORT_TEXT, server.HTTP_HOST)
        try:
            server.HTTP_PORT_TEXT, server.HTTP_HOST = str(blocker.getsockname()[1]), "127.0.0.1"
            self.assertIsNone(server.start_http_listener())
        finally:
            server.HTTP_PORT_TEXT, server.HTTP_HOST = saved
            blocker.close()

    def test_default_favicon_is_a_png(self):
        server = importlib.import_module("filed.server")
        data = server.default_favicon_png()
        self.assertTrue(data.startswith(b"\x89PNG\r\n\x1a\n"))


class UiConsistencyTests(unittest.TestCase):
    def test_chat_panel_keeps_the_146_square_document_surface(self):
        panel_rule = CSS.split(".chat-document-panel {", 1)[1].split("}", 1)[0]
        self.assertRegex(panel_rule, r"border-radius:\s*0")
        self.assertNotIn("restore the embedded chat's exact 1.2.46 active-file skin", CSS)
        for match in re.finditer(r"border(?:-[a-z]+){0,2}-radius\s*:\s*([^;}!]+)", VOICE_CSS):
            self.assertEqual(match.group(1).strip(), "0", "voice.css still has a rounded corner: %s" % match.group(0))

    def test_buttons_share_one_link_style_block(self):
        self.assertIn("html body #page#page .button,", CSS)
        self.assertIn("html body #page#page #chat-send,", CSS)
        self.assertIn("input[type=file]::file-selector-button", CSS)

    def test_pdf_attachment_box_grows_with_viewer(self):
        js = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn("chat-attachment-pdf", js)
        self.assertIn("chat-pdf-embed", js)
        self.assertRegex(CSS, r"\.chat-attachment\.chat-attachment-pdf\s*\{[^}]*max-height:\s*none")


if __name__ == "__main__":
    unittest.main()
