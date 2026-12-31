import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


ROOT = Path(__file__).parents[1]
PNG = b"\x89PNG\r\n\x1a\n" + b"test-png"


class CustomEmojiEditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.emoji_root = self.root / "emojis"
        self.emoji_root.mkdir()
        self.db_path = self.root / "chat.sqlite3"
        self.emoji_id = "A" * 32
        self.old_storage = "B" * 32 + ".png"
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE chat_emojis (
                    emoji_id TEXT PRIMARY KEY, shortcode TEXT NOT NULL UNIQUE,
                    storage_name TEXT NOT NULL, original_name TEXT NOT NULL,
                    mime_type TEXT NOT NULL, uploader TEXT NOT NULL,
                    created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE chat_files (
                    file_id TEXT PRIMARY KEY, storage_name TEXT NOT NULL,
                    original_name TEXT NOT NULL, mime_type TEXT NOT NULL,
                    size INTEGER NOT NULL, uploader TEXT NOT NULL,
                    created_at INTEGER NOT NULL, source_path TEXT NOT NULL DEFAULT '',
                    chat_path TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE chat_messages (
                    message_id INTEGER PRIMARY KEY, sender_name TEXT, sender_key TEXT,
                    body TEXT, reply_to INTEGER, file_id TEXT, created_at INTEGER,
                    chat_path TEXT, edited_at INTEGER DEFAULT 0
                );
                CREATE TABLE chat_reactions (
                    message_id INTEGER, reactor TEXT, emoji TEXT
                );
                INSERT INTO chat_emojis VALUES(
                    'AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA', 'party_blob',
                    'BBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB.png', 'old.png',
                    'image/png', 'alice', 100, 100000
                );
            """)
        (self.emoji_root / self.old_storage).write_bytes(PNG)
        self.patches = [
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
            mock.patch.object(server, "CHAT_EMOJI_ROOT", self.emoji_root),
            mock.patch.object(server, "ROOT", self.root),
        ]
        for patcher in self.patches:
            patcher.start()

    def tearDown(self):
        for patcher in reversed(self.patches):
            patcher.stop()
        self.temp.cleanup()

    def staged_png(self, name="replacement.png", data=PNG):
        path = self.root / name
        path.write_bytes(data)
        return path

    def read_emoji(self):
        db = sqlite3.connect(self.db_path)
        try:
            db.row_factory = sqlite3.Row
            return db.execute("SELECT * FROM chat_emojis WHERE emoji_id=?", (self.emoji_id,)).fetchone()
        finally:
            db.close()

    def test_original_uploader_can_replace_image_without_changing_emoji_identity(self):
        staged = self.staged_png()
        with mock.patch.object(server, "chat_user_can_moderate", return_value=False):
            result = server.chat_replace_emoji_image(
                self.emoji_id, "alice", 1, "replacement.png", staged
            )
        row = self.read_emoji()
        self.assertEqual(result["id"], self.emoji_id)
        self.assertEqual(result["shortcode"], "party_blob")
        self.assertEqual(row["shortcode"], "party_blob")
        self.assertEqual(row["uploader"], "alice")
        self.assertEqual(row["original_name"], "replacement.png")
        self.assertEqual(row["mime_type"], "image/png")
        self.assertGreater(row["updated_at"], 100000)
        self.assertFalse((self.emoji_root / self.old_storage).exists())
        self.assertEqual((self.emoji_root / row["storage_name"]).read_bytes(), PNG)
        self.assertIn("&v=" + str(row["updated_at"]), result["url"])

    def test_another_user_cannot_replace_emoji_unless_they_are_a_moderator(self):
        staged = self.staged_png()
        with mock.patch.object(server, "chat_user_can_moderate", return_value=False):
            with self.assertRaisesRegex(ValueError, "Only the emoji uploader"):
                server.chat_replace_emoji_image(
                    self.emoji_id, "bob", 2, "replacement.png", staged
                )
        self.assertEqual(self.read_emoji()["storage_name"], self.old_storage)
        self.assertTrue((self.emoji_root / self.old_storage).exists())

    def test_moderator_can_replace_another_users_emoji(self):
        staged = self.staged_png()
        with mock.patch.object(server, "chat_user_can_moderate", return_value=True):
            result = server.chat_replace_emoji_image(
                self.emoji_id, "bob", 2, "replacement.png", staged
            )
        self.assertEqual(result["shortcode"], "party_blob")
        self.assertNotEqual(self.read_emoji()["storage_name"], self.old_storage)

    def test_invalid_image_content_is_rejected_without_touching_existing_image(self):
        staged = self.staged_png(data=b"not a png")
        with mock.patch.object(server, "chat_user_can_moderate", return_value=False):
            with self.assertRaisesRegex(ValueError, "does not contain a supported image"):
                server.chat_replace_emoji_image(
                    self.emoji_id, "alice", 1, "replacement.png", staged
                )
        self.assertEqual(self.read_emoji()["storage_name"], self.old_storage)
        self.assertTrue((self.emoji_root / self.old_storage).exists())

    def test_chat_payload_exposes_edit_permission_to_uploader_and_moderators(self):
        self.assertTrue(server.chat_emoji_payload(self.read_emoji(), can_edit=True)["can_edit"])
        self.assertFalse(server.chat_emoji_payload(self.read_emoji(), can_edit=False)["can_edit"])

    def test_chat_api_marks_only_the_uploader_or_moderators_as_editable(self):
        log_path = self.root / "chat.txt"
        log_path.write_text("", encoding="utf-8")
        common_patches = [
            mock.patch.object(server, "chat_role_presentation", return_value={}),
            mock.patch.object(server, "chat_file_owner", return_value=-1),
        ]
        for patcher in common_patches:
            patcher.start()
        try:
            with mock.patch.object(server, "chat_user_can_moderate", return_value=False):
                owner_payload = server.chat_messages_payload(
                    log_path=log_path, chat_path="chat/chat.txt", viewer_user_id=1, viewer_name="alice"
                )
                other_payload = server.chat_messages_payload(
                    log_path=log_path, chat_path="chat/chat.txt", viewer_user_id=2, viewer_name="bob"
                )
            with mock.patch.object(server, "chat_user_can_moderate", return_value=True):
                moderator_payload = server.chat_messages_payload(
                    log_path=log_path, chat_path="chat/chat.txt", viewer_user_id=3, viewer_name="carol"
                )
        finally:
            for patcher in reversed(common_patches):
                patcher.stop()
        self.assertTrue(owner_payload["emojis"][0]["can_edit"])
        self.assertFalse(other_payload["emojis"][0]["can_edit"])
        self.assertTrue(moderator_payload["emojis"][0]["can_edit"])

    def test_image_version_is_added_to_chat_and_text_preview_urls(self):
        row = self.read_emoji()
        payload = server.chat_emoji_payload(row)
        self.assertIn("&v=100000", payload["url"])
        lookup = server.chat_emoji_preview_lookup()
        self.assertEqual(lookup["party_blob"], {"id": self.emoji_id, "version": 100000})
        rendered = server.render_text_preview(
            "Look :party_blob:", "notes/readme.txt", "/media",
            {"party_blob": {"id": self.emoji_id, "version": 123456}},
        )
        self.assertIn("/preview/emoji?id=" + self.emoji_id + "&amp;v=123456", rendered)

    def test_picker_has_edit_action_and_replacement_upload_fields(self):
        source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        chat = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn('id="chat-emoji-edit-id" type="hidden" name="emoji_id"', source)
        self.assertIn('id="chat-emoji-cancel-edit"', source)
        self.assertIn('elem("button", "chat-emoji-edit", "Edit image")', chat)
        self.assertIn('beginEmojiImageEdit(emojiItem)', chat)
        self.assertIn('Custom emoji image updated.', chat)
        self.assertIn('item.can_edit', chat)


if __name__ == "__main__":
    unittest.main()
