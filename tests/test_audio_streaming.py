import io
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from filed import server

ROOT = Path(__file__).parents[1]


class AudioStreamingTests(unittest.TestCase):
    def test_playlist_chat_and_fallback_audio_wait_for_play(self):
        source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        chat = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        compat = (ROOT / "filed" / "assets" / "audio-compat.js").read_text(encoding="utf-8")
        self.assertIn('data-playlist-audio preload="none"', source)
        self.assertIn('audio.preload = "none";', chat)
        self.assertIn('player.preload = "none";', compat)
        self.assertNotIn('player.preload = "auto";', compat)
        self.assertIn('function mediaUrl(track) { return "/media?path=" + encodeURIComponent(track.path); }', source)

    def test_media_endpoint_supports_incremental_byte_ranges_for_audio(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "song.mp3"
            target.write_bytes(b"0123456789abcdef")

            class FakeConnection:
                def __init__(self, output):
                    self.output = output

                def sendfile(self, stream, offset=0, count=None):
                    stream.seek(offset)
                    self.output.write(stream.read(count))

            def make_handler(range_header):
                output = io.BytesIO()
                responses = {"status": None, "headers": {}}
                handler = SimpleNamespace(
                    headers={"Range": range_header},
                    command="GET",
                    wfile=output,
                    connection=FakeConnection(output),
                    send_response=lambda status: responses.__setitem__("status", status),
                    send_header=lambda name, value: responses["headers"].__setitem__(name, value),
                    end_headers=lambda: None,
                    wants_gzip=lambda: False,
                )
                return handler, output, responses

            handler, output, response = make_handler("bytes=0-3")
            server.Handler.send_file(handler, target, inline=True, mime_type="audio/mpeg")
            self.assertEqual(response["status"], 206)
            self.assertEqual(response["headers"]["Accept-Ranges"], "bytes")
            self.assertEqual(response["headers"]["Content-Range"], "bytes 0-3/16")
            self.assertEqual(response["headers"]["Content-Length"], "4")
            self.assertEqual(output.getvalue(), b"0123")

            handler, output, response = make_handler("bytes=4-7")
            server.Handler.send_file(handler, target, inline=True, mime_type="audio/mpeg")
            self.assertEqual(response["status"], 206)
            self.assertEqual(response["headers"]["Content-Range"], "bytes 4-7/16")
            self.assertEqual(output.getvalue(), b"4567")


if __name__ == "__main__":
    unittest.main()
