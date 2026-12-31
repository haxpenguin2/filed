import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from filed import cluster
from filed import server


SECRET = "b" * 64


def make_cluster(node_id, peer_id, peer_url, node_url, video_worker=""):
    raw = {
        "enabled": True,
        "cluster_id": "gpu-test",
        "node_id": node_id,
        "node_name": node_id,
        "node_url": node_url,
        "shared_secret": SECRET,
        "allow_insecure_http": True,
        "peers": [{"id": peer_id, "name": peer_id, "url": peer_url}],
    }
    if video_worker:
        raw["video_worker"] = video_worker
    return cluster.ClusterManager(cluster.validate_config(raw))


class ClusterVideoWorkerTests(unittest.TestCase):
    def test_find_ffmpeg_prefers_explicit_filed_ffmpeg(self):
        with mock.patch.dict(server.os.environ, {"FILED_FFMPEG": "/opt/custom-ffmpeg/ffmpeg"}), \
             mock.patch.object(server.os.path, "isfile", return_value=True), \
             mock.patch.object(server.os, "access", return_value=True):
            self.assertEqual(server.find_ffmpeg(), "/opt/custom-ffmpeg/ffmpeg")

    def test_find_ffmpeg_prefers_jellyfin_codec_enabled_build(self):
        jellyfin = "/usr/lib/jellyfin-ffmpeg/ffmpeg"
        with mock.patch.dict(server.os.environ, {"FILED_FFMPEG": ""}), \
             mock.patch.object(server.os.path, "isfile", side_effect=lambda path: path == jellyfin), \
             mock.patch.object(server.os, "access", return_value=True), \
             mock.patch.object(server.shutil, "which", return_value="/usr/bin/ffmpeg"):
            self.assertEqual(server.find_ffmpeg(), jellyfin)

    def test_find_ffmpeg_falls_back_to_path_when_jellyfin_is_absent(self):
        with mock.patch.dict(server.os.environ, {"FILED_FFMPEG": ""}), \
             mock.patch.object(server.os.path, "isfile", side_effect=lambda path: path == "/usr/bin/ffmpeg"), \
             mock.patch.object(server.os, "access", return_value=True), \
             mock.patch.object(server.shutil, "which", return_value="/usr/bin/ffmpeg"):
            self.assertEqual(server.find_ffmpeg(), "/usr/bin/ffmpeg")
    def test_source_url_must_belong_to_signing_peer(self):
        previous = server.CLUSTER
        server.CLUSTER = make_cluster("worker", "main", "http://main.test:8081", "http://worker.test:8081")
        self.addCleanup(setattr, server, "CLUSTER", previous)
        token = "x" * 43
        accepted = "http://main.test:8081" + cluster.VIDEO_SOURCE_PREFIX + token
        self.assertEqual(server._validate_cluster_video_source_url(accepted, "main"), accepted)
        with self.assertRaises(ValueError):
            server._validate_cluster_video_source_url("http://evil.test:8081" + cluster.VIDEO_SOURCE_PREFIX + token, "main")
        with self.assertRaises(ValueError):
            server._validate_cluster_video_source_url("http://main.test:8081/anything", "main")


    def test_source_token_is_restricted_to_configured_peer_ip_and_inode(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source.mp4"
            source.write_bytes(b"authorized test media")
            previous_cluster = server.CLUSTER
            previous_sources = dict(server.REMOTE_VIDEO_SOURCES)
            server.CLUSTER = make_cluster("main", "worker", "http://127.0.0.1:8081", "http://main.test:8081")
            server.REMOTE_VIDEO_SOURCES.clear()
            self.addCleanup(setattr, server, "CLUSTER", previous_cluster)
            self.addCleanup(lambda: (server.REMOTE_VIDEO_SOURCES.clear(), server.REMOTE_VIDEO_SOURCES.update(previous_sources)))
            token = "t" * 43
            info = source.stat()
            server.REMOTE_VIDEO_SOURCES[token] = {
                "source": str(source), "peer_id": "worker", "dev": info.st_dev,
                "ino": info.st_ino, "expires": 4_000_000_000,
            }
            class FakeHandler:
                def __init__(self, ip):
                    self.client_address = (ip, 12345)
                    self.sent_file = None
                    self.sent_status = None
                def send_file(self, target, **kwargs):
                    self.sent_file = Path(target)
                def send_bytes(self, data, content_type, status=200, **kwargs):
                    self.sent_status = status
            allowed = FakeHandler("127.0.0.1")
            server.serve_cluster_video_source(allowed, token)
            self.assertEqual(allowed.sent_file, source)
            self.assertIsNone(allowed.sent_status)
            denied = FakeHandler("192.0.2.55")
            server.serve_cluster_video_source(denied, token)
            self.assertIsNone(denied.sent_file)
            self.assertEqual(denied.sent_status, 404)

    def test_gpu_encoder_probe_prefers_nvenc_when_it_works(self):
        previous = dict(server.GPU_ENCODER_CACHE)
        server.GPU_ENCODER_CACHE.update(checked=False, result=None)
        self.addCleanup(server.GPU_ENCODER_CACHE.update, previous)
        def fake_run(command, **kwargs):
            if "-encoders" in command:
                return mock.Mock(stdout=" V.... h264_nvenc NVIDIA NVENC H.264 encoder\n", returncode=0)
            return mock.Mock(stdout="", returncode=0)
        with mock.patch.object(server, "find_ffmpeg", return_value="/usr/bin/ffmpeg"), \
             mock.patch.object(server.subprocess, "run", side_effect=fake_run):
            result = server.detect_gpu_video_encoder()
        self.assertEqual(result["encoder"], "h264_nvenc")
        self.assertIn("NVENC", result["backend"])


    def test_main_stream_creation_dispatches_mp4_to_configured_gpu_worker(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            media = root / "example.mp4"
            media.write_bytes(b"video source")
            previous_root = server.STREAM_ROOT
            previous_secret = server.CHAT_SECRET
            previous_cluster = server.CLUSTER
            previous_jobs = dict(server.STREAM_JOBS)
            server.STREAM_ROOT = root / "streams"
            server.STREAM_ROOT.mkdir()
            server.CHAT_SECRET = b"test main secret for remote dispatch"
            server.CLUSTER = make_cluster(
                "main", "worker", "http://worker.test:8081", "http://main.test:8081", video_worker="worker")
            server.STREAM_JOBS.clear()
            self.addCleanup(setattr, server, "STREAM_ROOT", previous_root)
            self.addCleanup(setattr, server, "CHAT_SECRET", previous_secret)
            self.addCleanup(setattr, server, "CLUSTER", previous_cluster)
            self.addCleanup(lambda: (server.STREAM_JOBS.clear(), server.STREAM_JOBS.update(previous_jobs)))
            remote_job = {
                "scope": "user", "source": str(media), "source_dev": media.stat().st_dev,
                "source_ino": media.stat().st_ino, "quality": "720p", "format": "mp4",
                "status": "starting", "streamable": False, "message": "Preparing video on Test GPU · NVENC",
                "viewers": {"player-test-identifier"}, "remote_worker": "worker",
                "remote_key": "a" * 32, "remote_source_token": "secret-token",
                "backend": "Test GPU · NVENC",
            }
            with mock.patch.object(server, "_probe_video_duration", return_value=80.0),                  mock.patch.object(server, "cancel_player_streams"),                  mock.patch.object(server, "_start_remote_gpu_stream", return_value=(remote_job, "")) as start:
                key, job = server.create_stream_job(media, "user", "720p", 4.0, "player-test-identifier")
            self.assertIs(job, remote_job)
            self.assertIs(server.STREAM_JOBS[key], remote_job)
            self.assertEqual(start.call_args.args[1], key)
            self.assertEqual(start.call_args.args[3], "720p")
            response = server.stream_job_response(key, "/stream", job)
            self.assertNotIn("backend", response)
            self.assertFalse(response["worker_fallback"])


    def test_worker_start_and_status_routes_require_signed_cluster_rpc(self):
        httpd = server.FiledServer(("127.0.0.1", 0), server.Handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        port = httpd.server_address[1]
        sender = make_cluster("main", "worker", "http://127.0.0.1:%d" % port,
                              "http://main.test:8081")
        receiver = make_cluster("worker", "main", "http://main.test:8081",
                                "http://127.0.0.1:%d" % port)
        previous_cluster = server.CLUSTER
        previous_jobs = dict(server.STREAM_JOBS)
        server.CLUSTER = receiver
        server.STREAM_JOBS.clear()
        self.addCleanup(setattr, server, "CLUSTER", previous_cluster)
        self.addCleanup(lambda: (server.STREAM_JOBS.clear(), server.STREAM_JOBS.update(previous_jobs)))
        remote_key = "d" * 32
        job = {"scope": "cluster:main", "remote_sender": "main", "remote_input": True,
               "status": "encoding", "streamable": True, "progress": 40,
               "encoded_seconds": 32.0, "prebuffer_seconds": 20.0,
               "message": "Preloading stream on NVIDIA GPU · NVENC · 40%", "error": "",
               "duration": 80.0, "offset": 0.0, "backend": "NVIDIA GPU · NVENC",
               "viewers": set()}
        def start_job(*args, **kwargs):
            server.STREAM_JOBS[remote_key] = dict(job)
            return remote_key, server.STREAM_JOBS[remote_key]
        try:
            thread.start()
            with mock.patch.object(server, "_create_cluster_video_stream", side_effect=start_job):
                payload = {"source_url": "http://main.test:8081" + cluster.VIDEO_SOURCE_PREFIX + "x" * 43,
                           "quality": "720p", "seek": 0, "player_id": "player-test-identifier"}
                body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
                headers = sender.make_request_headers("POST", cluster.VIDEO_START_PATH, body)
                headers["Content-Type"] = "application/json; charset=utf-8"
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                connection.request("POST", cluster.VIDEO_START_PATH, body=body, headers=headers)
                response = connection.getresponse()
                result = json.loads(response.read().decode("utf-8"))
                connection.close()
                self.assertEqual(response.status, 200)
                self.assertEqual(result["key"], remote_key)
                self.assertIn("NVENC", result["backend"])

            status_path = cluster.VIDEO_API_PREFIX + remote_key + "/status"
            headers = sender.make_request_headers("GET", status_path)
            connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            connection.request("GET", status_path, headers=headers)
            response = connection.getresponse()
            status = json.loads(response.read().decode("utf-8"))
            connection.close()
            self.assertEqual(response.status, 200)
            self.assertEqual(status["status"], "encoding")
            self.assertIn("NVENC", status["backend"])
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=3)

    def test_worker_job_passes_hardware_encoder_to_ffmpeg_worker(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            previous_root = server.STREAM_ROOT
            previous_secret = server.CHAT_SECRET
            previous_jobs = dict(server.STREAM_JOBS)
            server.STREAM_ROOT = root
            server.CHAT_SECRET = b"test chat secret for worker"
            server.STREAM_JOBS.clear()
            self.addCleanup(setattr, server, "STREAM_ROOT", previous_root)
            self.addCleanup(setattr, server, "CHAT_SECRET", previous_secret)
            self.addCleanup(lambda: (server.STREAM_JOBS.clear(), server.STREAM_JOBS.update(previous_jobs)))
            with mock.patch.object(server, "detect_gpu_video_encoder", return_value={
                    "encoder": "h264_nvenc", "backend": "Test NVIDIA GPU · NVENC"}), \
                 mock.patch.object(server, "_probe_video_duration", return_value=80.0), \
                 mock.patch.object(server.threading, "Thread") as thread:
                key, job = server._create_cluster_video_stream(
                    "http://main.test:8081" + cluster.VIDEO_SOURCE_PREFIX + "x" * 43,
                    "cluster:main", "720p", 3.5, "player-test-identifier", "main")
                thread.assert_called_once()
                self.assertEqual(thread.call_args.kwargs["args"][-1], "h264_nvenc")
                self.assertEqual(job["video_encoder"], "h264_nvenc")
                self.assertIn("NVENC", job["backend"])
                self.assertEqual(job["status"], "starting")
                self.assertEqual(len(key), 32)

    def test_configured_worker_failure_falls_back_to_main_cpu(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            media = root / "example.mp4"
            media.write_bytes(b"video source")
            previous_root = server.STREAM_ROOT
            previous_secret = server.CHAT_SECRET
            previous_cluster = server.CLUSTER
            previous_jobs = dict(server.STREAM_JOBS)
            server.STREAM_ROOT = root / "streams"
            server.STREAM_ROOT.mkdir()
            server.CHAT_SECRET = b"test main secret for remote dispatch failure"
            server.CLUSTER = make_cluster(
                "main", "worker", "http://worker.test:8081", "http://main.test:8081", video_worker="worker")
            server.STREAM_JOBS.clear()
            self.addCleanup(setattr, server, "STREAM_ROOT", previous_root)
            self.addCleanup(setattr, server, "CHAT_SECRET", previous_secret)
            self.addCleanup(setattr, server, "CLUSTER", previous_cluster)
            self.addCleanup(lambda: (server.STREAM_JOBS.clear(), server.STREAM_JOBS.update(previous_jobs)))
            with mock.patch.object(server, "_probe_video_duration", return_value=80.0), \
                 mock.patch.object(server, "cancel_player_streams"), \
                 mock.patch.object(server, "_start_remote_gpu_stream", return_value=(None, "worker timed out")), \
                 mock.patch.object(server, "find_ffmpeg", return_value="/usr/bin/ffmpeg"), \
                 mock.patch.object(server.threading, "Thread") as thread:
                key, job = server.create_stream_job(media, "user", "720p", 0.0, "player-test-identifier")
            self.assertTrue(job["worker_fallback"])
            self.assertEqual(job["status"], "starting")
            self.assertEqual(job["backend"], "CPU · libx264")
            thread.assert_called_once()


    def test_stale_stream_jobs_do_not_occupy_active_capacity(self):
        previous_jobs = dict(server.STREAM_JOBS)
        server.STREAM_JOBS.clear()
        self.addCleanup(lambda: (server.STREAM_JOBS.clear(), server.STREAM_JOBS.update(previous_jobs)))
        stale = {"status": "encoding", "created_at": 1.0, "last_activity_at": 1.0,
                 "viewers": {"abandoned-player"}, "process": None}
        server.STREAM_JOBS["stale"] = stale
        with server.STREAM_LOCK:
            active = server._count_active_stream_jobs_locked()
        self.assertEqual(active, 0)
        self.assertEqual(stale["status"], "cancelled")

    def test_stream_status_and_start_payload_hide_encoder_backend(self):
        job = {"status": "encoding", "format": "mp4", "backend": "Quadro K620 · NVENC",
               "worker_fallback": False, "viewers": {"player-test-identifier"}}
        start = server.stream_job_response("a" * 32, "/stream", job)
        status = server._stream_status_payload(job)
        self.assertNotIn("backend", start)
        self.assertNotIn("backend", status)
        self.assertFalse(status["worker_fallback"])

    def test_remote_video_job_can_fall_back_to_main_cpu(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            media = root / "source.mp4"
            media.write_bytes(b"source")
            output_dir = root / "streams" / ("a" * 32)
            output_dir.mkdir(parents=True)
            previous_root = server.STREAM_ROOT
            previous_jobs = dict(server.STREAM_JOBS)
            server.STREAM_ROOT = root / "streams"
            server.STREAM_JOBS.clear()
            self.addCleanup(setattr, server, "STREAM_ROOT", previous_root)
            self.addCleanup(lambda: (server.STREAM_JOBS.clear(), server.STREAM_JOBS.update(previous_jobs)))
            info = media.stat()
            job = {"scope": "user", "source": str(media), "source_dev": info.st_dev,
                   "source_ino": info.st_ino, "quality": "720p", "format": "mp4",
                   "status": "encoding", "streamable": True, "duration": 60.0,
                   "seek_seconds": 2.0, "offset": 2.0, "output": str(output_dir / "video.mp4"),
                   "viewers": {"player-test-identifier"}, "remote_worker": "worker",
                   "remote_key": "b" * 32, "remote_source_token": "token",
                   "last_activity_at": __import__("time").time()}
            key = "a" * 32
            server.STREAM_JOBS[key] = job
            with mock.patch.object(server, "find_ffmpeg", return_value="/usr/bin/ffmpeg"), \
                 mock.patch.object(server, "_cancel_remote_video_job"), \
                 mock.patch.object(server, "_remove_remote_video_source"), \
                 mock.patch.object(server.threading, "Thread") as thread:
                self.assertTrue(server._fallback_remote_video_job_to_local(key, "peer offline"))
            self.assertEqual(job["remote_worker"], "")
            self.assertEqual(job["remote_key"], "")
            self.assertTrue(job["worker_fallback"])
            self.assertEqual(job["status"], "starting")
            self.assertEqual(len(thread.call_args_list), 2)
            self.assertEqual(thread.call_args_list[-1].kwargs["target"], server._stream_transcode_worker)

    def test_remote_status_error_falls_back_before_marking_main_job_failed(self):
        with tempfile.TemporaryDirectory() as temporary:
            source = Path(temporary) / "source.mp4"
            source.write_bytes(b"source")
            info = source.stat()
            key = "e" * 32
            job = {"scope": "admin", "source": str(source), "source_dev": info.st_dev,
                   "source_ino": info.st_ino, "status": "encoding", "remote_worker": "worker",
                   "remote_key": "f" * 32, "remote_source_token": "token", "format": "mp4",
                   "viewers": {"player-test-identifier"}, "last_activity_at": 1.0}
            previous_jobs = dict(server.STREAM_JOBS)
            server.STREAM_JOBS.clear()
            server.STREAM_JOBS[key] = job
            self.addCleanup(lambda: (server.STREAM_JOBS.clear(), server.STREAM_JOBS.update(previous_jobs)))

            class FakeHandler:
                def __init__(self):
                    self.payload = None
                    self.status = None
                def send_bytes(self, body, content_type, status=200, **kwargs):
                    self.payload = json.loads(body.decode("utf-8"))
                    self.status = status

            def fallback(job_key, reason):
                self.assertEqual(job_key, key)
                self.assertEqual(job["status"], "encoding")
                job.update(status="starting", remote_worker="", remote_key="", worker_fallback=True)
                return True

            handler = FakeHandler()
            with mock.patch.object(server, "_fetch_remote_video_status", return_value={
                    "ok": True, "status": "error", "error": "worker encoder stopped"}), \
                 mock.patch.object(server, "_fallback_remote_video_job_to_local", side_effect=fallback):
                server.serve_stream_asset(handler, key, "status", "admin")
            self.assertEqual(handler.status, 200)
            self.assertTrue(handler.payload["worker_fallback"])
            self.assertEqual(handler.payload["status"], "starting")

    def test_nvenc_uses_speed_first_preset(self):
        source = (Path(__file__).parents[1] / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('["-c:v", "h264_nvenc", "-preset", "p1", "-pix_fmt", "yuv420p"]', source)


if __name__ == "__main__":
    unittest.main()
