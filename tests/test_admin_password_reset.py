import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

from filed import server


class AdminPasswordResetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "chat.sqlite3"
        salt, digest = server.filed_security.hash_password("Old-account-password-2026!")
        with closing(sqlite3.connect(self.db_path)) as connection:
            with connection as db:
                db.executescript("""
                    CREATE TABLE chat_users(
                        user_id INTEGER PRIMARY KEY,
                        username TEXT NOT NULL COLLATE NOCASE,
                        salt BLOB NOT NULL,
                        password_hash BLOB NOT NULL,
                        created_at INTEGER NOT NULL DEFAULT 1,
                        approved INTEGER NOT NULL DEFAULT 1,
                        session_epoch INTEGER NOT NULL DEFAULT 0
                    );
                    CREATE TABLE chat_bans(user_id INTEGER PRIMARY KEY, banned_at INTEGER NOT NULL);
                    CREATE TABLE chat_presence(user_id INTEGER PRIMARY KEY, last_seen INTEGER);
                    CREATE TABLE chat_settings(setting_key TEXT PRIMARY KEY, setting_value TEXT);
                    CREATE TABLE chat_revoked_sessions(sid TEXT PRIMARY KEY, expires_at INTEGER NOT NULL);
                """)
                db.execute(
                    "INSERT INTO chat_users(user_id,username,salt,password_hash) VALUES(1,?,?,?)",
                    ("alice", salt, digest),
                )
                db.execute("INSERT INTO chat_presence(user_id,last_seen) VALUES(1,10)")
        self.pages = []
        self.patches = [
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
            mock.patch.object(server, "CHAT_SECRET", b"test-secret-for-admin-password-reset"),
            mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"admin-test-secret"}),
            mock.patch.object(server, "csrf_for", return_value="valid-csrf"),
            mock.patch.object(server, "record_file_activity"),
            mock.patch.object(
                server,
                "chat_admin_users_page",
                side_effect=lambda _handler, _token, notice="", error="": self.pages.append((notice, error)),
            ),
        ]
        for patch in self.patches:
            patch.start()
        server.SESSION_CACHE.clear()

    def tearDown(self):
        server.SESSION_CACHE.clear()
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def post(self, fields):
        class Admin:
            def __init__(self, values):
                self.body = urlencode(values).encode("utf-8")

            def read_body(self, _limit):
                return self.body

        server.chat_admin_users_action(Admin(fields), "admin-token", "reset-password")
        return self.pages[-1]

    def test_admin_can_reset_password_and_existing_sessions_are_invalidated(self):
        old_token = server.chat_session_create("user", "alice", 1)
        self.assertIsNotNone(server.chat_session_read(old_token))
        new_password = "New-very-long-unique-password-29!"

        notice, error = self.post({
            "csrf": "valid-csrf",
            "user_id": "1",
            "new_password": new_password,
            "confirm_password": new_password,
        })

        self.assertIn("password reset", notice)
        self.assertEqual(error, "")
        self.assertIsNone(server.chat_session_read(old_token))
        with server.chat_db() as db:
            row = db.execute("SELECT salt,password_hash,session_epoch FROM chat_users WHERE user_id=1").fetchone()
            self.assertEqual(row["session_epoch"], 1)
            self.assertTrue(server.filed_security.verify_password(new_password, row["salt"], row["password_hash"])[0])
            self.assertIsNone(db.execute("SELECT 1 FROM chat_presence WHERE user_id=1").fetchone())

    def test_mismatched_passwords_do_not_change_credentials(self):
        with server.chat_db() as db:
            before = tuple(db.execute("SELECT salt,password_hash FROM chat_users WHERE user_id=1").fetchone())
        _notice, error = self.post({
            "csrf": "valid-csrf",
            "user_id": "1",
            "new_password": "New-very-long-unique-password-29!",
            "confirm_password": "Different-very-long-password-33!",
        })
        self.assertIn("do not match", error)
        with server.chat_db() as db:
            after = tuple(db.execute("SELECT salt,password_hash FROM chat_users WHERE user_id=1").fetchone())
        self.assertEqual(before, after)

    def test_password_policy_and_csrf_are_enforced(self):
        _notice, error = self.post({
            "csrf": "valid-csrf", "user_id": "1",
            "new_password": "short", "confirm_password": "short",
        })
        self.assertIn("characters", error)
        _notice, error = self.post({
            "csrf": "bad-csrf", "user_id": "1",
            "new_password": "New-very-long-unique-password-29!",
            "confirm_password": "New-very-long-unique-password-29!",
        })
        self.assertIn("Invalid request token", error)


if __name__ == "__main__":
    unittest.main()
