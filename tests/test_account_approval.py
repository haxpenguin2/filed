import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode, urlsplit

from filed import server


class AccountApprovalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "chat.sqlite3"
        with closing(sqlite3.connect(self.db_path)) as connection:
            with connection as db:
                db.executescript("""
                    CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL,
                        approved INTEGER NOT NULL DEFAULT 1);
                    CREATE TABLE chat_bans(user_id INTEGER PRIMARY KEY, banned_at INTEGER NOT NULL);
                    CREATE TABLE chat_presence(user_id INTEGER PRIMARY KEY REFERENCES chat_users(user_id) ON DELETE CASCADE,
                        last_seen INTEGER);
                    CREATE TABLE chat_settings(setting_key TEXT PRIMARY KEY, setting_value TEXT);
                    INSERT INTO chat_users VALUES(1,'trusted',1);
                    INSERT INTO chat_users VALUES(2,'stranger',0);
                    INSERT INTO chat_presence VALUES(2,5);
                """)
        self.patches = [
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
            mock.patch.object(server, "CHAT_SECRET", b"test-secret-for-approval-tests"),
        ]
        for patch in self.patches:
            patch.start()
        server.SESSION_CACHE.clear()

    def tearDown(self):
        server.SESSION_CACHE.clear()
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def test_sign_up_mode_defaults_to_approval_and_can_change(self):
        self.assertEqual(server.chat_registration_mode(), "approval")
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_settings VALUES('registration_mode','closed')")
        self.assertEqual(server.chat_registration_mode(), "closed")
        with server.chat_db() as db:
            db.execute("UPDATE chat_settings SET setting_value='bogus' WHERE setting_key='registration_mode'")
        self.assertEqual(server.chat_registration_mode(), "approval")

    def test_only_approved_accounts_get_a_working_session(self):
        trusted = server.chat_session_create("user", "trusted", 1)
        stranger = server.chat_session_create("user", "stranger", 2)
        self.assertEqual(server.chat_session_read(trusted)["uid"], 1)
        self.assertIsNone(server.chat_session_read(stranger))

    def test_approve_and_revoke_take_effect_for_existing_sessions(self):
        token = server.chat_session_create("user", "stranger", 2)
        self.assertIsNone(server.chat_session_read(token))
        with server.chat_db() as db:
            db.execute("UPDATE chat_users SET approved=1 WHERE user_id=2")
        server.SESSION_CACHE.clear()
        self.assertEqual(server.chat_session_read(token)["uid"], 2)
        with server.chat_db() as db:
            db.execute("UPDATE chat_users SET approved=0 WHERE user_id=2")
        server.SESSION_CACHE.clear()
        self.assertIsNone(server.chat_session_read(token))

    def test_deleting_an_account_removes_it_and_ends_its_sessions(self):
        token = server.chat_session_create("user", "trusted", 1)
        self.assertIsNotNone(server.chat_session_read(token))
        with server.chat_db() as db:
            server.chat_delete_account(db, 2)
            server.chat_delete_account(db, 1)
        with server.chat_db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM chat_users").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM chat_presence").fetchone()[0], 0)
        self.assertIsNone(server.chat_session_read(token))

    def test_old_database_without_the_column_still_counts_as_approved(self):
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.execute("CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT)")
            connection.execute("INSERT INTO chat_users VALUES(1,'old')")
            self.assertTrue(server.chat_user_approved(connection, 1))

    def test_routes_and_login_checks_exist(self):
        source = (Path(__file__).parents[1] / "filed" / "server.py").read_text(encoding="utf-8")
        for name in ("approve", "revoke", "reset-password", "delete", "mode"):
            self.assertIn('"/admin/users/%s"' % name, source)
        self.assertIn("waiting for the admin to approve", source)
        self.assertIn("New accounts are closed", source)


class SignUpFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "chat.sqlite3"
        with closing(sqlite3.connect(self.db_path)) as connection:
            with connection as db:
                db.executescript("""
                    CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                        salt BLOB NOT NULL, password_hash BLOB NOT NULL, created_at INTEGER NOT NULL,
                        approved INTEGER NOT NULL DEFAULT 1);
                    CREATE TABLE chat_bans(user_id INTEGER PRIMARY KEY, banned_at INTEGER NOT NULL);
                    CREATE TABLE chat_presence(user_id INTEGER PRIMARY KEY, last_seen INTEGER);
                    CREATE TABLE chat_settings(setting_key TEXT PRIMARY KEY, setting_value TEXT);
                """)
        self.pages = []
        self.patches = [
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
            mock.patch.object(server, "CHAT_SECRET", b"test secret that is at least 32 bytes long"),
            mock.patch.object(server, "chat_rate_allowed", return_value=True),
            mock.patch.object(server, "record_file_activity"),
            mock.patch.object(server, "chat_join_page",
                              side_effect=lambda _h, message="", next_to="/chat", notice="": self.pages.append((message, notice))),
        ]
        for patch in self.patches:
            patch.start()
        server.SESSION_CACHE.clear()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        server.SESSION_CACHE.clear()
        self.temp.cleanup()

    def post(self, path, username, password="long-enough-password"):
        body = urlencode({"username": username, "password": password}).encode("utf-8")
        redirects = []

        class Handler:
            client_address = ("203.0.113.9", 1234)
            headers = {}

            def read_body(self, _limit):
                return body

            def redirect(self, location, headers=None):
                redirects.append((location, headers))

        self.pages.clear()
        server.chat_handle_post(Handler(), urlsplit(path))
        return redirects

    def test_new_sign_up_waits_for_approval_and_cannot_log_in(self):
        redirects = self.post("/chat/register", "newcomer")
        self.assertEqual(redirects, [])
        self.assertIn("approves", self.pages[-1][1])
        with server.chat_db() as db:
            self.assertEqual(db.execute("SELECT approved FROM chat_users WHERE username='newcomer'").fetchone()[0], 0)
        self.assertEqual(self.post("/chat/login", "newcomer"), [])
        self.assertIn("waiting for the admin", self.pages[-1][0])

    def test_login_works_after_approval(self):
        self.post("/chat/register", "newcomer")
        with server.chat_db() as db:
            db.execute("UPDATE chat_users SET approved=1 WHERE username='newcomer'")
        redirects = self.post("/chat/login", "newcomer")
        self.assertEqual(len(redirects), 1)

    def test_closed_mode_refuses_sign_ups(self):
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_settings VALUES('registration_mode','closed')")
        self.assertEqual(self.post("/chat/register", "newcomer"), [])
        self.assertIn("closed", self.pages[-1][0])
        with server.chat_db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM chat_users").fetchone()[0], 0)

    def test_open_mode_still_logs_new_accounts_straight_in(self):
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_settings VALUES('registration_mode','open')")
        self.assertEqual(len(self.post("/chat/register", "newcomer")), 1)

    def test_pending_requests_are_capped(self):
        with server.chat_db() as db:
            for number in range(server.CHAT_MAX_PENDING_ACCOUNTS):
                db.execute("INSERT INTO chat_users(username,salt,password_hash,created_at,approved) VALUES(?,?,?,?,0)",
                           ("pending%d" % number, b"s", b"h", 1))
        self.assertEqual(self.post("/chat/register", "onemore"), [])
        self.assertIn("Too many access requests", self.pages[-1][0])

    def test_admin_approve_revoke_and_delete_actions(self):
        self.post("/chat/register", "newcomer")

        class Admin:
            def __init__(self, fields):
                self.body = urlencode(fields).encode("utf-8")

            def read_body(self, _limit):
                return self.body

        shown = []
        with mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"x"}), \
             mock.patch.object(server, "csrf_for", return_value="ok"), \
             mock.patch.object(server, "chat_admin_users_page",
                               side_effect=lambda _h, _t, notice="", error="": shown.append((notice, error))):
            for action, expected in (("approve", 1), ("revoke", 0)):
                server.chat_admin_users_action(Admin({"csrf": "ok", "user_id": "1"}), "t", action)
                with server.chat_db() as db:
                    self.assertEqual(db.execute("SELECT approved FROM chat_users WHERE user_id=1").fetchone()[0], expected)
            server.chat_admin_users_action(Admin({"csrf": "ok", "user_id": "1"}), "t", "delete")
            with server.chat_db() as db:
                self.assertIsNone(db.execute("SELECT 1 FROM chat_users WHERE user_id=1").fetchone())
            server.chat_admin_users_action(Admin({"csrf": "ok", "mode": "closed"}), "t", "mode")
            self.assertEqual(server.chat_registration_mode(), "closed")
            server.chat_admin_users_action(Admin({"csrf": "bad", "user_id": "1"}), "t", "delete")
        self.assertEqual(shown[-1][0], "")
        self.assertTrue(all(not error for _notice, error in shown[:-1]))
        self.assertIn("Invalid request token", shown[-1][1])


if __name__ == "__main__":
    unittest.main()
