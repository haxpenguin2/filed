import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from unittest import mock

from filed import server
from filed.chat_store import append_chat_line, read_chat_log


class FakeChatPostHandler:
    def __init__(self, fields):
        self._body = urlencode(fields).encode("utf-8")
        self.headers = {}
        self.response = None
        self.status = None

    def cookies(self):
        return {server.CHAT_COOKIE_NAME: "signed-in-token"}

    def read_body(self, _limit):
        return self._body

    def send_bytes(self, body, content_type, status=200, headers=None):
        self.response = json.loads(body.decode("utf-8"))
        self.status = status
        self.content_type = content_type
        self.response_headers = headers or []


class ChatEditAndReactionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "chat.sqlite3"
        self.transcript = self.root / "chat.txt"
        append_chat_line(self.transcript, 1, "alice", "original message", 1_800_000_000, "attachment.png", 7, "file-abc")
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE chat_messages (
                    message_id INTEGER PRIMARY KEY,
                    sender_name TEXT NOT NULL,
                    sender_key TEXT NOT NULL,
                    body TEXT NOT NULL,
                    reply_to INTEGER,
                    file_id TEXT,
                    created_at INTEGER NOT NULL,
                    chat_path TEXT NOT NULL,
                    edited_at INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE chat_notifications (
                    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    recipient_id INTEGER NOT NULL,
                    sender_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    created_at INTEGER NOT NULL,
                    read_at INTEGER NOT NULL DEFAULT 0
                );
                INSERT INTO chat_messages(message_id,sender_name,sender_key,body,reply_to,file_id,created_at,chat_path)
                    VALUES(1,'alice','u:1','original message',7,'file-abc',1800000000,'chat/chat.txt');
            """)
        self.patches = [
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
            mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "name": "alice", "key": "u:1"}),
            mock.patch.object(server, "chat_csrf_ok", return_value=True),
            mock.patch.object(server, "chat_rate_allowed", return_value=True),
            mock.patch.object(server, "require_chat_file_access", return_value=None),
            mock.patch.object(server, "chat_log_path_for", return_value=self.transcript),
        ]
        for patcher in self.patches:
            patcher.start()

    def tearDown(self):
        for patcher in reversed(self.patches):
            patcher.stop()
        self.temp.cleanup()

    def post_edit(self, body, message_id=1):
        handler = FakeChatPostHandler({
            "csrf": "valid",
            "path": "chat/chat.txt",
            "message_id": str(message_id),
            "body": body,
        })
        server.chat_handle_post(handler, urlsplit("/chat/edit"))
        return handler

    def test_sender_can_edit_existing_message_and_keep_metadata(self):
        handler = self.post_edit("corrected message\nsecond line")
        self.assertEqual(handler.status, 200)
        self.assertTrue(handler.response["ok"])
        rows = read_chat_log(self.transcript)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], 1)
        self.assertEqual(rows[0]["text"], "corrected message\nsecond line")
        self.assertEqual(rows[0]["timestamp"], 1_800_000_000)
        self.assertEqual(rows[0]["reply_to"], 7)
        self.assertEqual(rows[0]["file_id"], "file-abc")
        self.assertEqual(rows[0]["attachment_name"], "attachment.png")
        self.assertGreater(rows[0]["edited_at"], 0)
        with server.chat_db() as db:
            message = db.execute("SELECT body,edited_at,file_id,reply_to FROM chat_messages WHERE message_id=1").fetchone()
        self.assertEqual(message["body"], "corrected message\nsecond line")
        self.assertGreater(message["edited_at"], 0)
        self.assertEqual(message["file_id"], "file-abc")
        self.assertEqual(message["reply_to"], 7)

    def test_user_cannot_edit_another_users_message(self):
        with server.chat_db() as db:
            db.execute("UPDATE chat_messages SET sender_key='u:2' WHERE message_id=1")
        handler = self.post_edit("changed by the wrong person")
        self.assertEqual(handler.status, 400)
        self.assertFalse(handler.response["ok"])
        self.assertIn("own messages", handler.response["error"])
        self.assertEqual(read_chat_log(self.transcript)[0]["text"], "original message")
        with server.chat_db() as db:
            body = db.execute("SELECT body FROM chat_messages WHERE message_id=1").fetchone()[0]
        self.assertEqual(body, "original message")

    def test_message_without_attachment_cannot_be_edited_to_empty(self):
        with server.chat_db() as db:
            db.execute("UPDATE chat_messages SET file_id=NULL WHERE message_id=1")
        handler = self.post_edit("   ")
        self.assertEqual(handler.status, 400)
        self.assertIn("text or an attachment", handler.response["error"])

    def test_edit_and_reaction_controls_are_wired_in_chat_ui(self):
        assets = Path(__file__).parents[1] / "filed" / "assets"
        script = (assets / "chat.js").read_text(encoding="utf-8")
        styles = (assets / "site.css").read_text(encoding="utf-8")
        self.assertIn('if (message.can_edit)', script)
        self.assertIn('if (forceScroll) pollRefreshQueued = true;', script)
        self.assertIn('startMessageEdit(message, item, actions, bodyNode, editedMarker)', script)
        self.assertIn('xhr("POST", "/chat/edit"', script)
        self.assertIn('elem("span", "chat-edited-marker", "edited")', script)
        self.assertIn('reactButton.onclick = function (event)', script)
        react_handler = script[script.index('reactButton.onclick = function (event)'):script.index('actions.appendChild(replyButton)', script.index('reactButton.onclick = function (event)'))]
        self.assertIn('event.stopPropagation()', react_handler)
        self.assertIn('showReactionPicker(message)', react_handler)
        self.assertIn('if (emojiActionMode === "reaction" && reactionTargetId)', script)
        self.assertIn('.chat-message-edit-form textarea', styles)
        self.assertIn('.chat-edited-marker', styles)


if __name__ == "__main__":
    unittest.main()
