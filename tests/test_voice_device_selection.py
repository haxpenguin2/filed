import unittest
from pathlib import Path


class VoiceDeviceSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).parents[1]
        cls.script = (root / "filed" / "assets" / "voice.js").read_text(encoding="utf-8")
        cls.server = (root / "filed" / "server.py").read_text(encoding="utf-8")
        cls.css = (root / "filed" / "assets" / "voice.css").read_text(encoding="utf-8")

    def test_voice_panel_exposes_input_and_output_pickers(self):
        self.assertIn('id="vc-input-device"', self.server)
        self.assertIn('id="vc-output-device"', self.server)
        self.assertIn('aria-label="Microphone input device"', self.server)
        self.assertIn('aria-label="Audio output device"', self.server)
        self.assertIn('id="vc-output-pick"', self.server)

    def test_input_selection_replaces_active_peer_tracks(self):
        self.assertIn('async function chooseInputDevice(deviceId)', self.script)
        self.assertIn('getUserMedia(selectedMicrophoneConstraints(nextDeviceId))', self.script)
        self.assertIn('await audioSender.replaceTrack(nextTrack)', self.script)
        self.assertIn('saveDevicePreference(inputPreferenceKey, selectedInputDeviceId)', self.script)

    def test_selected_input_is_used_when_joining_and_recovering(self):
        self.assertIn('async function acquireMicrophoneWithFallback()', self.script)
        self.assertIn('localStream = await acquireMicrophoneWithFallback();', self.script)
        self.assertIn('var replacement = await acquireMicrophoneWithFallback();', self.script)

    def test_output_selection_updates_existing_and_future_media(self):
        self.assertIn('async function chooseOutputDevice(deviceId)', self.script)
        self.assertIn('await element.setSinkId(deviceId || "")', self.script)
        self.assertIn('applyOutputToElement(audioEl, selectedOutputDeviceId)', self.script)
        self.assertIn('applyOutputToElement(entry.video, selectedOutputDeviceId)', self.script)
        self.assertIn('async function openOutputDevicePicker()', self.script)
        self.assertIn('media.selectAudioOutput(', self.script)

    def test_device_lists_refresh_on_browser_device_changes(self):
        self.assertIn('async function refreshAudioDeviceOptions()', self.script)
        self.assertIn('navigator.mediaDevices.addEventListener("devicechange"', self.script)

    def test_audio_device_preferences_are_persisted(self):
        self.assertIn('filed-vc-input-device', self.script)
        self.assertIn('filed-vc-output-device', self.script)
        self.assertIn('window.localStorage.getItem(inputPreferenceKey)', self.script)
        self.assertIn('window.localStorage.getItem(outputPreferenceKey)', self.script)

    def test_device_controls_have_compact_theme_aware_styling(self):
        self.assertIn('.vc-device-control select', self.css)
        self.assertIn('var(--links-bg', self.css)


if __name__ == "__main__":
    unittest.main()
