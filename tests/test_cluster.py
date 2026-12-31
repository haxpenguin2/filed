import http.client
import json
import os
import threading
import shutil
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from filed import cluster
from filed import server as filed_server


SECRET = "a" * 64


def config(node_id, peer_id, peer_url=None, now_url=None):
    return cluster.validate_config({
        "enabled": True,
        "cluster_id": "test-network",
        "node_id": node_id,
        "node_name": node_id.upper(),
        "node_url": now_url or "https://%s.example.test" % node_id,
        "shared_secret": SECRET,
        "heartbeat_interval_seconds": 10,
        "peers": ([{"id": peer_id, "name": peer_id.upper(),
                    "url": peer_url or "https://%s.example.test" % peer_id}] if peer_id else []),
    })


class ClusterConfigTests(unittest.TestCase):
    def test_disabled_or_missing_config(self):
        self.assertIsNone(cluster.validate_config({"enabled": False}))
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        self.assertIsNone(cluster.load_config(tmp / "missing.json"))

    def test_loads_a_valid_config(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        path = tmp / "cluster.json"
        path.write_text(json.dumps({
            "cluster_id": "abc", "node_id": "node-a", "node_url": "https://a.example.test",
            "shared_secret": SECRET, "peers": [{"id": "node-b", "url": "https://b.example.test"}],
        }))
        loaded = cluster.load_config(path)
        self.assertEqual(loaded["node_id"], "node-a")
        self.assertEqual(loaded["peers"][0]["id"], "node-b")

    def test_requires_long_shared_secret(self):
        raw = {"cluster_id": "abc", "node_id": "a", "node_url": "https://a.test",
               "shared_secret": "short", "peers": []}
        with self.assertRaises(cluster.ClusterConfigError):
            cluster.validate_config(raw)

    def test_rejects_insecure_http_by_default(self):
        raw = {"cluster_id": "abc", "node_id": "a", "node_url": "http://a.test",
               "shared_secret": SECRET, "peers": []}
        with self.assertRaises(cluster.ClusterConfigError):
            cluster.validate_config(raw)
        raw["allow_insecure_http"] = True
        self.assertTrue(cluster.validate_config(raw)["allow_http"])

    def test_rejects_duplicate_and_self_peer_ids(self):
        raw = {"cluster_id": "abc", "node_id": "a", "node_url": "https://a.test",
               "shared_secret": SECRET, "peers": [{"id": "a", "url": "https://a.test"}]}
        with self.assertRaises(cluster.ClusterConfigError):
            cluster.validate_config(raw)

    def test_rejects_peer_url_credentials_and_paths(self):
        raw = {"cluster_id": "abc", "node_id": "a", "node_url": "https://a.test",
               "shared_secret": SECRET, "peers": [{"id": "b", "url": "https://user:pass@b.test"}]}
        with self.assertRaises(cluster.ClusterConfigError):
            cluster.validate_config(raw)
        raw["peers"][0]["url"] = "https://b.test/prefix"
        with self.assertRaises(cluster.ClusterConfigError):
            cluster.validate_config(raw)

    def test_video_worker_must_be_a_configured_peer(self):
        raw = {"cluster_id": "abc", "node_id": "a", "node_url": "https://a.test",
               "shared_secret": SECRET, "peers": [{"id": "b", "url": "https://b.test"}],
               "video_worker": "b"}
        self.assertEqual(cluster.validate_config(raw)["video_worker"], "b")
        raw["video_worker"] = "unknown"
        with self.assertRaises(cluster.ClusterConfigError):
            cluster.validate_config(raw)


class ClusterHeartbeatTests(unittest.TestCase):
    def setUp(self):
        self.now = 1_700_000_000
        self.a = cluster.ClusterManager(config("node-a", "node-b"), clock=lambda: self.now)
        self.b = cluster.ClusterManager(config("node-b", "node-a"), clock=lambda: self.now)

    def test_signed_heartbeat_updates_peer_status(self):
        body, headers = self.a.make_heartbeat()
        result = self.b.accept_heartbeat(body, headers)
        self.assertTrue(result["ok"])
        status = self.b.status()
        self.assertEqual(status["node_id"], "node-b")
        self.assertTrue(status["peers"][0]["online"])
        self.assertEqual(status["peers"][0]["version"], "1.2.139")

    def test_duplicate_heartbeat_is_rejected(self):
        body, headers = self.a.make_heartbeat()
        self.b.accept_heartbeat(body, headers)
        with self.assertRaises(cluster.ClusterConfigError):
            self.b.accept_heartbeat(body, headers)

    def test_signed_video_rpc_authenticates_method_path_and_range(self):
        path = cluster.VIDEO_API_PREFIX + "a" * 32 + "/video.mp4"
        headers = self.a.make_request_headers("GET", path, range_header="bytes=0-1023")
        headers["Range"] = "bytes=0-1023"
        self.assertEqual(self.b.authenticate_request("GET", path, headers), "node-a")
        with self.assertRaises(cluster.ClusterConfigError):
            self.b.authenticate_request("GET", path, headers)

    def test_video_rpc_rejects_modified_range(self):
        path = cluster.VIDEO_API_PREFIX + "a" * 32 + "/video.mp4"
        headers = self.a.make_request_headers("GET", path, range_header="bytes=0-1023")
        headers["Range"] = "bytes=0-2047"
        with self.assertRaises(cluster.ClusterConfigError):
            self.b.authenticate_request("GET", path, headers)

    def test_tampered_body_is_rejected(self):
        body, headers = self.a.make_heartbeat()
        with self.assertRaises(cluster.ClusterConfigError):
            self.b.accept_heartbeat(body + b" ", headers)

    def test_unknown_sender_is_rejected(self):
        body, headers = self.a.make_heartbeat()
        headers["X-Filed-Cluster-Node"] = "unlisted-node"
        with self.assertRaises(cluster.ClusterConfigError):
            self.b.accept_heartbeat(body, headers)

    def test_stale_timestamp_is_rejected(self):
        body, headers = self.a.make_heartbeat()
        self.now += cluster.CLOCK_SKEW_SECONDS + 1
        with self.assertRaises(cluster.ClusterConfigError):
            self.b.accept_heartbeat(body, headers)

    def test_other_cluster_is_rejected(self):
        body, headers = self.a.make_heartbeat()
        body = body.replace(b"test-network", b"other-network")
        # Signature is no longer valid after the change; either check is a safe rejection.
        with self.assertRaises(cluster.ClusterConfigError):
            self.b.accept_heartbeat(body, headers)

    def test_peer_status_expires(self):
        body, headers = self.a.make_heartbeat()
        self.b.accept_heartbeat(body, headers)
        self.now += 46
        self.assertFalse(self.b.status()["peers"][0]["online"])

    def test_http_endpoint_accepts_signed_peer_before_user_login(self):
        sender = cluster.ClusterManager(config("node-a", "node-b"))
        receiver = cluster.ClusterManager(config("node-b", "node-a"))
        httpd = filed_server.FiledServer(("127.0.0.1", 0), filed_server.Handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        with mock.patch.object(filed_server, "CLUSTER", receiver):
            thread.start()
            try:
                body, headers = sender.make_heartbeat()
                connection = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=3)
                connection.request("POST", cluster.HEARTBEAT_PATH, body=body, headers=headers)
                response = connection.getresponse()
                payload = response.read()
                connection.close()
                self.assertEqual(response.status, 200, payload.decode("utf-8", "replace"))
                self.assertTrue(receiver.status()["peers"][0]["online"])
            finally:
                httpd.shutdown()
                httpd.server_close()
                thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
