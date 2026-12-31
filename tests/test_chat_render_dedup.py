import tempfile
import unittest
from pathlib import Path

from filed.chat_store import append_chat_line, read_chat_log_window, update_chat_line


class ChatRenderDedupTests(unittest.TestCase):
    def test_chat_script_initializes_once_per_chatfile_path_and_stops_previous_instance(self):
        script = (Path(__file__).parents[1] / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn('data-filed-chat-initialized-path', script)
        self.assertIn('window.__filedChatInstance', script)
        self.assertIn('previousInstance.stop()', script)
        self.assertIn('function stopChatInstance()', script)
        self.assertIn('window.clearInterval(chatPollTimer)', script)
        self.assertIn('window.clearInterval(chatTypingHeartbeatTimer)', script)
        self.assertIn('function isCurrentChatInstance()', script)
        self.assertIn('if (!isCurrentChatInstance()) { stopChatInstance(); return; }', script)

    def test_renderers_check_live_dom_before_appending_duplicate_ids(self):
        script = (Path(__file__).parents[1] / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn('function existingRenderedMessage(messageId)', script)
        self.assertIn('function dedupeRenderedMessageDom()', script)
        self.assertIn('if (renderedMessageIds[messageKey] || !!existingNode)', script)
        self.assertIn('if (renderedMessageIds[messageKey] || existingRenderedMessage(message.id))', script)
        self.assertIn('dedupeRenderedMessageDom();', script)

    def test_incremental_and_history_renderers_dedupe_by_message_id(self):
        script = (Path(__file__).parents[1] / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        render_start = script.index("function renderMessages(messages, initial)")
        prepend_start = script.index("function prependOlderMessages(messages)", render_start)
        listening_start = script.index("function refreshListening()", prepend_start)
        incremental = script[render_start:prepend_start]
        history = script[prepend_start:listening_start]

        self.assertIn("if (renderedMessageIds[messageKey] || !!existingNode)", incremental)
        self.assertIn("renderedMessageIds[messageKey] = true;", incremental)
        self.assertIn("if (renderedMessageIds[messageKey] || existingRenderedMessage(message.id))", history)
        self.assertIn("renderedMessageIds[messageKey] = true;", history)
        self.assertIn("renderedMessageIds = Object.create(null);", script)

    def test_transcript_rewrite_replays_existing_ids_that_frontend_must_skip(self):
        with tempfile.TemporaryDirectory() as folder:
            transcript = Path(folder) / "chat.txt"
            for message_id in (1, 2, 3):
                append_chat_line(transcript, message_id, "alice", "message %d" % message_id, 1_700_000_000 + message_id)

            initial, cursor, _has_more, _has_older = read_chat_log_window(transcript, None, 75)
            self.assertEqual([item["id"] for item in initial], [1, 2, 3])

            # Editing rewrites the transcript atomically and changes its inode.
            self.assertTrue(update_chat_line(transcript, 2, "edited message", 1_700_000_100))
            replay, next_cursor, _has_more, _has_older = read_chat_log_window(transcript, cursor, 100)

            self.assertEqual([item["id"] for item in replay], [1, 2, 3])
            self.assertNotEqual(next_cursor, cursor)
            self.assertEqual(replay[1]["text"], "edited message")


if __name__ == "__main__":
    unittest.main()
