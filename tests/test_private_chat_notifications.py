import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from unittest import mock

from filed import server


class PrivateChatNotificationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db_path = self.root / "chat.sqlite3"
        self.chat_path = "private/team.chat"
        self.chat_file = self.root / self.chat_path
        self.chat_file.parent.mkdir(parents=True)
        self.chat_file.write_text("", encoding="utf-8")
        self.chat_root = self.root / "chat-storage"
        self.chat_root.mkdir()
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE chat_users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL COLLATE NOCASE UNIQUE
                );
                INSERT INTO chat_users(user_id,username) VALUES
                    (1,'alice'),(2,'bob'),(3,'carol'),(4,'david');
                CREATE TABLE chat_file_settings (
                    relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL DEFAULT 0
                );
                INSERT INTO chat_file_settings(relative_path,owner_user_id) VALUES
                    ('private/team.chat',1);
                CREATE TABLE chat_file_access (
                    relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE chat_file_members (
                    relative_path TEXT NOT NULL, user_id INTEGER NOT NULL,
                    added_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(relative_path,user_id)
                );
                CREATE TABLE chat_private_chat_notifications (
                    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    recipient_id INTEGER NOT NULL, owner_user_id INTEGER NOT NULL,
                    chat_path TEXT NOT NULL, created_at INTEGER NOT NULL
                );
            """)
        for name, value in (("CHAT_DB_PATH", self.db_path), ("CHAT_ROOT", self.chat_root)):
            patcher = mock.patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def save_private(self, members):
        with mock.patch.object(server, "safe_path", return_value=self.chat_file), \
             mock.patch.object(server, "privatize_chat_uploads"):
            server.save_chat_file_access(self.chat_path, 1, True, [str(uid) for uid in members])

    def test_new_private_chat_invites_every_selected_member_once(self):
        self.save_private([2, 3])
        with sqlite3.connect(self.db_path) as db:
            rows = db.execute(
                "SELECT recipient_id,owner_user_id,chat_path FROM chat_private_chat_notifications ORDER BY recipient_id"
            ).fetchall()
        self.assertEqual(rows, [(2, 1, self.chat_path), (3, 1, self.chat_path)])

    def test_resaving_unchanged_members_does_not_repeat_invites(self):
        self.save_private([2, 3])
        self.save_private([2, 3])
        with sqlite3.connect(self.db_path) as db:
            recipients = [row[0] for row in db.execute(
                "SELECT recipient_id FROM chat_private_chat_notifications ORDER BY notification_id"
            )]
        self.assertEqual(recipients, [2, 3])

    def test_only_newly_added_members_receive_an_invite(self):
        self.save_private([2])
        self.save_private([2, 3, 4])
        with sqlite3.connect(self.db_path) as db:
            recipients = [row[0] for row in db.execute(
                "SELECT recipient_id FROM chat_private_chat_notifications ORDER BY notification_id"
            )]
        self.assertEqual(recipients, [2, 3, 4])

    def test_removed_member_loses_pending_invite_and_gets_a_fresh_one_if_readded(self):
        self.save_private([2])
        self.save_private([])
        self.save_private([2])
        with sqlite3.connect(self.db_path) as db:
            rows = db.execute(
                "SELECT recipient_id FROM chat_private_chat_notifications ORDER BY notification_id"
            ).fetchall()
        self.assertEqual(rows, [(2,)])

    def test_owner_is_never_sent_an_invite_to_their_own_chat(self):
        self.save_private([1, 2])
        with sqlite3.connect(self.db_path) as db:
            recipients = [row[0] for row in db.execute(
                "SELECT recipient_id FROM chat_private_chat_notifications"
            )]
        self.assertEqual(recipients, [2])

    def test_making_chat_public_removes_pending_invite_events(self):
        self.save_private([2])
        with mock.patch.object(server, "safe_path", return_value=self.chat_file):
            server.save_chat_file_access(self.chat_path, 1, False, [])
        with sqlite3.connect(self.db_path) as db:
            self.assertEqual(db.execute(
                "SELECT COUNT(*) FROM chat_private_chat_notifications"
            ).fetchone()[0], 0)

    def test_poll_returns_invites_only_to_current_members_with_open_link(self):
        self.save_private([2])
        payload = server.chat_private_chat_notification_poll_payload(2, 0)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["user_id"], 2)
        self.assertEqual(payload["cursor"], 1)
        self.assertEqual(payload["notifications"], [{
            "id": 1,
            "owner": "alice",
            "chat_name": "team.chat",
            "created": payload["notifications"][0]["created"],
            "url": "/?chat=private%2Fteam.chat&path=private",
        }])

    def test_invitation_link_tracks_chat_file_rename(self):
        self.save_private([2])
        server.remap_chat_file_settings(self.chat_path, "private/renamed.chat")
        payload = server.chat_private_chat_notification_poll_payload(2, 0)
        self.assertEqual(payload["notifications"][0]["chat_name"], "renamed.chat")
        self.assertEqual(payload["notifications"][0]["url"], "/?chat=private%2Frenamed.chat&path=private")

    def test_poll_hides_invite_if_chat_is_no_longer_private(self):
        self.save_private([2])
        with sqlite3.connect(self.db_path) as db:
            db.execute("DELETE FROM chat_file_access WHERE relative_path=?", (self.chat_path,))
        payload = server.chat_private_chat_notification_poll_payload(2, 0)
        self.assertEqual(payload["notifications"], [])

    def test_poll_hides_invite_if_member_was_removed_before_delivery(self):
        self.save_private([2])
        with sqlite3.connect(self.db_path) as db:
            db.execute("DELETE FROM chat_file_members WHERE relative_path=? AND user_id=2", (self.chat_path,))
        payload = server.chat_private_chat_notification_poll_payload(2, 0)
        self.assertEqual(payload["notifications"], [])
        self.assertEqual(payload["cursor"], 1)

    def test_private_invite_poll_route_is_session_authenticated(self):
        class FakeHandler:
            def cookies(self):
                return {server.CHAT_COOKIE_NAME: "signed-in"}

            def send_bytes(self, data, content_type="application/json", status=200, headers=None):
                self.data = json.loads(data.decode("utf-8"))
                self.status = status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_session_read", return_value={"uid": 2, "name": "bob"}):
            server.chat_handle_get(handler, urlsplit("/chat/private-notifications/poll?after=0"))
        self.assertEqual(handler.status, 200)
        self.assertTrue(handler.data["ok"])
        self.assertEqual(handler.data["user_id"], 2)

    def test_global_heartbeat_keeps_native_invite_alerts_without_in_site_popups(self):
        source = Path(__file__).parents[1] / "filed" / "server.py"
        text = source.read_text(encoding="utf-8")
        self.assertIn("function pollPrivateChatInvites()", text)
        self.assertIn("Filed · Private chat invitation", text)
        self.assertNotIn("filed-private-chat-toast", text)
        self.assertIn("new Notification(\"Filed · Private chat invitation\"", text)
        self.assertIn("/chat/private-notifications/poll?after=", text)


if __name__ == "__main__":
    unittest.main()
