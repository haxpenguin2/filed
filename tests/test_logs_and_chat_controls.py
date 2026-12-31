import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


class LogsAndChatControlsTests(unittest.TestCase):
    def test_logs_directory_contains_raw_activity_and_active_users_files(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            root = base / "public"
            root.mkdir()
            manifest = base / "manifest"
            manifest.mkdir()
            log = manifest / "log.txt"
            log.write_text("raw manifest line\n", encoding="utf-8")
            db_path = base / "chat.sqlite3"
            with sqlite3.connect(db_path) as db:
                db.execute("CREATE TABLE file_owners (relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL)")
                db.execute("CREATE TABLE chat_users (user_id INTEGER PRIMARY KEY, username TEXT NOT NULL)")
                db.execute("CREATE TABLE chat_presence (user_id INTEGER PRIMARY KEY, last_seen INTEGER NOT NULL)")
                db.execute("INSERT INTO chat_users(user_id, username) VALUES(1, 'alice')")
                db.execute("INSERT INTO chat_presence(user_id, last_seen) VALUES(1, 99990)")
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "CHAT_DB_PATH", db_path), \
                 mock.patch.object(server, "MANIFEST_DIR", manifest), \
                 mock.patch.object(server, "ACTIVITY_LOG_PATH", log), \
                 mock.patch.object(server, "LOGS_DIR", None), \
                 mock.patch.object(server, "LOGS_ACTIVITY_PATH", None), \
                 mock.patch.object(server, "LOGS_CHANGELOG_PATH", None), \
                 mock.patch.object(server, "LOGS_ACTIVE_USERS_PATH", None), \
                 mock.patch.object(server.time, "time", return_value=100000):
                server.initialize_logs_directory()
                logs = root / "logs"
                self.assertEqual((logs / "manifest.txt").read_text(encoding="utf-8"), "raw manifest line\n")
                self.assertEqual((logs / "log.txt").read_text(encoding="utf-8"), "raw manifest line\n")
                self.assertTrue((logs / "filedchanges.txt").is_file())
                active = (logs / "active-users.txt").read_text(encoding="utf-8")
                self.assertIn("alice", active)
                self.assertEqual(server.file_owner("logs"), -1)
                self.assertEqual(server.file_owner("logs/log.txt"), -1)
                self.assertEqual(server.file_owner("logs/active-users.txt"), -1)
                self.assertEqual(server.file_owner("logs/manifest.txt"), -1)

    def test_activity_events_immediately_update_public_log_mirror(self):
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            manifest = base / "manifest"
            logs = base / "public" / "logs"
            manifest.mkdir()
            logs.mkdir(parents=True)
            activity = manifest / "log.txt"
            activity.write_text("Filed activity log\n", encoding="utf-8")
            with mock.patch.object(server, "MANIFEST_DIR", manifest), \
                 mock.patch.object(server, "ACTIVITY_LOG_PATH", activity), \
                 mock.patch.object(server, "LOGS_ACTIVITY_PATH", logs / "log.txt"), \
                 mock.patch.object(server, "LOGS_CHANGELOG_PATH", logs / "filedchanges.txt"):
                server.record_file_activity("alice", "UPLOAD_FILE", "hello.txt")
                mirrored = (logs / "log.txt").read_text(encoding="utf-8")
                self.assertIn("alice | UPLOAD_FILE | hello.txt", mirrored)

    def test_active_user_snapshot_includes_recent_users_only(self):
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "chat.sqlite3"
            with sqlite3.connect(db_path) as db:
                db.execute("CREATE TABLE chat_users (user_id INTEGER PRIMARY KEY, username TEXT NOT NULL)")
                db.execute("CREATE TABLE chat_presence (user_id INTEGER PRIMARY KEY, last_seen INTEGER NOT NULL)")
                db.execute("INSERT INTO chat_users VALUES (1, 'recent')")
                db.execute("INSERT INTO chat_presence VALUES (1, 99950)")
                db.execute("INSERT INTO chat_users VALUES (2, 'stale')")
                db.execute("INSERT INTO chat_presence VALUES (2, 90000)")
            with mock.patch.object(server, "CHAT_DB_PATH", db_path):
                snapshot = server.active_users_snapshot_text(now=100000)
            self.assertIn("recent", snapshot)
            self.assertNotIn("stale", snapshot)
            self.assertIn("Active window: 75 seconds", snapshot)

    def test_chat_embed_exposes_visible_action_buttons(self):
        with mock.patch.object(server, "chat_csrf", return_value="csrf-test"), \
             mock.patch.object(server, "chat_file_owner", return_value=7):
            body = server.chat_document_panel_html(
                {"uid": 7, "name": "alice"}, "chat-session", "chat/chat.txt", "/"
            )
        for control in (
            'class="chat-action-toolbar"', 'id="chat-attach-button"',
            'id="chat-server-file-open"', 'id="chat-emoji-toggle"',
            'id="chat-online-toggle"', 'id="chat-notifications-enable"', 'id="chat-send"',
        ):
            self.assertIn(control, body)
        self.assertNotIn('class="chat-legacy-controls"', body)
        self.assertNotIn('chat-load-older', body)

    def test_chat_history_loads_automatically_when_scrolling_up(self):
        js = (Path(__file__).parents[1] / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn("function maybeLoadOlderOnScroll(event)", js)
        self.assertIn("function observeHistorySentinel()", js)
        self.assertIn('new window.IntersectionObserver', js)
        self.assertIn('app.addEventListener("wheel", wheelHistoryFallback, true)', js)
        self.assertIn('app.addEventListener("touchmove", touchHistoryMove, true)', js)
        self.assertIn("if (data.oldest_id && (!oldestId || Number(data.oldest_id) < Number(oldestId))) oldestId = Number(data.oldest_id);", js)
        self.assertIn("function ensureHistorySentinel()", js)
        self.assertNotIn('byId("chat-load-older")', js)

    def test_inline_chat_transcript_is_a_bounded_scrollport(self):
        css = (Path(__file__).parents[1] / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        release_layer = css.split("/* Filed 1.2.44: make the embedded transcript", 1)[1]
        self.assertIn("height:74vh !important", release_layer)
        self.assertIn("height:0 !important", release_layer)
        self.assertIn("overflow-y:scroll !important", release_layer)
        self.assertIn("flex:1 1 0px !important", release_layer)
        self.assertIn("html body .chat-page .chat-document-panel .chat-transcript-wrap", css)
        self.assertIn("overflow-y:auto !important", css)

    def test_chat_js_wires_attach_and_online_controls(self):
        js = (Path(__file__).parents[1] / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn('byId("chat-attach-button").onclick', js)
        self.assertIn('byId("chat-online-toggle").onclick', js)
        self.assertNotIn('chat-help-button', js)
        self.assertIn('chat-message-actions-inline', js)

    def test_message_actions_are_hover_revealed_and_group_rows_have_no_dividers(self):
        root = Path(__file__).parents[1]
        css = (root / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        js = (root / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        release_layer = css.split("/* Filed 1.2.18: message actions", 1)[1]
        self.assertIn(".chat-message:hover .chat-message-actions-inline", release_layer)
        self.assertIn("@media (hover: none), (pointer: coarse)", release_layer)
        self.assertIn(".chat-message.actions-open .chat-message-actions-inline", release_layer)
        self.assertIn(".chat-message-group .chat-message", release_layer)
        self.assertIn("border-bottom: 0 !important", release_layer)
        self.assertIn('elem("button", "chat-message-more", "⋯")', js)
        self.assertIn('moreButton.setAttribute("aria-expanded"', js)
        self.assertIn('item.className += " actions-open"', js)

    def test_general_files_heartbeat_updates_active_user_timestamp(self):
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "chat.sqlite3"
            with sqlite3.connect(db_path) as db:
                db.execute("CREATE TABLE chat_presence (user_id INTEGER PRIMARY KEY, last_seen INTEGER NOT NULL)")
            with mock.patch.object(server, "CHAT_DB_PATH", db_path), \
                 mock.patch.object(server.time, "time", return_value=123456):
                server.touch_chat_presence(42)
            with sqlite3.connect(db_path) as db:
                row = db.execute("SELECT last_seen FROM chat_presence WHERE user_id=42").fetchone()
            self.assertEqual(row[0], 123456)

    def test_filesystem_pages_include_presence_heartbeat(self):
        rendered = server.page("Files", '<div class="file-browser-shell"></div>')
        self.assertIn('r.open("GET","/presence",true)', rendered)
        self.assertIn('window.setInterval(ping,30000)', rendered)

    def test_admin_styles_use_regular_files_palette(self):
        css = (Path(__file__).parents[1] / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn("Admin is the same Filed filesystem UI", css)
        self.assertIn(".admin-shell .file-table { border:0 !important; background:transparent !important; }", css)
        self.assertIn(".admin-shell button,.admin-shell .button { background:#252525", css)


if __name__ == "__main__":
    unittest.main()
