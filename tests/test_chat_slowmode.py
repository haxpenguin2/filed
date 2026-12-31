import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode, urlsplit
from unittest import mock

from filed import server


class ChatSlowmodeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "chat.sqlite3"
        with closing(sqlite3.connect(self.db_path)) as connection:
            with connection:
                connection.executescript("""
                    PRAGMA foreign_keys = ON;
                    CREATE TABLE chat_users (
                        user_id INTEGER PRIMARY KEY,
                        username TEXT NOT NULL
                    );
                    CREATE TABLE chat_roles (
                        role_id INTEGER PRIMARY KEY,
                        name TEXT NOT NULL
                    );
                    CREATE TABLE chat_user_roles (
                        user_id INTEGER NOT NULL,
                        role_id INTEGER NOT NULL,
                        assigned_at INTEGER NOT NULL,
                        PRIMARY KEY(user_id, role_id),
                        FOREIGN KEY(user_id) REFERENCES chat_users(user_id) ON DELETE CASCADE,
                        FOREIGN KEY(role_id) REFERENCES chat_roles(role_id) ON DELETE CASCADE
                    );
                    CREATE TABLE chat_bans (
                        user_id INTEGER PRIMARY KEY,
                        banned_at INTEGER NOT NULL
                    );
                    CREATE TABLE chat_presence (
                        user_id INTEGER PRIMARY KEY,
                        last_seen INTEGER NOT NULL
                    );
                    CREATE TABLE chat_slowmode (
                        user_id INTEGER PRIMARY KEY,
                        last_sent_at REAL NOT NULL,
                        FOREIGN KEY(user_id) REFERENCES chat_users(user_id) ON DELETE CASCADE
                    );
                    CREATE TABLE chat_settings (
                        setting_key TEXT PRIMARY KEY,
                        setting_value TEXT NOT NULL
                    );
                    CREATE TABLE chat_messages (
                        message_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        sender_name TEXT NOT NULL,
                        sender_key TEXT NOT NULL,
                        body TEXT NOT NULL,
                        reply_to INTEGER,
                        file_id TEXT,
                        created_at INTEGER NOT NULL,
                        edited_at INTEGER NOT NULL DEFAULT 0,
                        chat_path TEXT NOT NULL DEFAULT 'chat/chat.txt'
                    );
                    INSERT INTO chat_users VALUES (1, 'alice');
                    INSERT INTO chat_users VALUES (2, 'bob');
                    INSERT INTO chat_roles VALUES (1, 'Spam');
                    INSERT INTO chat_user_roles VALUES (1, 1, 1);
                """)
        self.patches = [
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
            mock.patch.object(server, "CHAT_SECRET", b"test secret that is at least 32 bytes long"),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def test_spam_role_has_three_second_server_slowmode(self):
        with server.chat_db() as db:
            server.chat_enforce_spam_slowmode(db, 1, now=100.0)
        with server.chat_db() as db:
            with self.assertRaisesRegex(ValueError, "wait 3 seconds"):
                server.chat_enforce_spam_slowmode(db, 1, now=102.999)
        with server.chat_db() as db:
            server.chat_enforce_spam_slowmode(db, 1, now=103.0)

    def test_global_slowmode_applies_to_every_account_until_expiry(self):
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_settings(setting_key,setting_value) VALUES(?,?)",
                       ("global_slowmode_interval_seconds", "10"))
            db.execute("INSERT INTO chat_settings(setting_key,setting_value) VALUES(?,?)",
                       ("global_slowmode_expires_at", "200"))
            server.chat_enforce_spam_slowmode(db, 2, now=100.0)
        with server.chat_db() as db:
            with self.assertRaisesRegex(ValueError, "Global slowmode.*10 seconds"):
                server.chat_enforce_spam_slowmode(db, 2, now=109.999)
        with server.chat_db() as db:
            server.chat_enforce_spam_slowmode(db, 2, now=110.0)
            state = server.chat_global_slowmode_state(db, now=199)
            self.assertTrue(state["active"])
            self.assertEqual(10, state["interval_seconds"])
            self.assertEqual(1, state["remaining_seconds"])
            expired = server.chat_global_slowmode_state(db, now=200)
            self.assertFalse(expired["active"])
            self.assertEqual(0, expired["interval_seconds"])

    def test_global_slowmode_combines_with_spam_role_using_the_longer_interval(self):
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_settings(setting_key,setting_value) VALUES(?,?)",
                       ("global_slowmode_interval_seconds", "8"))
            db.execute("INSERT INTO chat_settings(setting_key,setting_value) VALUES(?,?)",
                       ("global_slowmode_expires_at", "200"))
            server.chat_enforce_spam_slowmode(db, 1, now=100.0)
        with server.chat_db() as db:
            with self.assertRaisesRegex(ValueError, "Global slowmode.*8 seconds"):
                server.chat_enforce_spam_slowmode(db, 1, now=107.0)
            server.chat_enforce_spam_slowmode(db, 1, now=108.0)

    def test_accounts_without_spam_role_are_not_slowmoded(self):
        with server.chat_db() as db:
            server.chat_enforce_spam_slowmode(db, 2, now=100.0)
            self.assertIsNone(db.execute("SELECT 1 FROM chat_slowmode WHERE user_id=2").fetchone())

    def test_chat_send_endpoint_enforces_spam_role_slowmode(self):
        root = Path(self.temp.name)
        transcript = root / "chat" / "chat.txt"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.touch()

        class FakeHandler:
            def __init__(self):
                self._body = urlencode({"csrf": "valid", "body": "hello", "path": "chat/chat.txt"}).encode("utf-8")
                self.response = None
                self.status = None
                self.client_address = ("192.0.2.10", 1234)
                self.headers = {}

            def cookies(self):
                return {server.CHAT_COOKIE_NAME: "session"}

            def read_body(self, _limit):
                return self._body

            def send_bytes(self, body, _content_type, status=200, headers=None):
                self.response = json.loads(body.decode("utf-8"))
                self.status = status

        patchers = [
            mock.patch.object(server, "ROOT", root),
            mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "name": "alice", "key": "u:1"}),
            mock.patch.object(server, "chat_csrf_ok", return_value=True),
            mock.patch.object(server, "chat_rate_allowed", return_value=True),
            mock.patch.object(server, "require_chat_file_access", return_value=None),
            mock.patch.object(server, "chat_log_path_for", return_value=transcript),
            mock.patch.object(server, "append_chat_line", return_value=None),
            mock.patch.object(server, "chat_create_mention_notifications", return_value=0),
            mock.patch.object(server, "chat_body_has_mass_ping", return_value=False),
        ]
        for patcher in patchers:
            patcher.start()
        try:
            first = FakeHandler()
            server.chat_handle_post(first, urlsplit("/chat/send"))
            self.assertEqual(first.status, 200)
            self.assertTrue(first.response["ok"])

            second = FakeHandler()
            server.chat_handle_post(second, urlsplit("/chat/send"))
            self.assertEqual(second.status, 400)
            self.assertIn("wait 3 seconds", second.response["error"])
        finally:
            for patcher in reversed(patchers):
                patcher.stop()

    def test_admin_can_enable_and_disable_timed_global_slowmode(self):
        class FakeAdminHandler:
            def __init__(self, fields):
                self._body = urlencode(fields).encode("utf-8")
                self.dashboard_args = None

            def read_body(self, _limit):
                return self._body

            def admin_dashboard_page(self, _token, **kwargs):
                self.dashboard_args = kwargs

        with mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"test-secret"}), \
             mock.patch.object(server, "csrf_for", return_value="valid"), \
             mock.patch.object(server, "record_file_activity"):
            enable = FakeAdminHandler({"csrf": "valid", "action": "enable", "interval_seconds": "12", "duration_minutes": "15"})
            before = int(server.time.time())
            server.chat_admin_slowmode_save(enable, "admin-token")
            self.assertIn("enabled", enable.dashboard_args["notice"])
            with server.chat_db() as db:
                state = server.chat_global_slowmode_state(db, now=before)
                self.assertTrue(state["active"])
                self.assertEqual(12, state["interval_seconds"])
                self.assertGreaterEqual(state["remaining_seconds"], 15 * 60 - 1)

            disable = FakeAdminHandler({"csrf": "valid", "action": "disable"})
            server.chat_admin_slowmode_save(disable, "admin-token")
            self.assertIn("turned off", disable.dashboard_args["notice"])
            with server.chat_db() as db:
                self.assertFalse(server.chat_global_slowmode_state(db)["active"])

    def test_admin_dashboard_exposes_global_slowmode_controls_and_active_status(self):
        class FakeDashboardHandler:
            def __init__(self):
                self.page = None

            def respond_page(self, title, body, *args, **kwargs):
                self.page = (title, body)

        with server.chat_db() as db:
            db.execute("INSERT INTO chat_settings(setting_key,setting_value) VALUES(?,?)",
                       ("global_slowmode_interval_seconds", "7"))
            db.execute("INSERT INTO chat_settings(setting_key,setting_value) VALUES(?,?)",
                       ("global_slowmode_expires_at", str(int(server.time.time()) + 600)))
        handler = FakeDashboardHandler()
        with tempfile.TemporaryDirectory() as tickets, \
             mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"test-secret"}), \
             mock.patch.object(server, "TICKETS_ROOT", Path(tickets)):
            server.Handler.admin_dashboard_page(handler, "admin-token")
        self.assertIsNotNone(handler.page)
        body = handler.page[1]
        self.assertIn('id="global-chat-slowmode"', body)
        self.assertIn('action="/admin/chat/slowmode"', body)
        self.assertIn('value="7"', body)
        self.assertIn("Active for everyone", body)
        self.assertIn("Turn off now", body)

    def test_admin_global_slowmode_rejects_out_of_range_values(self):
        class FakeAdminHandler:
            def __init__(self):
                self._body = urlencode({"csrf": "valid", "action": "enable", "interval_seconds": "0", "duration_minutes": "15"}).encode("utf-8")
                self.dashboard_args = None

            def read_body(self, _limit):
                return self._body

            def admin_dashboard_page(self, _token, **kwargs):
                self.dashboard_args = kwargs

        handler = FakeAdminHandler()
        with mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"test-secret"}), \
             mock.patch.object(server, "csrf_for", return_value="valid"):
            server.chat_admin_slowmode_save(handler, "admin-token")
        self.assertIn("between 1 and 3600", handler.dashboard_args["error"])

    def test_admin_ban_and_unban_only_affect_the_account(self):
        class FakeAdminHandler:
            def __init__(self, fields):
                self._body = urlencode(fields).encode("utf-8")

            def read_body(self, _limit):
                return self._body

        with mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"test-secret"}), \
             mock.patch.object(server, "csrf_for", return_value="valid"), \
             mock.patch.object(server, "record_file_activity"), \
             mock.patch.object(server, "chat_admin_users_page"):
            server.chat_admin_users_action(
                FakeAdminHandler({"csrf": "valid", "user_id": "1"}), "admin-token", "ban"
            )
            self.assertTrue(server.chat_user_banned(1))

            server.chat_admin_users_action(
                FakeAdminHandler({"csrf": "valid", "user_id": "1"}), "admin-token", "unban"
            )
            self.assertFalse(server.chat_user_banned(1))

    def test_only_trusted_proxy_peers_can_supply_forwarded_client_ip(self):
        with mock.patch.object(server, "CHAT_TRUSTED_PROXIES_TEXT", ""):
            proxied = SimpleNamespace(
                client_address=("127.0.0.1", 1234),
                headers={"X-Forwarded-For": "203.0.113.17"},
            )
            direct = SimpleNamespace(
                client_address=("198.51.100.3", 1234),
                headers={"X-Forwarded-For": "203.0.113.17"},
            )
            self.assertEqual("203.0.113.17", server.chat_client_ip(proxied))
            self.assertEqual("198.51.100.3", server.chat_client_ip(direct))


if __name__ == "__main__":
    unittest.main()
