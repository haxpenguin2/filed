import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server
from filed.chat_store import append_chat_line, read_chat_log


class ChatFileMarkerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.root = base / "public"
        self.root.mkdir()
        self.private = base / "private"
        self.private.mkdir()
        self.db_path = self.private / "chat.sqlite3"
        self.public_uploads = self.root / "uploads" / "chat"
        self.public_uploads.mkdir(parents=True)
        self.private_uploads = self.private / "uploads"
        self.private_uploads.mkdir()
        with sqlite3.connect(self.db_path) as db:
            db.execute("CREATE TABLE chat_file_settings (relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL, updated_at INTEGER NOT NULL)")
            db.execute("CREATE TABLE file_owners (relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL)")
            db.execute("CREATE TABLE chat_users (user_id INTEGER PRIMARY KEY, username TEXT NOT NULL)")
            db.executemany("INSERT INTO chat_users(user_id,username) VALUES(?,?)", [(7, "alice"), (8, "bob"), (9, "eve")])
            db.execute("CREATE TABLE chat_file_access (relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL, updated_at INTEGER NOT NULL)")
            db.execute("CREATE TABLE chat_file_members (relative_path TEXT NOT NULL, user_id INTEGER NOT NULL, added_at INTEGER NOT NULL, PRIMARY KEY(relative_path,user_id))")
            db.execute("CREATE TABLE chat_files (file_id TEXT PRIMARY KEY, chat_path TEXT NOT NULL DEFAULT '', source_path TEXT NOT NULL DEFAULT '', storage_name TEXT NOT NULL DEFAULT '')")
            db.execute("CREATE TABLE chat_messages (message_id INTEGER PRIMARY KEY, chat_path TEXT NOT NULL DEFAULT 'chat/chat.txt')")
        for name, value in (("ROOT", self.root), ("CHAT_ROOT", self.private), ("CHAT_DB_PATH", self.db_path), ("CHAT_SECRET", b"test-secret-32-bytes-long-enough!!"), ("CHAT_UPLOAD_ROOT", self.private_uploads), ("CHAT_PUBLIC_UPLOAD_ROOT", self.public_uploads)):
            patcher = mock.patch.object(server, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def mark(self, path, owner=7):
        with server.chat_db() as db:
            db.execute(
                "INSERT OR REPLACE INTO chat_file_settings(relative_path,owner_user_id,updated_at) VALUES(?,?,?)",
                (path, owner, 1),
            )

    def test_renamed_chat_txt_keeps_transcript_in_public_file(self):
        (self.root / "chat").mkdir()
        original = self.root / "chat" / "chat.txt"
        original.write_text("", encoding="utf-8")
        selected = server.chat_log_path_for("chat/chat.txt")
        append_chat_line(selected, 1, "alice", "hello", 1_800_000_000)

        renamed = self.root / "chat" / "hangout.txt"
        original.rename(renamed)
        server.remap_chat_file_settings("chat/chat.txt", "chat/hangout.txt")

        transcript = server.chat_log_path_for("chat/hangout.txt")
        self.assertEqual(transcript, renamed)
        self.assertEqual([row["text"] for row in read_chat_log(transcript)], ["hello"])

    def test_marked_file_renamed_to_chat_txt_keeps_private_sidecar(self):
        source = self.root / "conversation.bin"
        source.write_bytes(b"original file bytes")
        self.mark("conversation.bin")
        original = server.chat_log_path_for("conversation.bin")
        append_chat_line(original, 1, "bob", "sidecar history", 1_800_000_000)

        destination = self.root / "chat.txt"
        source.rename(destination)
        server.remap_chat_file_settings("conversation.bin", "chat.txt")

        transcript = server.chat_log_path_for("chat.txt")
        self.assertNotEqual(transcript, destination)
        self.assertEqual([row["text"] for row in read_chat_log(transcript)], ["sidecar history"])
        self.assertEqual(destination.read_bytes(), b"original file bytes")

    def test_folder_remap_does_not_match_percent_or_underscore_siblings(self):
        self.mark("a%_folder/chat-data.bin")
        self.mark("aXXfolder/other.bin")
        server.remap_chat_file_settings("a%_folder", "renamed")
        with server.chat_db() as db:
            paths = {row["relative_path"] for row in db.execute("SELECT relative_path FROM chat_file_settings")}
        self.assertEqual(paths, {"renamed/chat-data.bin", "aXXfolder/other.bin"})

    def test_deleted_folder_removes_only_its_exact_descendants(self):
        self.mark("folder%_/talk.bin")
        self.mark("folderXX/talk.bin")
        server.remove_chat_file_settings("folder%_")
        with server.chat_db() as db:
            paths = {row["relative_path"] for row in db.execute("SELECT relative_path FROM chat_file_settings")}
        self.assertEqual(paths, {"folderXX/talk.bin"})

    def test_private_chat_is_only_available_to_owner_and_selected_members(self):
        room = self.root / "alice"
        room.mkdir()
        transcript = room / "chat.txt"
        transcript.write_text("", encoding="utf-8")
        with server.chat_db() as db:
            db.execute("INSERT INTO file_owners(relative_path,owner_user_id) VALUES(?,?)", ("alice/chat.txt", 7))

        server.save_chat_file_access("alice/chat.txt", 7, True, ["8"])

        self.assertTrue(server.can_access_chat_file("alice/chat.txt", 7))
        self.assertTrue(server.can_access_chat_file("alice/chat.txt", 8))
        self.assertFalse(server.can_access_chat_file("alice/chat.txt", 9))
        self.assertFalse(server.can_access_chat_file("alice/chat.txt", None))

    def test_private_chat_access_page_lists_selected_members(self):
        room = self.root / "alice"
        room.mkdir()
        transcript = room / "chat.txt"
        transcript.write_text("", encoding="utf-8")
        with server.chat_db() as db:
            db.execute("INSERT INTO file_owners(relative_path,owner_user_id) VALUES(?,?)", ("alice/chat.txt", 7))
        server.save_chat_file_access("alice/chat.txt", 7, True, ["8"])

        class FakeHandler:
            def respond_page(self, title, body, status=200, headers=None):
                self.title = title
                self.body = body

        handler = FakeHandler()
        server.chat_access_page(handler, {"uid": 7, "name": "alice"}, "session-token", "alice/chat.txt")
        self.assertIn('value="8" checked', handler.body)
        self.assertIn('value="9"', handler.body)
        self.assertNotIn('value="9" checked', handler.body)
        self.assertIn("Private chat", handler.body)

    def test_private_chat_files_are_excluded_from_public_ticket_picker(self):
        room = self.root / "alice"
        room.mkdir()
        (room / "chat.txt").write_text("", encoding="utf-8")
        (room / "public.txt").write_text("public", encoding="utf-8")
        with server.chat_db() as db:
            db.execute("INSERT INTO file_owners(relative_path,owner_user_id) VALUES(?,?)", ("alice/chat.txt", 7))
        server.save_chat_file_access("alice/chat.txt", 7, True, ["8"])

        listed = {path for path, _ in server.shared_files_for_ticket_picker()}
        self.assertNotIn("alice/chat.txt", listed)
        self.assertIn("alice/public.txt", listed)

    def test_private_chat_moves_legacy_uploads_out_of_public_tree(self):
        room = self.root / "alice"
        room.mkdir()
        (room / "chat.txt").write_text("", encoding="utf-8")
        public_attachment = self.public_uploads / "legacy-upload.png"
        public_attachment.write_bytes(b"private attachment")
        with server.chat_db() as db:
            db.execute("INSERT INTO file_owners(relative_path,owner_user_id) VALUES(?,?)", ("alice/chat.txt", 7))
            db.execute("INSERT INTO chat_files(file_id,chat_path,storage_name) VALUES(?,?,?)",
                       ("legacy123", "alice/chat.txt", "legacy-upload.png"))

        server.save_chat_file_access("alice/chat.txt", 7, True, ["8"])

        self.assertFalse(public_attachment.exists())
        self.assertEqual((self.private_uploads / "legacy-upload.png").read_bytes(), b"private attachment")
        self.assertEqual((self.private_uploads / "legacy-upload.png").stat().st_mode & 0o777, 0o600)

    def test_private_chat_attachments_require_both_chat_and_source_access(self):
        room = self.root / "alice"
        room.mkdir()
        (room / "chat.txt").write_text("", encoding="utf-8")
        (room / "secret.bin").write_bytes(b"secret")
        with server.chat_db() as db:
            db.execute("INSERT INTO file_owners(relative_path,owner_user_id) VALUES(?,?)", ("alice/chat.txt", 7))
            db.execute("INSERT INTO file_owners(relative_path,owner_user_id) VALUES(?,?)", ("alice/secret.bin", 7))
        server.save_chat_file_access("alice/chat.txt", 7, True, ["8"])
        self.mark("alice/secret.bin", owner=7)
        server.save_chat_file_access("alice/secret.bin", 7, True, ["9"])
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_files(file_id,chat_path,source_path) VALUES(?,?,?)",
                       ("attachment123", "alice/chat.txt", "alice/secret.bin"))

        self.assertFalse(server.can_access_chat_attachment("attachment123", 8))
        self.assertFalse(server.can_access_chat_attachment("attachment123", 9))
        self.assertTrue(server.can_access_chat_attachment("attachment123", 7))

    def test_private_chat_txt_moves_public_transcript_into_private_sidecar(self):
        room = self.root / "alice"
        room.mkdir()
        transcript = room / "chat.txt"
        append_chat_line(transcript, 1, "alice", "secret message", 1_800_000_000)
        with server.chat_db() as db:
            db.execute("INSERT INTO file_owners(relative_path,owner_user_id) VALUES(?,?)", ("alice/chat.txt", 7))

        server.save_chat_file_access("alice/chat.txt", 7, True, ["8"])
        private_log = server.chat_log_path_for("alice/chat.txt")

        self.assertNotEqual(private_log, transcript)
        self.assertEqual(transcript.read_bytes(), b"")
        self.assertEqual([row["text"] for row in read_chat_log(private_log)], ["secret message"])

    def test_only_chat_owner_can_change_private_members(self):
        room = self.root / "alice"
        room.mkdir()
        (room / "chat.txt").write_text("", encoding="utf-8")
        with server.chat_db() as db:
            db.execute("INSERT INTO file_owners(relative_path,owner_user_id) VALUES(?,?)", ("alice/chat.txt", 7))

        with self.assertRaisesRegex(ValueError, "Only the chat file owner"):
            server.save_chat_file_access("alice/chat.txt", 9, True, ["8"])

    def test_private_chat_acl_and_members_follow_renames(self):
        room = self.root / "alice"
        room.mkdir()
        (room / "talk.bin").write_bytes(b"file")
        self.mark("alice/talk.bin", owner=7)
        server.save_chat_file_access("alice/talk.bin", 7, True, ["8"])

        server.remap_chat_file_settings("alice/talk.bin", "alice/new-talk.bin")

        self.assertTrue(server.can_access_chat_file("alice/new-talk.bin", 8))
        self.assertFalse(server.can_access_chat_file("alice/new-talk.bin", 9))
        self.assertTrue(server.can_access_chat_file("alice/talk.bin", 9))


if __name__ == "__main__":
    unittest.main()
