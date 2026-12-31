import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server
from filed.chat_store import append_chat_line


ROOT = Path(__file__).parents[1]


class ChatLegacyAudioAndReactionClearTests(unittest.TestCase):
    def test_audio_fallback_is_loaded_globally_and_covers_native_audio(self):
        server_source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        compat = (ROOT / "filed" / "assets" / "audio-compat.js").read_text(encoding="utf-8")
        chat = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        voice = (ROOT / "filed" / "assets" / "voice.js").read_text(encoding="utf-8")
        self.assertIn('/assets/audio-compat.js', server_source)
        self.assertIn('"audio-compat.js": "application/javascript; charset=utf-8"', server_source)
        self.assertIn('new window.Audio()', compat)
        self.assertIn('nativeAudio.srcObject', compat)
        self.assertIn('addEvent(nativeAudio, "error"', compat)
        self.assertIn('addEvent(nativeAudio, "play"', compat)
        self.assertIn('if (nativePlayRequested) startFallback();', compat)
        self.assertIn('The browser blocked alternate playback. Try pressing the normal Play control again.', compat)
        self.assertNotIn('Play with JS Audio', compat)
        self.assertNotIn('JS Audio button', compat)
        self.assertIn('window.FILED_AUDIO.reportFailure(el', voice)
        self.assertNotIn('JS Audio button', voice)
        self.assertIn('new Audio(audioUrl)', chat)
        self.assertIn('/assets/chat-notification.wav', chat)
        self.assertTrue((ROOT / "filed" / "assets" / "chat-notification.wav").is_file())

    def test_about_me_window_uses_themed_profile_sections(self):
        server_source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('class="chat-profile-identity"', server_source)
        self.assertIn('class="chat-profile-section"', server_source)
        self.assertNotIn('<h3>ABOUT ME</h3>', server_source)
        self.assertIn('id="chat-profile-roles"', server_source)
        self.assertNotIn('id="chat-profile-avatar"', server_source)
        self.assertNotIn('id="chat-profile-account-id"', server_source)
        self.assertNotIn('class="chat-profile-filebar"', server_source)
        self.assertNotIn('ABOUTME.TXT', server_source)
        self.assertIn('.chat-profile-aboutme', css)
        self.assertIn('.chat-profile-roles', css)
        self.assertIn('.chat-profile-card.chat-profile-owner', css)
        self.assertIn('filed-profile-border-shimmer', css)

    def test_in_site_mentions_tray_is_removed_and_history_is_scroll_loaded(self):
        server_source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        chat = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertNotIn('id="chat-notifications-toggle"', server_source)
        self.assertNotIn('id="chat-notifications-read-all"', server_source)
        self.assertNotIn('id="chat-notification-panel"', server_source)
        self.assertNotIn('renderNotifications(', chat)
        self.assertNotIn('chat-notification-item', chat)
        self.assertIn('id="chat-notifications-enable"', server_source)
        self.assertIn('Notification.requestPermission()', chat)
        self.assertIn('transcriptBox.addEventListener("scroll", maybeLoadOlderOnScroll', chat)
        self.assertIn('new window.IntersectionObserver', chat)
        self.assertIn('function ensureHistorySentinel()', chat)
        self.assertIn('app.addEventListener("wheel", wheelHistoryFallback, true)', chat)
        self.assertIn('app.addEventListener("DOMMouseScroll", wheelHistoryFallback, true)', chat)
        self.assertIn('app.addEventListener("scroll", maybeLoadOlderOnScroll, true)', chat)
        self.assertIn('function findHistoryScrollElement(eventTarget)', chat)
        self.assertIn('id = "chat-history-loading"', chat)
        self.assertIn('app.addEventListener("touchmove", touchHistoryMove, true)', chat)
        self.assertIn('Number(data.oldest_id) < Number(oldestId)', chat)
        self.assertIn('data.has_older !== null && data.has_older !== undefined', chat)
        self.assertIn('has_older": None if has_older is None else bool(has_older)', server_source)
        self.assertIn('AND m.message_id<? ORDER BY m.message_id DESC LIMIT ?', server_source)

    def test_database_poll_cursor_does_not_replay_after_transcript_rewrite(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            log_path = root / "chat.txt"
            db_path = root / "chat.sqlite3"
            for message_id in range(1, 90):
                append_chat_line(log_path, message_id, "alice", "history %d" % message_id, 1_800_000_000 + message_id)
            with sqlite3.connect(db_path) as db:
                db.executescript("""
                    CREATE TABLE chat_messages(
                        message_id INTEGER PRIMARY KEY, sender_key TEXT, sender_name TEXT, body TEXT,
                        reply_to INTEGER, file_id TEXT, created_at INTEGER, chat_path TEXT, edited_at INTEGER DEFAULT 0
                    );
                    CREATE TABLE chat_reactions(message_id INTEGER, emoji TEXT, reactor TEXT);
                    CREATE TABLE chat_files(
                        file_id TEXT PRIMARY KEY, storage_name TEXT, original_name TEXT, mime_type TEXT,
                        size INTEGER, uploader TEXT, created_at INTEGER, source_path TEXT DEFAULT '', chat_path TEXT DEFAULT ''
                    );
                    CREATE TABLE chat_emojis(
                        emoji_id TEXT PRIMARY KEY, shortcode TEXT, storage_name TEXT, original_name TEXT,
                        mime_type TEXT, uploader TEXT, created_at INTEGER
                    );
                """)
                db.executemany(
                    "INSERT INTO chat_messages(message_id,sender_key,sender_name,body,created_at,chat_path) VALUES(?,?,?,?,?,?)",
                    [(mid, "u:1", "alice", "history %d" % mid, 1_800_000_000 + mid, "chat/chat.txt")
                     for mid in range(1, 90)],
                )
            with mock.patch.object(server, "CHAT_DB_PATH", db_path), \
                 mock.patch.object(server, "chat_role_presentation", return_value={}):
                initial = server.chat_messages_payload(log_path=log_path, chat_path="chat/chat.txt")
                self.assertTrue(initial["has_older"])
                self.assertEqual([message["id"] for message in initial["messages"]], list(range(15, 90)))
                self.assertTrue(str(initial["cursor"]).startswith("db:89:"))
                # Simulate an edit/delete replacing the JSONL file while a browser polls.
                log_path.write_text("rewritten transcript with old duplicate lines\n", encoding="utf-8")
                unchanged = server.chat_messages_payload(
                    log_path=log_path, cursor=initial["cursor"], chat_path="chat/chat.txt"
                )
                self.assertEqual(unchanged["messages"], [])
                with server.chat_db() as db:
                    db.execute(
                        "INSERT INTO chat_messages(message_id,sender_key,sender_name,body,created_at,chat_path) VALUES(?,?,?,?,?,?)",
                        (90, "u:1", "alice", "new message", 1_800_000_090, "chat/chat.txt"),
                    )
                append_chat_line(log_path, 90, "alice", "new message", 1_800_000_090)
                incremental = server.chat_messages_payload(
                    log_path=log_path, cursor=unchanged["cursor"], chat_path="chat/chat.txt"
                )
            self.assertEqual([message["id"] for message in incremental["messages"]], [90])
            self.assertIsNone(incremental["has_older"])

    def test_reaction_payload_identifies_only_the_viewers_own_reactions(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            db_path = root / "chat.sqlite3"
            log_path = root / "chat.txt"
            append_chat_line(log_path, 1, "alice", "hello", 1_800_000_000)
            with sqlite3.connect(db_path) as db:
                db.executescript("""
                    CREATE TABLE chat_messages (
                        message_id INTEGER PRIMARY KEY, sender_name TEXT NOT NULL,
                        sender_key TEXT NOT NULL, body TEXT NOT NULL, reply_to INTEGER,
                        file_id TEXT, created_at INTEGER NOT NULL, chat_path TEXT NOT NULL,
                        edited_at INTEGER NOT NULL DEFAULT 0
                    );
                    CREATE TABLE chat_reactions (
                        message_id INTEGER NOT NULL, reactor TEXT NOT NULL, emoji TEXT NOT NULL,
                        PRIMARY KEY(message_id, reactor, emoji)
                    );
                    CREATE TABLE chat_files (
                        file_id TEXT PRIMARY KEY, storage_name TEXT NOT NULL, original_name TEXT NOT NULL,
                        mime_type TEXT NOT NULL, size INTEGER NOT NULL, uploader TEXT NOT NULL,
                        created_at INTEGER NOT NULL, source_path TEXT NOT NULL DEFAULT '', chat_path TEXT NOT NULL DEFAULT ''
                    );
                    CREATE TABLE chat_emojis (
                        emoji_id TEXT PRIMARY KEY, shortcode TEXT NOT NULL, storage_name TEXT NOT NULL,
                        original_name TEXT NOT NULL, mime_type TEXT NOT NULL, uploader TEXT NOT NULL,
                        created_at INTEGER NOT NULL
                    );
                    INSERT INTO chat_messages(message_id,sender_name,sender_key,body,created_at,chat_path)
                        VALUES(1,'alice','u:1','hello',1800000000,'chat/chat.txt');
                    INSERT INTO chat_reactions(message_id,reactor,emoji) VALUES(1,'u:1','👍');
                    INSERT INTO chat_reactions(message_id,reactor,emoji) VALUES(1,'u:2','👍');
                    INSERT INTO chat_reactions(message_id,reactor,emoji) VALUES(1,'u:2','❤️');
                """)
            with mock.patch.object(server, "CHAT_DB_PATH", db_path), \
                 mock.patch.object(server, "chat_role_presentation", return_value={}), \
                 mock.patch.object(server, "chat_user_can_moderate", return_value=False), \
                 mock.patch.object(server, "chat_file_owner", return_value=-1):
                payload = server.chat_messages_payload(
                    log_path=log_path, chat_path="chat/chat.txt", viewer_user_id=1, viewer_reactor="u:1"
                )
            message = payload["messages"][0]
            self.assertEqual(message["reactions"], {"👍": 2, "❤️": 1})
            self.assertEqual(message["my_reactions"], ["👍"])

    def test_reaction_chips_can_toggle_own_reaction_off(self):
        chat = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn('function renderReactionBar(message)', chat)
        self.assertIn('reaction.title = isMine ? "Remove your reaction" : "Add your reaction";', chat)
        self.assertIn('setReactionState(message, emoji);', chat)
        self.assertIn('message.my_reactions = mine;', chat)


if __name__ == "__main__":
    unittest.main()
