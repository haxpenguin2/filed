import io
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server

ROOT = Path(__file__).parents[1]


class _PreviewHandler:
    def __init__(self, command="GET"):
        self.command = command
        self.headers = []
        self.status = None
        self.wfile = io.BytesIO()

    def send_response(self, status):
        self.status = status

    def send_header(self, key, value):
        self.headers.append((key, value))

    def end_headers(self):
        pass


class AudioCompatibilityTests(unittest.TestCase):
    def test_common_non_native_video_containers_have_video_mime_types(self):
        expected = {
            "clip.avi": "video/x-msvideo",
            "clip.mkv": "video/x-matroska",
            "clip.mov": "video/quicktime",
            "clip.wmv": "video/x-ms-wmv",
            "clip.flv": "video/x-flv",
            "clip.3gp": "video/3gpp",
            "clip.3g2": "video/3gpp2",
            "clip.mts": "video/mp2t",
            "clip.m2ts": "video/mp2t",
            "clip.vob": "video/dvd",
            "clip.divx": "video/divx",
            "clip.rmvb": "video/vnd.rn-realvideo",
        }
        for filename, mime in expected.items():
            with self.subTest(filename=filename):
                self.assertEqual(server.media_mime_type(filename), mime)

    def test_wav_quality_uses_pcm_and_audio_only_asset(self):
        self.assertEqual(server.STREAM_PRESETS["wav"]["container"], "wav")
        self.assertEqual(server.STREAM_PRESETS["wav"]["audio"], "pcm_s16le")
        source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"-map", "0:a:0", "-vn", "-sn", "-dn", "-c:a", "pcm_s16le"', source)
        self.assertIn('"audio.wav" if job.get("format") == "wav"', source)
        self.assertIn('Starting WAV compatibility conversion...', source)
        self.assertIn('"audio/wav" if expected_asset == "audio.wav"', source)
        self.assertIn('status|video\\.(?:mp4|webm)|audio\\.wav', source)

    def test_chat_audio_automatically_requests_wav_when_mime_is_unsupported(self):
        script = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn("audio.canPlayType(mime)", script)
        self.assertIn("&quality=wav&player=", script)
        self.assertIn("audio.addEventListener(\"error\"", script)
        self.assertIn("audio.src = mediaUrl", script)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg is not installed")
    def test_worker_creates_a_real_pcm_wav_file(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.wav"
            generated = subprocess.run(
                [shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "lavfi", "-i", "sine=frequency=880:sample_rate=22050", "-t", "0.35",
                 "-c:a", "pcm_s16le", str(source)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
            )
            self.assertEqual(generated.returncode, 0, generated.stderr.decode("utf-8", "replace"))
            output_tmp = root / "audio.partial.wav"
            output_final = root / "audio.wav"
            log_path = root / "ffmpeg.log"
            key = "a" * 32
            jobs = {key: {"status": "starting", "format": "wav", "progress": 0}}
            with mock.patch.object(server, "STREAM_JOBS", jobs):
                server._stream_transcode_worker(
                    key, source, output_tmp, output_final, log_path,
                    server.STREAM_PRESETS["wav"], 0.35, 0.0,
                )
            self.assertTrue(output_final.is_file())
            self.assertEqual(output_final.read_bytes()[:4], b"RIFF")
            self.assertEqual(jobs[key]["status"], "ready")
            probe = subprocess.run(
                [shutil.which("ffprobe"), "-v", "error", "-show_entries", "stream=codec_name,sample_rate,channels",
                 "-of", "default=noprint_wrappers=1", str(output_final)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, check=False,
            )
            self.assertEqual(probe.returncode, 0, probe.stderr)
            self.assertIn("codec_name=pcm_s16le", probe.stdout)
            self.assertIn("sample_rate=44100", probe.stdout)
            self.assertIn("channels=2", probe.stdout)

    def test_wav_job_uses_audio_wav_url(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "clip.m4a"
            source.write_bytes(b"audio")
            cache = root / "streams"
            cache.mkdir()
            with mock.patch.object(server, "STREAM_ROOT", cache), \
                 mock.patch.object(server, "CHAT_SECRET", b"test-secret-for-wav-stream-jobs"), \
                 mock.patch.object(server, "STREAM_JOBS", {}), \
                 mock.patch.object(server.shutil, "which", return_value="/usr/bin/ffmpeg"), \
                 mock.patch.object(server, "_probe_video_duration", return_value=7.0), \
                 mock.patch.object(server.threading, "Thread") as thread:
                key, job = server.create_stream_job(
                    source, "chat:test-audio-attachment", "wav", player_id="audio_player_123456"
                )
                response = server.stream_job_response(key, "/chat/stream", job)
                self.assertEqual(job["format"], "wav")
                self.assertTrue((cache / key / "audio.wav").parent.is_dir())
                self.assertEqual(response["media_url"], "/chat/stream/%s/audio.wav" % key)
                thread.return_value.start.assert_called_once()


class HTMLDocumentPreviewTests(unittest.TestCase):
    def test_preview_markup_uses_an_isolated_raw_html_iframe(self):
        handler = server.Handler.__new__(server.Handler)
        body = server.Handler.preview_body(
            handler, "demo.html", "text/html", "/media?path=demo.html", "/download?path=demo.html",
            "/", text_content="<h1>Raw HTML</h1>", text_path="demo.html",
        )
        self.assertIn('class="html-document-preview"', body)
        self.assertIn('sandbox=""', body)
        self.assertIn('src="/html-preview?path=demo.html"', body)
        self.assertIn("Scripts and forms are disabled for safety.", body)

    def test_html_route_serves_original_markup_with_restrictive_headers(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            document = Path(temp_dir) / "index.html"
            content = b"<!doctype html><h1>Rendered document</h1><script>alert(1)</script>"
            document.write_bytes(content)
            handler = _PreviewHandler()
            server.send_sandboxed_html_preview(handler, document)
            self.assertEqual(handler.status, 200)
            self.assertEqual(handler.wfile.getvalue(), content)
            headers = {key.lower(): value for key, value in handler.headers}
            self.assertEqual(headers["content-type"], "text/html; charset=utf-8")
            self.assertIn("script-src 'none'", headers["content-security-policy"])
            self.assertIn("form-action 'none'", headers["content-security-policy"])
            self.assertIn("sandbox", headers["content-security-policy"])
            self.assertEqual(headers["x-content-type-options"], "nosniff")

    def test_html_preview_rejects_non_html_and_oversized_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            text_file = root / "readme.txt"
            text_file.write_text("hello", encoding="utf-8")
            with self.assertRaises(ValueError):
                server.send_sandboxed_html_preview(_PreviewHandler(), text_file)
            html_file = root / "large.html"
            html_file.write_bytes(b" " * 32)
            with mock.patch.object(server, "MAX_HTML_PREVIEW_BYTES", 16):
                with self.assertRaises(ValueError):
                    server.send_sandboxed_html_preview(_PreviewHandler(), html_file)


class URLUploadSafetyTests(unittest.TestCase):
    def test_local_and_non_http_urls_are_rejected(self):
        for url in ("file:///etc/passwd", "ftp://example.com/file", "http://127.0.0.1/file",
                    "http://localhost/file", "http://user:pass@example.com/file", "https://example.com:8443/file"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                server.validate_remote_upload_url(url)

    def test_public_url_is_allowed_but_mixed_public_private_dns_is_rejected(self):
        self.assertEqual(server.validate_remote_upload_url("https://1.1.1.1/archive.zip#fragment"),
                         "https://1.1.1.1/archive.zip")
        answers = [
            (None, None, None, None, ("93.184.216.34", 443)),
            (None, None, None, None, ("10.0.0.5", 443)),
        ]
        with mock.patch.object(server.socket, "getaddrinfo", return_value=answers):
            with self.assertRaisesRegex(ValueError, "private, local, or reserved"):
                server.validate_remote_upload_url("https://example.test/file")

    def test_pinned_http_connection_does_not_resolve_the_hostname_again(self):
        connection = server._PinnedHTTPConnection("example.test:80", "93.184.216.34", timeout=5)
        with mock.patch.object(server.socket, "create_connection", return_value="socket") as create:
            self.assertEqual(connection._create_connection(("example.test", 80), 5, None), "socket")
        create.assert_called_once_with(("93.184.216.34", 80), 5, None)

    def test_url_upload_downloads_to_a_hidden_staging_file(self):
        class Response:
            status = 200
            headers = {"Content-Length": "11", "Content-Disposition": 'attachment; filename="hello.txt"'}

            def __init__(self):
                self.data = io.BytesIO(b"hello world")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def geturl(self):
                return "https://1.1.1.1/files/hello.txt"

            def read(self, size):
                return self.data.read(size)

        with tempfile.TemporaryDirectory() as temp_dir:
            with mock.patch.object(server.urllib_request, "build_opener") as build_opener:
                build_opener.return_value.open.return_value = Response()
                filename, stage = server.fetch_remote_upload("https://1.1.1.1/files/hello.txt", temp_dir)
            self.assertEqual(filename, "hello.txt")
            self.assertTrue(stage.name.startswith(".filed-url-"))
            self.assertEqual(stage.read_bytes(), b"hello world")
            stage.unlink()

    def test_file_browser_and_admin_both_expose_upload_by_url(self):
        source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('id="filed-upload-url-form"', source)
        self.assertIn('action="/upload-url"', source)
        self.assertIn('id="admin-upload-url-form"', source)
        self.assertIn('action="/admin/files/upload-url"', source)
        self.assertIn('"UPLOAD_FILE_URL"', source)


if __name__ == "__main__":
    unittest.main()
