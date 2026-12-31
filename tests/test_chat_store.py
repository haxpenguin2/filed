import tempfile
import unittest
from pathlib import Path

from filed.chat_store import (append_chat_line, initialize_chat_log, read_chat_log,
                               read_chat_log_before, read_chat_log_window, remove_chat_line, update_chat_line,
                               ensure_chat_log_rows, filter_chat_log_paths)


class ChatStoreTests(unittest.TestCase):
    def test_transcript_appends_timestamped_jsonl_messages(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "chat"
            path = initialize_chat_log(folder)
            append_chat_line(path, 1, "alice", "hello", 1_800_000_000)
            append_chat_line(path, 2, "bob", "reply", 1_800_000_010, reply_to=1)
            rows = read_chat_log(path)
            self.assertEqual([row["id"] for row in rows], [1, 2])
            self.assertEqual(rows[0]["name"], "alice")
            self.assertEqual(rows[1]["text"], "reply")
            self.assertEqual(rows[1]["reply_to"], 1)
            self.assertEqual(len(path.read_text(encoding="utf-8").splitlines()), 2)

    def test_ensure_chat_log_rows_backfills_only_missing_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            path = initialize_chat_log(Path(temp) / "chat")
            append_chat_line(path, 1, "alice", "already here", 1_800_000_000)
            rows = [
                {"message_id": 1, "sender_name": "alice", "body": "already here", "created_at": 1_800_000_000,
                 "reply_to": None, "file_id": None, "attachment_name": None},
                {"message_id": 2, "sender_name": "bob", "body": "backfilled", "created_at": 1_800_000_001,
                 "reply_to": None, "file_id": None, "attachment_name": None},
            ]
            self.assertEqual(ensure_chat_log_rows(path, rows), 1)
            self.assertEqual(ensure_chat_log_rows(path, rows), 0)
            self.assertEqual([row["id"] for row in read_chat_log(path)], [1, 2])

    def test_filter_chat_log_paths_removes_only_known_foreign_chat_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            path = initialize_chat_log(Path(temp) / "chat")
            append_chat_line(path, 1, "alice", "public", 1_800_000_000)
            append_chat_line(path, 2, "bob", "private", 1_800_000_001)
            append_chat_line(path, 99, "legacy", "unindexed legacy text", 1_800_000_002)
            removed = filter_chat_log_paths(path, {1: "chat/chat.txt", 2: "private/dm.txt"})
            self.assertEqual(removed, 1)
            self.assertEqual([row["id"] for row in read_chat_log(path)], [1, 99])

    def test_bad_json_lines_are_ignored(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / "chat"
            path = initialize_chat_log(folder)
            path.write_text("not-json\n", encoding="utf-8")
            self.assertEqual(read_chat_log(path), [])

    def test_windowed_chat_reads_tail_then_only_new_appends(self):
        with tempfile.TemporaryDirectory() as temp:
            path = initialize_chat_log(Path(temp) / "chat")
            for message_id in range(1, 11):
                append_chat_line(path, message_id, "alice", "message %s" % message_id, 1_800_000_000 + message_id)
            latest, cursor, has_more, has_older = read_chat_log_window(path, None, 3)
            self.assertEqual([row["id"] for row in latest], [8, 9, 10])
            self.assertFalse(has_more)
            self.assertTrue(has_older)
            append_chat_line(path, 11, "bob", "new message", 1_800_000_011)
            appended, next_cursor, still_more, _ = read_chat_log_window(path, cursor, 3)
            self.assertEqual([row["id"] for row in appended], [11])
            self.assertFalse(still_more)
            self.assertEqual(next_cursor.split(":", 1)[0], cursor.split(":", 1)[0])
            self.assertGreater(int(next_cursor.split(":", 1)[1]), int(cursor.split(":", 1)[1]))

    def test_older_chat_page_is_bounded_and_reports_remaining_history(self):
        with tempfile.TemporaryDirectory() as temp:
            path = initialize_chat_log(Path(temp) / "chat")
            for message_id in range(1, 13):
                append_chat_line(path, message_id, "alice", "message", 1_800_000_000 + message_id)
            older, has_older = read_chat_log_before(path, 10, 3)
            self.assertEqual([row["id"] for row in older], [7, 8, 9])
            self.assertTrue(has_older)

    def test_cursor_does_not_skip_a_partially_written_message(self):
        with tempfile.TemporaryDirectory() as temp:
            path = initialize_chat_log(Path(temp) / "chat")
            append_chat_line(path, 1, "alice", "first", 1_800_000_000)
            _rows, cursor, _more, _older = read_chat_log_window(path, None, 20)
            with path.open("ab") as stream:
                stream.write(b'{"id":2,"timestamp":1800000001,"name":"bob","text":"sec')
            pending, same_cursor, _more, _older = read_chat_log_window(path, cursor, 20)
            self.assertEqual(pending, [])
            self.assertEqual(same_cursor, cursor)
            with path.open("ab") as stream:
                stream.write(b'ond"}\n')
            completed, _new_cursor, _more, _older = read_chat_log_window(path, cursor, 20)
            self.assertEqual([row["id"] for row in completed], [2])

    def test_appending_to_existing_plain_text_starts_json_on_a_new_line(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "chat.txt"
            path.write_text("Existing file content", encoding="utf-8")
            append_chat_line(path, 1, "alice", "hello", 1_800_000_000)
            raw = path.read_text(encoding="utf-8")
            self.assertTrue(raw.startswith("Existing file content\n{"))
            self.assertEqual([row["id"] for row in read_chat_log(path)], [1])

    def test_update_chat_line_preserves_message_metadata_and_invalidates_poll_cursor(self):
        with tempfile.TemporaryDirectory() as directory:
            path = initialize_chat_log(Path(directory) / "chat")
            append_chat_line(path, 1, "alice", "original", 1_800_000_000, "photo.png", 12, "file-123")
            append_chat_line(path, 2, "bob", "untouched", 1_800_000_010)
            _rows, cursor, _more, _older = read_chat_log_window(path, None, 20)
            self.assertTrue(update_chat_line(path, 1, "corrected text", 1_800_000_050))
            self.assertFalse(update_chat_line(path, 99, "missing", 1_800_000_051))
            rows = read_chat_log(path)
            self.assertEqual(rows[0]["text"], "corrected text")
            self.assertEqual(rows[0]["edited_at"], 1_800_000_050)
            self.assertEqual(rows[0]["timestamp"], 1_800_000_000)
            self.assertEqual(rows[0]["reply_to"], 12)
            self.assertEqual(rows[0]["file_id"], "file-123")
            self.assertEqual(rows[0]["attachment_name"], "photo.png")
            self.assertEqual(rows[1]["text"], "untouched")
            fresh, fresh_cursor, _more, _older = read_chat_log_window(path, cursor, 20)
            self.assertEqual([row["text"] for row in fresh], ["corrected text", "untouched"])
            self.assertNotEqual(fresh_cursor, cursor)

    def test_atomic_transcript_rewrite_invalidates_old_poll_cursor(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "chat.txt"
            for number in range(1, 151):
                append_chat_line(path, number, "alice", "message %s" % number, 100 + number)
            rows, cursor, _more, has_older = read_chat_log_window(path, None, 75)
            self.assertEqual(rows[0]["id"], 76)
            self.assertTrue(has_older)
            self.assertTrue(remove_chat_line(path, 10))
            # An old cursor must reload a fresh tail when the file inode changes.
            fresh, fresh_cursor, _more, _older = read_chat_log_window(path, cursor, 75)
            self.assertEqual(fresh[0]["id"], 76)
            self.assertEqual(fresh[-1]["id"], 150)
            self.assertNotEqual(fresh_cursor, cursor)


if __name__ == "__main__":
    unittest.main()
