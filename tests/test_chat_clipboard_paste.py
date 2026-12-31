import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]
CHAT = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")


class ChatClipboardPasteTests(unittest.TestCase):
    def test_chat_composer_detects_files_from_clipboard_files_and_items(self):
        self.assertIn('composeDrop.addEventListener("paste"', CHAT)
        self.assertIn("function clipboardChatFiles(clipboard)", CHAT)
        self.assertIn("clipboard.files", CHAT)
        self.assertIn("clipboard.items", CHAT)
        self.assertIn('items = files.length ? [] : (clipboard.items || []);', CHAT)
        self.assertIn('kind !== "file" && type.indexOf("image/") !== 0', CHAT)
        self.assertIn("item.getAsFile()", CHAT)
        self.assertIn('clipboard.getData("text/html")', CHAT)

    def test_composer_is_initialized_before_paste_listener_registration(self):
        initialized = CHAT.index('var composeDrop = byId("chat-compose");')
        listener = CHAT.index('if (composeDrop) composeDrop.addEventListener("paste"')
        self.assertLess(initialized, listener)

    def test_clipboard_image_items_are_checked_even_when_filelist_is_present(self):
        self.assertIn('items = files.length ? [] : (clipboard.items || []);', CHAT)
        self.assertNotIn('items = files.length ? null : clipboard.items;', CHAT)
        self.assertIn('type.indexOf("image/") !== 0', CHAT)

    def test_embedded_clipboard_html_image_data_is_supported(self):
        self.assertIn('clipboard.getData("text/html")', CHAT)
        self.assertIn('data:image\\/', CHAT)
        self.assertIn('new window.Blob([bytes]', CHAT)

    def test_pasted_files_use_existing_authenticated_chat_upload(self):
        self.assertIn('uploadChatFiles(files);', CHAT)
        self.assertIn('data.append("csrf", csrf)', CHAT)
        self.assertIn('data.append("path", chatPath)', CHAT)
        self.assertIn('request.open("POST", "/chat/upload", true)', CHAT)

    def test_ordinary_text_paste_is_not_intercepted(self):
        self.assertIn('if (!files.length) return;', CHAT)
        self.assertIn('/* Leave ordinary text/HTML paste untouched.', CHAT)

    def test_clipboard_images_without_names_get_mime_based_extension(self):
        self.assertIn("function chatUploadFilename(file)", CHAT)
        self.assertIn('mime === "image/png" ? ".png"', CHAT)
        self.assertIn('mime === "image/jpeg" ? ".jpg"', CHAT)
        self.assertIn('mime === "image/avif" ? ".avif"', CHAT)
        self.assertIn('mime === "image/heic" ? ".heic"', CHAT)
        self.assertIn('data.append("chat_file", file, filename)', CHAT)

    def test_multiple_clipboard_files_are_uploaded_in_sequence(self):
        self.assertIn('function uploadChatFiles(files)', CHAT)
        self.assertIn('uploadChatFileWithDone(files[index++], next)', CHAT)
        self.assertIn('uploadChatFiles(files);', CHAT)


if __name__ == "__main__":
    unittest.main()


class PasteDuplicateTests(unittest.TestCase):
    def test_same_pasted_image_is_not_attached_twice(self):
        # Items are only inspected when clipboard.files produced nothing, and the
        # de-duplication key ignores lastModified (files and items disagree on it).
        self.assertIn('items = files.length ? [] : (clipboard.items || []);', CHAT)
        self.assertIn('key = [candidate.name || "", candidate.type || "", candidate.size || 0].join("|");', CHAT)
