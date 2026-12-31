import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server

ROOT = Path(__file__).parents[1]


class VideoNeighborTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name).resolve()
        folder = self.root / "movies"
        folder.mkdir()
        for name in ("b.mp4", "a.mp4", "c.webm", "notes.txt", ".hidden.mp4"):
            (folder / name).write_bytes(b"x")
        self.folder = folder
        self.patches = [
            mock.patch.object(server, "ROOT", self.root),
            mock.patch.object(server, "order_directory_entries", side_effect=lambda d, e: sorted(e, key=lambda i: i.name)),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def test_middle_video_has_previous_and_next_in_listing_order(self):
        result = server.video_neighbors(self.folder / "b.mp4")
        self.assertEqual(result["prev_url"], "/preview?path=movies%2Fa.mp4")
        self.assertEqual(result["next_url"], "/preview?path=movies%2Fc.webm")
        self.assertEqual(result["next_title"], "c.webm")

    def test_first_and_last_have_only_one_neighbor(self):
        self.assertNotIn("prev_url", server.video_neighbors(self.folder / "a.mp4"))
        self.assertNotIn("next_url", server.video_neighbors(self.folder / "c.webm"))

    def test_non_video_files_and_hidden_files_are_skipped(self):
        result = server.video_neighbors(self.folder / "c.webm")
        self.assertNotIn("next_url", result)
        self.assertNotIn("notes", str(result))
        self.assertNotIn("hidden", str(result))

    def test_symlinked_video_is_never_offered(self):
        (self.folder / "d.mp4").symlink_to(self.folder / "a.mp4")
        self.assertNotIn("next_url", server.video_neighbors(self.folder / "c.webm"))

    def test_admin_links_use_admin_preview(self):
        result = server.video_neighbors(self.folder / "b.mp4", admin=True)
        self.assertTrue(result["next_url"].startswith("/admin/preview?path="))

    def test_video_neighbor_detection_includes_avi_and_m2ts(self):
        (self.folder / "d.avi").write_bytes(b"avi")
        (self.folder / "e.m2ts").write_bytes(b"transport stream")
        result = server.video_neighbors(self.folder / "c.webm")
        self.assertTrue(result["next_url"].endswith("d.avi"))
        self.assertEqual(server.media_mime_type("clip.avi"), "video/x-msvideo")
        self.assertEqual(server.media_mime_type("clip.m2ts"), "video/mp2t")

    def test_preview_markup_carries_title_and_neighbors(self):
        handler = server.Handler.__new__(server.Handler)
        body = server.Handler.preview_body(
            handler, 'Tom & "Jerry".mp4', "video/mp4", "/media?path=x", "/download?path=x", "/", "/stream/start?path=x",
            video_neighbors={"next_url": "/preview?path=n", "next_title": "<b>Next</b>", "prev_url": "/preview?path=p"},
        )
        self.assertIn('data-title="Tom &amp; &quot;Jerry&quot;.mp4"', body)
        self.assertIn('data-next-url="/preview?path=n"', body)
        self.assertIn('data-next-title="&lt;b&gt;Next&lt;/b&gt;"', body)
        self.assertIn('data-prev-url="/preview?path=p"', body)
        self.assertIn("stream-player.js", body)
        self.assertIn('data-transcode-on-unsupported="1"', body)

    def test_admin_video_preview_uses_admin_authenticated_stream_routes(self):
        source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('if parsed.path == "/admin/stream/start":', source)
        self.assertIn('serve_stream_asset(self, admin_stream_match.group(1), admin_stream_match.group(2), "admin")', source)
        self.assertIn('admin_stream_start_url = "/admin/stream/start?"', source)

    def test_avi_preview_exposes_mime_and_automatic_mp4_fallback(self):
        handler = server.Handler.__new__(server.Handler)
        body = server.Handler.preview_body(
            handler, "old-movie.avi", server.media_mime_type("old-movie.avi"),
            "/media?path=old-movie.avi", "/download?path=old-movie.avi", "/",
            "/stream/start?path=old-movie.avi",
        )
        self.assertIn('data-source-mime="video/x-msvideo"', body)
        self.assertIn('data-transcode-on-unsupported="1"', body)
        self.assertIn('src="/media?path=old-movie.avi"', body)

    def test_player_auto_converts_unsupported_source_mime_and_uses_mp4_for_non_mp4(self):
        script = (ROOT / "filed" / "assets" / "stream-player.js").read_text(encoding="utf-8")
        self.assertIn('var sourceMime = (root.getAttribute("data-source-mime") || "").toLowerCase().split(";")[0]', script)
        self.assertIn('var sourceUnsupported = transcodeOnUnsupported && sourceMime && video.canPlayType && !video.canPlayType(sourceMime)', script)
        self.assertIn('var startupQuality = sourceMime === "video/mp4" ? "webm" : "1080p"', script)
        self.assertIn('var fallbackQuality = sourceMime === "video/mp4" ? "webm" : "1080p"', script)

    def test_webm_compatibility_transcode_uses_webm_codecs_and_cached_extension(self):
        self.assertEqual(server.STREAM_PRESETS["webm"]["container"], "webm")
        self.assertIn("libvpx", (ROOT / "filed" / "server.py").read_text(encoding="utf-8"))
        self.assertIn("libvorbis", (ROOT / "filed" / "server.py").read_text(encoding="utf-8"))
        self.assertIn('"video." + str(job.get("format", "mp4"))',
                      (ROOT / "filed" / "server.py").read_text(encoding="utf-8"))
        self.assertIn('"audio.wav" if job.get("format") == "wav"',
                      (ROOT / "filed" / "server.py").read_text(encoding="utf-8"))

    def test_webm_stream_job_returns_a_webm_asset_url(self):
        cache = self.root / "streams"
        cache.mkdir()
        with mock.patch.object(server, "STREAM_ROOT", cache), \
             mock.patch.object(server, "CHAT_SECRET", b"test-secret-for-stream-jobs"), \
             mock.patch.object(server, "STREAM_JOBS", {}), \
             mock.patch.object(server.shutil, "which", return_value="/usr/bin/ffmpeg"), \
             mock.patch.object(server, "_probe_video_duration", return_value=12.0), \
             mock.patch.object(server.threading, "Thread") as thread:
            key, job = server.create_stream_job(
                self.folder / "b.mp4", "chat:test-attachment", "webm", player_id="player_1234567890"
            )
            response = server.stream_job_response(key, "/chat/stream", job)
            self.assertEqual(job["format"], "webm")
            self.assertTrue((cache / key / "video.webm").parent.is_dir())
            self.assertEqual(response["media_url"], "/chat/stream/%s/video.webm" % key)
            self.assertEqual(response["prebuffer_seconds"], 6.0)
            self.assertFalse(server._stream_buffer_ready(job))
            job["encoded_seconds"] = 12.0
            self.assertTrue(server._stream_buffer_ready(job))
            thread.return_value.start.assert_called_once()

    def test_webm_stream_routes_are_supported(self):
        source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('status|video\\.(?:mp4|webm)', source)
        self.assertIn('"video/webm" if expected_asset == "video.webm"', source)

    def test_player_script_has_hands_free_features(self):
        script = (ROOT / "filed" / "assets" / "stream-player.js").read_text(encoding="utf-8")
        for needle in ("filed-video-resume.v1", "mediaSession", "wakeLock", "NotAllowedError",
                       "pictureInPicture", "Up next in", "autonext", "startAt(from, fallbackQuality, playbackIntent)",
                       "else if (autoplayEnabled) {", "maybeStartPendingPlayback();"):
            self.assertIn(needle, script)

    def test_auto_quality_uses_network_estimates_and_a_large_startup_buffer(self):
        script = (ROOT / "filed" / "assets" / "stream-player.js").read_text(encoding="utf-8")
        self.assertIn('["auto", "Auto (network)"]', script)
        self.assertIn("navigator.connection", script)
        self.assertIn("connection.downlink", script)
        self.assertIn("function chooseAutoQuality()", script)
        self.assertIn('if (downlink >= 4.5) selected = "720p";', script)
        self.assertIn("var STARTUP_BUFFER_SECONDS = 6", script)
        self.assertIn("function maybeStartPendingPlayback()", script)
        self.assertIn('video.preload = "auto"', script)

    def test_transcoded_stream_uses_short_startup_buffer(self):
        source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn("STREAM_PREBUFFER_SECONDS = 6.0", source)
        self.assertIn('"prebuffer_seconds": prebuffer_seconds', source)
        self.assertIn("_stream_buffer_ready(current_job)", source)

    def test_paused_video_downloads_full_media_to_origin_private_storage(self):
        script = (ROOT / "filed" / "assets" / "stream-player.js").read_text(encoding="utf-8")
        for needle in (
            "async function startPausedPreload()",
            "navigator.storage.getDirectory()",
            'credentials: "same-origin"',
            'cache: "no-store"',
            'priority: video.paused ? "high" : "auto"',
            "response.body.getReader()",
            "await writer.write(part.value)",
            "video.addEventListener(\"pause\"",
            "activatePausedPreload()",
            "URL.createObjectURL(file)",
            "cancelPausedPreload();",
        ):
            self.assertIn(needle, script)

    def test_background_preload_runs_during_playback_and_swaps_only_when_it_helps(self):
        script = (ROOT / "filed" / "assets" / "stream-player.js").read_text(encoding="utf-8")
        for needle in (
            "function preloadAllowed()", "connection.saveData",            # honours data-saver
            "activatePausedPreload(true, localTarget)",                      # instant local seek while playing
            "pausedPreload.complete && !pausedPreload.activated) activatePausedPreload(true);",  # swap on stall
            'headers.Range = "bytes=" + downloaded + "-"',                   # resume a dropped download
            "failures = 0", "if (failures > 4) throw attemptError;",           # bounded retries with backoff
            'schedulePausedPreload, false',                                  # start on "playing", not only on pause
            "function renderCache()", "filed-vcache",                        # unobtrusive "Caching 42%" / "Cached"
        ):
            self.assertIn(needle, script)
        self.assertNotIn("if (video.paused) schedulePausedPreload();", script)

    def test_transcoded_h264_gets_a_keyframe_every_two_seconds(self):
        source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"-force_key_frames", "expr:gte(t,n_forced*2)"', source)
        self.assertIn('"-frag_duration", "2000000"', source)

    def test_fullscreen_fills_any_screen_shape_and_offers_fit_modes(self):
        script = (ROOT / "filed" / "assets" / "stream-player.js").read_text(encoding="utf-8")
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        for needle in (
            'FIT_MODES = [["contain"', '"Fullscreen shape (z)"', 'root.setAttribute("data-fit", playerPrefs.fit)',
            'else if (key === "z" || key === "Z") cycleFit();', "screen.orientation.lock(wanted)",
            'root.requestFullscreen({ navigationUI: "hide" })',
        ):
            self.assertIn(needle, script)
        for needle in (
            '.filed-vplayer[data-fit="cover"]:fullscreen .filed-vframe video', '.filed-vplayer[data-fit="fill"]:fullscreen .filed-vframe video',
            "position: fixed !important; inset: 0 !important;", "object-fit: contain;", "env(safe-area-inset-bottom)",
        ):
            self.assertIn(needle, css)

    @unittest.skipUnless(shutil.which("node"), "Node.js is not installed")
    def test_preload_behaviour_harness_passes(self):
        result = subprocess.run(
            ["node", str(ROOT / "tests" / "js" / "video_player_preload_harness.js")],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120, check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("FAIL", result.stdout)
        self.assertGreaterEqual(result.stdout.count("ok   - "), 8)


if __name__ == "__main__":
    unittest.main()
