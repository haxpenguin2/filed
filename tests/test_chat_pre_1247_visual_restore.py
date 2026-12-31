import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]
CSS = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")


class Chat146VisualRegressionTests(unittest.TestCase):
    def test_chat_file_wrapper_retains_original_146_dimensions(self):
        self.assertIn(".chat-file-open-panel {", CSS)
        self.assertIn("margin:14px 0 8px;", CSS)
        self.assertIn("height:74vh !important;", CSS)
        self.assertIn("min-height:360px !important;", CSS)

    def test_transcript_and_message_groups_retain_original_spacing(self):
        self.assertIn("font:12px/1.5 ui-monospace,SFMono-Regular,Consolas,monospace;", CSS)
        self.assertIn(".chat-document-panel .chat-message-group { margin:0; padding:4px 0 6px;", CSS)
        self.assertIn(".chat-document-panel .chat-message-head { margin:0 0 2px;", CSS)

    def test_profile_name_buttons_inherit_the_original_chat_font(self):
        self.assertIn(".chat-file-open-panel > .chat-document-panel .chat-profile-name {\n    font-family: inherit !important;", CSS)

    def test_chat_actions_retain_the_original_sizes_and_alignment(self):
        self.assertIn(".chat-action-toolbar button:not(#chat-send)", CSS)
        self.assertIn("min-height: 27px !important;", CSS)
        self.assertIn(".chat-action-toolbar #chat-send", CSS)
        self.assertIn("min-height: 0 !important;", CSS)
        self.assertIn("text-align: left !important;", CSS)
        self.assertIn(".text-document-actions {\n    gap: 5px !important;", CSS)

    def test_search_and_composer_controls_keep_the_original_font_sizes(self):
        self.assertIn("#chat-emoji-search,", CSS)
        self.assertIn("min-height: 34px !important;", CSS)
        self.assertIn("#chat-compose {\n    min-height: 42px !important;", CSS)
        self.assertIn("font: 12px/1.45 ui-monospace,SFMono-Regular,Consolas,monospace !important;", CSS)

    def test_chat_action_labels_keep_their_original_inherited_font(self):
        self.assertIn(".chat-message-actions-inline button {\n    font-family: inherit !important;", CSS)
        self.assertIn("line-height: inherit !important;", CSS)

    def test_previous_incomplete_override_block_is_removed(self):
        self.assertNotIn("1.2.156: preserve the exact 1.2.146 ChatFile cascade", CSS)
        self.assertIn("1.2.157 — restore the pre-1.2.148 ChatFile control cascade", CSS)

    def test_root_and_haxcat_identity_effects_are_preserved(self):
        self.assertIn(".chat-root-name", CSS)
        self.assertIn(".chat-haxcat-name", CSS)


if __name__ == "__main__":
    unittest.main()
