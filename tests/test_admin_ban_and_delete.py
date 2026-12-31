import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

from filed import server


class AdminBanAndDeleteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "chat.sqlite3"
        with closing(sqlite3.connect(self.db_path)) as connection:
            with connection as db:
                db.executescript("""
                    CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL);
                    CREATE TABLE chat_bans(user_id INTEGER PRIMARY KEY, banned_at INTEGER NOT NULL);
                    CREATE TABLE chat_messages(message_id INTEGER PRIMARY KEY, sender_name TEXT, sender_key TEXT,
                        body TEXT, reply_to INTEGER, file_id TEXT, created_at INTEGER, edited_at INTEGER DEFAULT 0,
                        chat_path TEXT NOT NULL DEFAULT 'chat/chat.txt');
                    CREATE TABLE chat_files(file_id TEXT PRIMARY KEY);
                    INSERT INTO chat_users VALUES(1,'alice');
                    INSERT INTO chat_messages(message_id,sender_name,sender_key,body,created_at) VALUES(5,'alice','u:1','hi',1);
                """)
        self.log = self.root / "chat.txt"
        self.patches = [
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
            mock.patch.object(server, "chat_log_path_for", return_value=self.log),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def test_ban_state_is_reported_and_clearable(self):
        self.assertFalse(server.chat_user_banned(1))
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_bans VALUES(1,1)")
        self.assertTrue(server.chat_user_banned(1))
        with server.chat_db() as db:
            db.execute("DELETE FROM chat_bans WHERE user_id=1")
        self.assertFalse(server.chat_user_banned(1))

    def test_admin_can_delete_any_message_without_a_permission_check(self):
        with mock.patch.object(server, "remove_chat_line", return_value=True) as remover:
            server.chat_delete_message("chat/chat.txt", 5)
        remover.assert_called_once()
        with server.chat_db() as db:
            self.assertIsNone(db.execute("SELECT 1 FROM chat_messages WHERE message_id=5").fetchone())

    def test_permission_callback_can_still_block_deletes(self):
        def deny(_message):
            raise ValueError("nope")
        with self.assertRaises(ValueError):
            server.chat_delete_message("chat/chat.txt", 5, deny)
        with server.chat_db() as db:
            self.assertIsNotNone(db.execute("SELECT 1 FROM chat_messages WHERE message_id=5").fetchone())

    def test_logout_is_the_rightmost_top_bar_control(self):
        body = ('<div class="file-browser-top"><div class="path">/</div><div class="file-browser-nav">'
                '<a href="/admin">Admin</a><form method="post" action="/logout"><button>Log out</button></form></div></div>')
        with mock.patch.object(server, "user_hyperlinks", return_value=[]):
            result = server.inject_user_links(body, {"uid": 1}, "/")
        self.assertLess(result.index("Split view"), result.index("Log out"))
        self.assertLess(result.index(">Admin<"), result.index("Log out"))
        self.assertTrue(result.rstrip().endswith("</form></div></div>"))

    def test_split_view_has_no_instruction_labels(self):
        source = Path(server.__file__).read_text(encoding="utf-8")
        self.assertNotIn("What you had open", source)
        self.assertNotIn("New homepage", source)


if __name__ == "__main__":
    unittest.main()
