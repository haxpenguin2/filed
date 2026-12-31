import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


class UIPolishAndVoiceResumeTests(unittest.TestCase):
    def test_account_page_always_offers_custom_role_picker(self):
        class FakeHandler:
            def respond_page(self, title, body, status=200, headers=None):
                self.title, self.body, self.status = title, body, status

            def redirect(self, location):
                self.location = location

        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "chat.sqlite3"
            with sqlite3.connect(db_path) as db:
                db.executescript("""
                    CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT, created_at INTEGER);
                    CREATE TABLE chat_roles(role_id INTEGER PRIMARY KEY, name TEXT, name_color TEXT, self_assignable INTEGER);
                    CREATE TABLE chat_user_roles(user_id INTEGER, role_id INTEGER);
                    INSERT INTO chat_users VALUES(1, 'alice', 1);
                    INSERT INTO chat_roles VALUES(1, 'Community', '#aabbcc', 1);
                    INSERT INTO chat_user_roles VALUES(1, 1);
                """)
            with mock.patch.object(server, "CHAT_DB_PATH", db_path), \
                 mock.patch.object(server, "chat_csrf", return_value="csrf"):
                handler = FakeHandler()
                server.Handler.account_page(handler, {"uid": 1}, "token")
        self.assertIn('+ Add custom role', handler.body)
        self.assertIn('class="account-role-picker"', handler.body)
        self.assertIn('action="/account/roles"', handler.body)

    def test_chat_file_panel_has_fullscreen_control(self):
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_file_owner", return_value=7):
            panel = server.chat_document_panel_html(
                {"uid": 7, "name": "alice"}, "token", "chat/chat.txt", "/"
            )
        self.assertIn('chat-fullscreen-toggle', panel)
        self.assertIn('aria-label="Enter fullscreen chat"', panel)
        rendered = server.page("Chat", panel)
        self.assertIn("setupChatFullscreen", rendered)

    def test_authenticated_pages_get_a_persistent_voice_dock(self):
        class FakeHandler:
            def authenticated(self):
                return "user-token"

            def send_bytes(self, data, status=200, headers=None):
                self.data, self.status, self.headers = data, status, headers

        handler = FakeHandler()
        with mock.patch.object(server, "chat_session_read", return_value={"uid": 7, "name": "alice"}), \
             mock.patch.object(server, "voice_panel_html", return_value=(
                 '<section id="filed-vc" data-persistent-dock="1"></section>'
                 '<script type="text/javascript" src="/assets/voice.js"></script>'
             )):
            server.Handler.respond_page(handler, "Files", '<div class="file-browser-shell">Files</div>')
        rendered = handler.data.decode("utf-8")
        self.assertIn('data-persistent-dock="1"', rendered)
        self.assertIn('src="/assets/voice.js"', rendered)
        self.assertIn('href="/assets/voice.css"', rendered)

    def test_real_persistent_voice_panel_is_marked_as_a_dock(self):
        class FakeStore:
            def _user_dir(self, user_id):
                return "/tmp/unused-voice-user"

        with mock.patch.object(server, "voice_store_for_room", return_value=FakeStore()), \
             mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "voice_ice_servers", return_value=[]), \
             mock.patch.object(server, "assign_tree_owner"):
            panel = server.voice_panel_html(
                {"uid": 7, "name": "alice"}, "token", "chat/vc", persistent_dock=True
            )
        self.assertIn('data-persistent-dock="1"', panel)
        self.assertIn('src="/assets/voice.js"', panel)

    def test_voice_navigation_handoff_does_not_send_leave(self):
        script = (server.Path(__file__).parents[1] / "filed" / "assets" / "voice.js").read_text(encoding="utf-8")
        unload = script[script.index('window.addEventListener("beforeunload"'):]
        self.assertIn('sessionStorage.setItem(resumeStorageKey, roomPath)', unload)
        self.assertIn('kind: "hangup"', unload)
        self.assertNotIn('action: "leave"', unload)
        self.assertIn('joinVoice(true)', script)

    def test_admin_styles_include_clearer_navigation_and_sections(self):
        css = (server.Path(__file__).parents[1] / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn("Admin screens: clearer hierarchy", css)
        self.assertIn(".admin-shell .admin-toolbar", css)
        self.assertIn(".admin-shell .role-file-create", css)


if __name__ == "__main__":
    unittest.main()
