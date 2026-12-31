import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


class ChatTypingTests(unittest.TestCase):
    def _database(self, folder):
        path = Path(folder) / "chat.sqlite3"
        with sqlite3.connect(path) as db:
            db.executescript("""
                PRAGMA foreign_keys = ON;
                CREATE TABLE chat_users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL COLLATE NOCASE
                );
                CREATE TABLE chat_file_access (
                    relative_path TEXT PRIMARY KEY,
                    owner_user_id INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                CREATE TABLE chat_file_members (
                    relative_path TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    added_at INTEGER NOT NULL,
                    PRIMARY KEY(relative_path, user_id)
                );
                INSERT INTO chat_users(user_id, username) VALUES
                    (1, 'Alice'), (2, 'bob'), (3, 'charlie');
            """)
        return path

    def test_typing_payload_uses_account_usernames_excludes_viewer_and_is_path_scoped(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = self._database(folder)
            with mock.patch.object(server, "CHAT_DB_PATH", db_path):
                server.set_chat_typing("chat/chat.txt", 1, True, now=100)
                server.set_chat_typing("chat/other.txt", 3, True, now=100)

                self.assertEqual(server.chat_typing_payload("chat/chat.txt", 2, now=101), ["Alice"])
                self.assertEqual(server.chat_typing_payload("chat/chat.txt", 1, now=101), [])
                self.assertEqual(server.chat_typing_payload("chat/other.txt", 2, now=101), ["charlie"])

    def test_typing_expires_after_idle_grace_period_and_can_be_cleared(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = self._database(folder)
            with mock.patch.object(server, "CHAT_DB_PATH", db_path):
                server.set_chat_typing("chat/chat.txt", 1, True, now=100)
                self.assertEqual(server.chat_typing_payload("chat/chat.txt", 2, now=107), ["Alice"])
                self.assertEqual(server.chat_typing_payload("chat/chat.txt", 2, now=108), [])

                server.set_chat_typing("chat/chat.txt", 1, True, now=110)
                server.set_chat_typing("chat/chat.txt", 1, False, now=111)
                self.assertEqual(server.chat_typing_payload("chat/chat.txt", 2, now=111), [])

    def test_private_chat_typing_is_only_visible_to_allowed_members(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = self._database(folder)
            with sqlite3.connect(db_path) as db:
                db.execute(
                    "INSERT INTO chat_file_access(relative_path,owner_user_id,updated_at) VALUES(?,?,?)",
                    ("private/chat.txt", 1, 100),
                )
                db.executemany(
                    "INSERT INTO chat_file_members(relative_path,user_id,added_at) VALUES(?,?,?)",
                    [("private/chat.txt", 2, 100)],
                )
            with mock.patch.object(server, "CHAT_DB_PATH", db_path):
                server.set_chat_typing("private/chat.txt", 3, True, now=100)
                server.set_chat_typing("private/chat.txt", 1, True, now=100)
                self.assertEqual(server.chat_typing_payload("private/chat.txt", 2, now=101), ["Alice"])

    def test_typing_table_is_created_for_existing_chat_databases(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path = self._database(folder)
            with mock.patch.object(server, "CHAT_DB_PATH", db_path):
                server.set_chat_typing("chat/chat.txt", 1, True, now=100)
                with sqlite3.connect(db_path) as db:
                    columns = {row[1] for row in db.execute("PRAGMA table_info(chat_typing)")}
                self.assertEqual(columns, {"chat_path", "user_id", "updated_at"})


if __name__ == "__main__":
    unittest.main()
