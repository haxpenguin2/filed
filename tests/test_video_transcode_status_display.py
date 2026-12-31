import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class VideoTranscodeStatusDisplayTests(unittest.TestCase):
    def test_transcode_progress_is_not_shown_over_video(self):
        script = (ROOT / "filed" / "assets" / "stream-player.js").read_text(encoding="utf-8")
        self.assertNotIn('setChip("Transcoding "', script)
        self.assertNotIn('setChip("Preparing "', script)
        self.assertNotIn('state.progress || 0', script)
        self.assertIn('frame.classList.add("is-loading")', script)
        self.assertIn('"Transcoding failed."', script)
        self.assertNotIn('setChip("Transcoding on "', script)
        self.assertNotIn('setChip("Ready · "', script)


if __name__ == "__main__":
    unittest.main()
