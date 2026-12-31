import re
import unittest
from pathlib import Path

SERVER = (Path(__file__).resolve().parents[1] / "filed" / "server.py").read_text(encoding="utf-8")


class LogoutButtonTests(unittest.TestCase):
    def test_file_browser_logout_decodes_form_body(self):
        block = SERVER[SERVER.index('if parsed.path == "/logout":\n            try:'):]
        block = block[:block.index("chat_session_revoke(token)")]
        self.assertIn('.decode("utf-8", "replace")', block)

    def test_chat_page_has_a_visible_logout_button_for_its_form(self):
        self.assertIn('<form method="post" action="/chat/logout" id="chat-logout-form" hidden>', SERVER)
        self.assertRegex(SERVER, r'<button type="submit" form="chat-logout-form"[^>]*>Log out</button>')


if __name__ == "__main__":
    unittest.main()
