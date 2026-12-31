import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server
from filed.chat_store import append_chat_line


class ChatBackendPathIsolationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db_path = self.root / "chat.sqlite3"
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE chat_messages (
                    message_id INTEGER PRIMARY KEY, sender_name TEXT NOT NULL,
                    sender_key TEXT NOT NULL, body TEXT NOT NULL, reply_to INTEGER,
                    file_id TEXT, created_at INTEGER NOT NULL, edited_at INTEGER NOT NULL DEFAULT 0,
                    chat_path TEXT NOT NULL DEFAULT 'chat/chat.txt'
                );
                CREATE TABLE chat_files (
                    file_id TEXT PRIMARY KEY, storage_name TEXT NOT NULL DEFAULT '',
                    original_name TEXT NOT NULL DEFAULT '', mime_type TEXT NOT NULL DEFAULT '',
                    size INTEGER NOT NULL DEFAULT 0, uploader TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL DEFAULT 0, source_path TEXT NOT NULL DEFAULT '',
                    chat_path TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE chat_reactions (message_id INTEGER, emoji TEXT, reactor TEXT);
                CREATE TABLE chat_emojis (
                    emoji_id TEXT PRIMARY KEY, shortcode TEXT, storage_name TEXT,
                    original_name TEXT, mime_type TEXT, uploader TEXT, created_at INTEGER
                );
            """)

    def test_legacy_migration_only_selects_the_requested_chatfile(self):
        with mock.patch.object(server, "CHAT_DB_PATH", self.db_path):
            with server.chat_db() as db:
                db.executemany(
                    "INSERT INTO chat_messages(message_id,sender_name,sender_key,body,created_at,chat_path) "
                    "VALUES(?,?,?,?,?,?)",
                    [
                        (1, "alice", "u:1", "public message", 100, "chat/chat.txt"),
                        (2, "bob", "u:2", "private message", 101, "private/alice-bob.txt"),
                        (3, "carol", "u:3", "other room", 102, "rooms/games.txt"),
                    ],
                )
                rows = server.chat_legacy_transcript_rows(db, "chat/chat.txt")
        self.assertEqual([row["message_id"] for row in rows], [1])
        self.assertEqual(rows[0]["body"], "public message")

    def test_api_never_returns_a_transcript_record_owned_by_another_chatfile(self):
        log_path = self.root / "mixed-chat-log.jsonl"
        append_chat_line(log_path, 1, "alice", "public-only", 100)
        append_chat_line(log_path, 2, "bob", "private-one", 101)
        append_chat_line(log_path, 3, "carol", "other-room", 102)
        # An accidentally mixed transcript may also contain a repeated copy of one ID.
        append_chat_line(log_path, 2, "bob", "private-one duplicate line", 101)
        with mock.patch.object(server, "CHAT_DB_PATH", self.db_path), \
             mock.patch.object(server, "chat_role_presentation", return_value={}), \
             mock.patch.object(server, "chat_user_can_moderate", return_value=False), \
             mock.patch.object(server, "chat_file_owner", return_value=-1):
            with server.chat_db() as db:
                db.executemany(
                    "INSERT INTO chat_messages(message_id,sender_name,sender_key,body,created_at,chat_path) "
                    "VALUES(?,?,?,?,?,?)",
                    [
                        (1, "alice", "u:1", "public-only", 100, "chat/chat.txt"),
                        (2, "bob", "u:2", "private-one", 101, "private/alice-bob.txt"),
                        (3, "carol", "u:3", "other-room", 102, "rooms/games.txt"),
                    ],
                )
            payload = server.chat_messages_payload(
                log_path=log_path, chat_path="private/alice-bob.txt", viewer_user_id=2
            )
        self.assertEqual([message["id"] for message in payload["messages"]], [2])
        # SQLite is authoritative; duplicate/stale transcript records are ignored.
        self.assertEqual(payload["messages"][0]["body"], "private-one")

    def test_api_cursor_is_message_id_based_and_survives_transcript_replacement(self):
        log_path = self.root / "chat.jsonl"
        append_chat_line(log_path, 1, "alice", "first", 100)
        with mock.patch.object(server, "CHAT_DB_PATH", self.db_path), \
             mock.patch.object(server, "chat_role_presentation", return_value={}), \
             mock.patch.object(server, "chat_user_can_moderate", return_value=False), \
             mock.patch.object(server, "chat_file_owner", return_value=-1):
            with server.chat_db() as db:
                db.executemany(
                    "INSERT INTO chat_messages(message_id,sender_name,sender_key,body,created_at,chat_path) VALUES(?,?,?,?,?,?)",
                    [(1, "alice", "u:1", "first", 100, "private/alice-bob.txt"),
                     (2, "bob", "u:2", "second", 101, "private/alice-bob.txt")],
                )
            initial = server.chat_messages_payload(log_path=log_path, chat_path="private/alice-bob.txt")
            self.assertEqual([message["id"] for message in initial["messages"]], [1, 2])
            self.assertTrue(initial["cursor"].startswith("db:2:"))
            log_path.write_text("rewritten\n" + log_path.read_text(encoding="utf-8"), encoding="utf-8")
            unchanged = server.chat_messages_payload(
                log_path=log_path, cursor=initial["cursor"], chat_path="private/alice-bob.txt"
            )
            self.assertEqual(unchanged["messages"], [])
            with server.chat_db() as db:
                db.execute(
                    "INSERT INTO chat_messages(message_id,sender_name,sender_key,body,created_at,chat_path) VALUES(?,?,?,?,?,?)",
                    (4, "bob", "u:2", "third", 102, "private/alice-bob.txt"),
                )
            appended = server.chat_messages_payload(
                log_path=log_path, cursor=unchanged["cursor"], chat_path="private/alice-bob.txt"
            )
            self.assertEqual([message["id"] for message in appended["messages"]], [4])


if __name__ == "__main__":
    unittest.main()
