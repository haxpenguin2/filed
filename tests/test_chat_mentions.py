import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from unittest import mock

from filed import server


class ChatMentionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db_path = Path(self.temp.name) / "chat.sqlite3"
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE chat_users (
                    user_id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL COLLATE NOCASE UNIQUE
                );
                INSERT INTO chat_users(user_id,username) VALUES
                    (1,'alice'),(2,'bob'),(3,'carol'),(4,'david');
                CREATE TABLE chat_presence (
                    user_id INTEGER PRIMARY KEY,
                    last_seen INTEGER NOT NULL
                );
                CREATE TABLE chat_file_access (
                    relative_path TEXT PRIMARY KEY,
                    owner_user_id INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE chat_file_members (
                    relative_path TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    added_at INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(relative_path,user_id)
                );
                CREATE TABLE chat_messages (
                    message_id INTEGER PRIMARY KEY,
                    sender_name TEXT NOT NULL,
                    body TEXT NOT NULL,
                    chat_path TEXT NOT NULL
                );
                CREATE TABLE chat_notifications (
                    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    recipient_id INTEGER NOT NULL,
                    sender_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    created_at INTEGER NOT NULL,
                    read_at INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(recipient_id,message_id)
                );
            """)
        patcher = mock.patch.object(server, "CHAT_DB_PATH", self.db_path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_mentions_create_one_notification_per_recipient_case_insensitively(self):
        with server.chat_db() as db:
            db.execute(
                "INSERT INTO chat_messages(message_id,sender_name,body,chat_path) VALUES(10,'alice','@Bob @BOB @CAROL @alice','chat/chat.txt')"
            )
            created = server.chat_create_mention_notifications(
                db, "@Bob @BOB, @CAROL! @alice @missing contact@david", 1, 10,
                "chat/chat.txt", 1234,
            )
            rows = db.execute(
                "SELECT recipient_id,sender_id,message_id,created_at FROM chat_notifications ORDER BY recipient_id"
            ).fetchall()

        self.assertEqual(created, 2)
        self.assertEqual([row["recipient_id"] for row in rows], [2, 3])
        self.assertTrue(all(row["sender_id"] == 1 and row["message_id"] == 10 and row["created_at"] == 1234 for row in rows))

    def test_private_chat_mentions_only_notify_allowed_members(self):
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_file_access(relative_path,owner_user_id) VALUES('private/talk.txt',1)")
            db.execute("INSERT INTO chat_file_members(relative_path,user_id) VALUES('private/talk.txt',2)")
            db.execute(
                "INSERT INTO chat_messages(message_id,sender_name,body,chat_path) VALUES(11,'alice','@bob @carol','private/talk.txt')"
            )
            created = server.chat_create_mention_notifications(
                db, "@bob @carol", 1, 11, "private\\talk.txt", 1235,
            )
            recipients = [row[0] for row in db.execute("SELECT recipient_id FROM chat_notifications")]

        self.assertEqual(created, 1)
        self.assertEqual(recipients, [2])

    def test_notification_poll_bootstraps_then_returns_new_unread_mentions(self):
        with server.chat_db() as db:
            db.execute(
                "INSERT INTO chat_messages(message_id,sender_name,body,chat_path) VALUES(20,'bob','hello @alice','rooms/friends.txt')"
            )
            db.execute(
                "INSERT INTO chat_messages(message_id,sender_name,body,chat_path) VALUES(21,'carol','old mention','chat/chat.txt')"
            )
            db.execute(
                "INSERT INTO chat_notifications(recipient_id,sender_id,message_id,created_at,read_at) VALUES(1,2,20,100,0)"
            )
            db.execute(
                "INSERT INTO chat_notifications(recipient_id,sender_id,message_id,created_at,read_at) VALUES(1,3,21,101,102)"
            )

        baseline = server.chat_notification_poll_payload(1, 0, bootstrap=True)
        self.assertEqual(baseline["cursor"], 2)
        self.assertEqual(baseline["notifications"], [])

        # Polling from just before the first notification returns its message and a usable chat link.
        payload = server.chat_notification_poll_payload(1, 0, bootstrap=False)
        self.assertEqual(payload["cursor"], 2)
        self.assertEqual(len(payload["notifications"]), 1)
        self.assertEqual(payload["notifications"][0]["sender"], "bob")
        self.assertEqual(payload["notifications"][0]["url"], "/?chat=rooms%2Ffriends.txt&path=rooms#chat-message-20")

    def test_offline_account_mentions_are_queued_without_presence(self):
        with server.chat_db() as db:
            db.execute(
                "INSERT INTO chat_messages(message_id,sender_name,body,chat_path) VALUES(40,'alice','hey @bob','chat/chat.txt')"
            )
            created = server.chat_create_mention_notifications(
                db, "hey @bob", 1, 40, "chat/chat.txt", 4000,
            )
            recipients = [row[0] for row in db.execute("SELECT recipient_id FROM chat_notifications")]
        self.assertEqual(created, 1)
        self.assertEqual(recipients, [2])

    def test_all_and_everyone_ping_all_public_chat_accounts_once(self):
        with server.chat_db() as db:
            db.execute(
                "INSERT INTO chat_messages(message_id,sender_name,body,chat_path) VALUES(41,'alice','@everyone @all','chat/chat.txt')"
            )
            created = server.chat_create_mention_notifications(
                db, "@everyone @all", 1, 41, "chat/chat.txt", 4100,
            )
            recipients = [row[0] for row in db.execute("SELECT recipient_id FROM chat_notifications ORDER BY recipient_id")]
        self.assertEqual(created, 3)
        self.assertEqual(recipients, [2, 3, 4])

    def test_mass_ping_in_private_chat_only_reaches_current_members(self):
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_file_access(relative_path,owner_user_id) VALUES('private/talk.txt',1)")
            db.execute("INSERT INTO chat_file_members(relative_path,user_id) VALUES('private/talk.txt',2)")
            db.execute(
                "INSERT INTO chat_messages(message_id,sender_name,body,chat_path) VALUES(42,'alice','@all','private/talk.txt')"
            )
            created = server.chat_create_mention_notifications(
                db, "@all", 1, 42, "private/talk.txt", 4200,
            )
            recipients = [row[0] for row in db.execute("SELECT recipient_id FROM chat_notifications")]
        self.assertEqual(created, 1)
        self.assertEqual(recipients, [2])

    def test_presence_payload_includes_offline_mentionable_accounts(self):
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_presence(user_id,last_seen) VALUES(2,9999999999)")
        with mock.patch.object(server, "touch_chat_presence"), mock.patch.object(server, "chat_role_presentation", return_value={}):
            payload = server.chat_presence_payload(1, "chat/chat.txt")
        by_id = {item["id"]: item for item in payload["mentionable_users"]}
        self.assertEqual(set(by_id), {1, 2, 3, 4})
        self.assertTrue(by_id[2]["online"])
        self.assertFalse(by_id[3]["online"])
        self.assertEqual([item["id"] for item in payload["online"]], [2])

    def test_presence_payload_does_not_include_in_site_notification_tray_data(self):
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_messages(message_id,sender_name,body,chat_path) VALUES(50,'bob','hello @alice','rooms/one.txt')")
            db.execute("INSERT INTO chat_messages(message_id,sender_name,body,chat_path) VALUES(51,'carol','hello @alice','rooms/two.txt')")
            db.execute("INSERT INTO chat_notifications(recipient_id,sender_id,message_id,created_at,read_at) VALUES(1,2,50,100,0)")
            db.execute("INSERT INTO chat_notifications(recipient_id,sender_id,message_id,created_at,read_at) VALUES(1,3,51,101,0)")
        with mock.patch.object(server, "touch_chat_presence"), mock.patch.object(server, "chat_role_presentation", return_value={}):
            first = server.chat_presence_payload(1, "rooms/one.txt")
            second = server.chat_presence_payload(1, "rooms\\two.txt")
        self.assertNotIn("notifications", first)
        self.assertNotIn("unread_count", first)
        self.assertNotIn("notifications", second)
        self.assertNotIn("unread_count", second)

    def test_private_chat_presence_only_lists_members_for_mentions(self):
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_file_access(relative_path,owner_user_id) VALUES('private/talk.txt',1)")
            db.execute("INSERT INTO chat_file_members(relative_path,user_id) VALUES('private/talk.txt',2)")
        with mock.patch.object(server, "touch_chat_presence"), mock.patch.object(server, "chat_role_presentation", return_value={}):
            payload = server.chat_presence_payload(1, "private/talk.txt")
        self.assertEqual({item["id"] for item in payload["mentionable_users"]}, {1, 2})

    def test_first_visit_bootstrap_delivers_recent_unread_offline_ping(self):
        now = int(server.time.time())
        with server.chat_db() as db:
            db.execute(
                "INSERT INTO chat_messages(message_id,sender_name,body,chat_path) VALUES(43,'alice','@bob ping','chat/chat.txt')"
            )
            db.execute(
                "INSERT INTO chat_notifications(recipient_id,sender_id,message_id,created_at,read_at) VALUES(2,1,43,?,0)",
                (now,),
            )
        payload = server.chat_notification_poll_payload(2, 0, bootstrap=True)
        self.assertEqual(len(payload["notifications"]), 1)
        self.assertEqual(payload["notifications"][0]["sender"], "alice")
        self.assertEqual(payload["cursor"], 1)

    def test_authenticated_notification_poll_route_returns_json(self):
        class FakeHandler:
            def cookies(self):
                return {server.CHAT_COOKIE_NAME: "signed-in"}

            def send_bytes(self, data, content_type="text/html; charset=utf-8", status=200, headers=None):
                self.data = json.loads(data.decode("utf-8"))
                self.status = status
                self.content_type = content_type

        handler = FakeHandler()
        with mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "name": "alice"}):
            server.chat_handle_get(handler, urlsplit("/chat/notifications/poll?uid=1&after=0&bootstrap=1"))
        self.assertEqual(handler.status, 200)
        self.assertEqual(handler.data["user_id"], 1)
        self.assertTrue(handler.data["ok"])

    def test_notification_poll_does_not_leak_private_chat_to_nonmembers(self):
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_file_access(relative_path,owner_user_id) VALUES('private/talk.txt',1)")
            db.execute(
                "INSERT INTO chat_messages(message_id,sender_name,body,chat_path) VALUES(30,'bob','secret @alice','private/talk.txt')"
            )
            db.execute(
                "INSERT INTO chat_notifications(recipient_id,sender_id,message_id,created_at) VALUES(3,2,30,200)"
            )

        payload = server.chat_notification_poll_payload(3, 0, bootstrap=False)
        self.assertEqual(payload["notifications"], [])
        self.assertEqual(payload["cursor"], 1)

    def test_mention_ui_uses_the_current_user_and_online_presence(self):
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_file_owner", return_value=7):
            panel = server.chat_document_panel_html({"uid": 7, "name": 'alice" onfocus="bad'}, "token", "chat.txt", "/")
        self.assertIn('data-chat-user="alice&quot; onfocus=&quot;bad"', panel)
        self.assertIn('id="chat-mention-suggestions"', panel)
        self.assertIn('id="chat-path-suggestions"', panel)
        self.assertIn('autocomplete="off"', panel)

        assets = Path(__file__).parents[1] / "filed" / "assets"
        script = (assets / "chat.js").read_text(encoding="utf-8")
        css = (assets / "site.css").read_text(encoding="utf-8")
        self.assertIn("function updateMentionSuggestions()", script)
        self.assertIn("function getPathSuggestionContexts()", script)
        self.assertIn('"/hyperlinks/suggest?q="', script)
        self.assertIn("function choosePathSuggestion(item)", script)
        self.assertIn("function setPathActive(index)", script)
        self.assertIn("onlineUsers.length", script)
        self.assertIn("mentionableUsers.length", script)
        self.assertIn("Ping everyone in this chat", script)
        self.assertIn("offline · queued for next visit", script)
        self.assertIn("currentChatUsername", script)
        self.assertIn('event.key === "ArrowDown"', script)
        self.assertIn("chat-mention-suggestion", css)
        self.assertIn("chat-path-suggestion-type", css)
        self.assertIn('"everyone".indexOf(needle)', script)
        self.assertIn('chat_rate_allowed("mass-ping:"', server_text := (Path(__file__).parents[1] / "filed" / "server.py").read_text(encoding="utf-8"))

    def test_file_browser_heartbeat_polls_for_desktop_mentions(self):
        rendered = server.page("Files", '<div class="file-browser-shell"></div>')
        self.assertIn("/chat/notifications/poll", rendered)
        self.assertIn("new Notification(", rendered)
        self.assertNotIn("function showMentionToast(item,body)", rendered)
        self.assertNotIn("filed-mention-toast", rendered)
        self.assertIn("if(notificationBusy)return;", rendered)
        self.assertIn('Notification.permission==="granted"', rendered)
        self.assertIn("filed-chat-notification-last-shown:", rendered)
        self.assertIn("filed-chat-notification-cursor", rendered)


if __name__ == "__main__":
    unittest.main()
