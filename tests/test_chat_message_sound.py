import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class ChatMessageSoundTests(unittest.TestCase):
    def setUp(self):
        self.script = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")

    def test_toolbar_has_persistent_message_sound_toggle(self):
        self.assertIn('id="chat-message-sound-toggle"', self.server)
        self.assertIn('Message sound: on', self.server)
        self.assertIn('filed-chat-message-sound.v1:', self.script)
        self.assertIn('localStorage.setItem(messageSoundStorageKey', self.script)
        self.assertIn('aria-pressed', self.script)

    def test_incoming_new_messages_play_one_batch_notification(self):
        self.assertIn('var hasNewIncomingMessage = false;', self.script)
        self.assertIn('var isNewMessage = !!(initialChatLoadComplete && !seenMessageIds[messageKey]);', self.script)
        self.assertIn('var isOwnMessage = !!(currentChatUsername && messageSender === currentChatUsername);', self.script)
        self.assertIn('if (isNewMessage && !isOwnMessage) hasNewIncomingMessage = true;', self.script)
        self.assertIn('if (hasNewIncomingMessage) playMessageNotificationSound();', self.script)

    def test_notification_sound_is_a_short_quiet_web_audio_chime(self):
        self.assertIn('window.AudioContext || window.webkitAudioContext', self.script)
        self.assertIn('frequency: 740', self.script)
        self.assertIn('frequency: 988', self.script)
        self.assertIn('exponentialRampToValueAtTime(0.075', self.script)
        self.assertIn('document.addEventListener("pointerdown", unlockMessageSound, true)', self.script)

    def test_initial_history_and_older_messages_do_not_trigger_notification(self):
        render = self.script.split('function renderMessages(messages, initial) {', 1)[1].split('function prependOlderMessages(messages)', 1)[0]
        self.assertIn('initialChatLoadComplete && !seenMessageIds[messageKey]', render)
        older = self.script.split('function prependOlderMessages(messages) {', 1)[1].split('function renderOnline(users)', 1)[0]
        self.assertIn('message._autoplay_sounds = false;', older)
        self.assertNotIn('playMessageNotificationSound()', older)

    def test_uploaded_audio_attachments_keep_native_controls_without_manual_fallback_button(self):
        preview = self.script.split('function filePreview(parent, file) {', 1)[1].split('function soundEmbed(parent, relativePath, autoplay)', 1)[0]
        compat = (ROOT / "filed" / "assets" / "audio-compat.js").read_text(encoding="utf-8")
        self.assertIn('audio.controls = true;', preview)
        self.assertNotIn('addJsAudioFallback', self.script)
        self.assertNotIn('Play with JS Audio', compat)
        self.assertIn('if (nativePlayRequested) startFallback();', compat)
        self.assertIn('Normal playback failed. Trying alternate audio playback...', compat)
        self.assertNotIn('document.createElement("button")', compat)

    def test_file_path_references_are_links_and_do_not_create_audio_players(self):
        path_link = self.script.split("function filePathAnchor(path, result)", 1)[1].split("function filePathLink", 1)[0]
        compat = (ROOT / "filed" / "assets" / "audio-compat.js").read_text(encoding="utf-8")
        self.assertIn('elem("a", "chat-file-path-link", path)', path_link)
        self.assertIn("link.href = result.url", path_link)
        self.assertNotIn("filePathEmbed", self.script)
        self.assertNotIn("chat-file-path-audio", self.script)
        self.assertNotIn("autoplay", self.script.split("function pathEmbed", 1)[1].split("function filePathLink", 1)[0].lower())
        self.assertIn('function startFallback()', compat)
        self.assertIn('addEvent(nativeAudio, "error"', compat)
        self.assertNotIn('Play with JS Audio', compat)

    def test_sound_embed_play_button_uses_javascript_audio_api(self):
        sound_embed = self.script.split('function soundEmbed(parent, relativePath, autoplay)', 1)[1].split('function youtubeVideoInfo(url)', 1)[0]
        self.assertIn('audio = new Audio(audioUrl);', sound_embed)
        self.assertIn('getSoundAudio().play()', sound_embed)
        self.assertNotIn('document.createElement("audio")', sound_embed)


if __name__ == "__main__":
    unittest.main()
