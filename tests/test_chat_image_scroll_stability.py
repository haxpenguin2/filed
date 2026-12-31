import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class ChatImageScrollStabilityTests(unittest.TestCase):
    def setUp(self):
        self.script = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")

    def test_image_load_captures_whether_chat_was_following_the_bottom(self):
        preview = self.script.split("function filePreview(parent, file) {", 1)[1].split("function soundEmbed", 1)[0]
        self.assertIn("mediaScrollState = captureChatMediaScrollState()", preview)
        self.assertIn('image.addEventListener("load"', preview)
        self.assertIn("restoreChatScrollAfterMediaLoad(mediaScrollState)", preview)
        self.assertLess(preview.index('image.addEventListener("load"'), preview.index("image.src = url"))

    def test_media_load_restores_bottom_only_when_user_was_at_bottom(self):
        helper = self.script.split("function restoreChatScrollAfterMediaLoad(state)", 1)[1].split("function filePreview", 1)[0]
        self.assertIn("!state.stickToBottom", helper)
        self.assertIn("state.userScrollRevision !== manualChatScrollRevision", helper)
        self.assertIn("scrollChatToBottom", helper)

    def test_manual_scrolling_cancels_pending_image_autoscroll(self):
        self.assertIn('app.addEventListener("wheel", noteManualChatScroll, true)', self.script)
        self.assertIn('app.addEventListener("touchmove", noteManualChatScroll, true)', self.script)
        self.assertIn('app.addEventListener("keydown", noteKeyboardChatScroll, true)', self.script)
        self.assertIn("manualChatScrollRevision++", self.script)

    def test_render_messages_uses_the_actual_transcript_scroller_and_shared_batch_anchor(self):
        render = self.script.split("function renderMessages(messages, initial) {", 1)[1].split("function prependOlderMessages", 1)[0]
        self.assertIn("scrollTarget = findHistoryScrollElement()", render)
        self.assertIn("nearBottom(scrollTarget || box)", render)
        self.assertIn("renderingChatMessagesStickToBottom = shouldScroll", render)
        self.assertIn("renderingChatMessagesStickToBottom = previousMediaStick", render)
        self.assertIn("scrollChatToBottom(scrollTarget || box)", render)

    def test_older_history_prepend_does_not_mark_images_as_bottom_pinned(self):
        older = self.script.split("function prependOlderMessages(messages) {", 1)[1].split("function renderOnline(users)", 1)[0]
        self.assertIn("renderingChatMessagesStickToBottom = false", older)
        self.assertIn("renderingChatMessagesStickToBottom = previousMediaStick", older)

    def test_attachment_images_defer_intrinsic_size_until_load_without_forcing_reader_position(self):
        preview = self.script.split("function filePreview(parent, file) {", 1)[1].split("function soundEmbed", 1)[0]
        self.assertIn('image.loading = "lazy"', preview)
        self.assertIn("restoreChatScrollAfterMediaLoad(mediaScrollState)", preview)


if __name__ == "__main__":
    unittest.main()
