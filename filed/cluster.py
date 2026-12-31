"""Authenticated peer communication for a small network of independent Filed nodes.

The cluster channel advertises peer health and supports bounded remote video-worker
requests. It does not copy application databases, accounts, chat history or files.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from urllib import error as urllib_error, request as urllib_request
from urllib.parse import urlsplit

HEARTBEAT_PATH = "/_filed/cluster/heartbeat"
VIDEO_API_PREFIX = "/_filed/cluster/video/"
VIDEO_SOURCE_PREFIX = "/_filed/cluster/video/source/"
VIDEO_START_PATH = VIDEO_API_PREFIX + "start"
_NODE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,48}$")
_CLUSTER_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
MAX_CONFIG_BYTES = 64 * 1024
MAX_HEARTBEAT_BYTES = 8 * 1024
MAX_PEERS = 32
CLOCK_SKEW_SECONDS = 90


class ClusterConfigError(ValueError):
    pass


def _clean_base_url(value, allow_http=False):
    text = str(value or "").strip().rstrip("/")
    if len(text) > 2048:
        raise ClusterConfigError("Peer URLs must be no longer than 2048 characters")
    parsed = urlsplit(text)
    if (parsed.scheme not in (("https", "http") if allow_http else ("https",))
            or not parsed.hostname or parsed.username or parsed.password
            or parsed.query or parsed.fragment or parsed.path not in ("", "/")):
        raise ClusterConfigError("Peer URLs must be HTTPS origins without credentials, paths, queries or fragments")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise ClusterConfigError("Peer URL has an invalid port") from exc
    return text


def validate_config(raw):
    if not isinstance(raw, dict):
        raise ClusterConfigError("Cluster config must be a JSON object")
    if not raw.get("enabled", True):
        return None
    cluster_id = str(raw.get("cluster_id", "")).strip()
    node_id = str(raw.get("node_id", "")).strip()
    node_name = " ".join(str(raw.get("node_name", node_id)).split())[:64]
    secret = str(raw.get("shared_secret", ""))
    allow_http = bool(raw.get("allow_insecure_http", False))
    node_url = _clean_base_url(raw.get("node_url", ""), allow_http)
    if not _CLUSTER_ID_RE.fullmatch(cluster_id):
        raise ClusterConfigError("cluster_id must use 1–64 letters, numbers, dots, underscores or hyphens")
    if not _NODE_ID_RE.fullmatch(node_id):
        raise ClusterConfigError("node_id must use 1–48 letters, numbers, underscores or hyphens")
    if len(secret.encode("utf-8")) < 32:
        raise ClusterConfigError("shared_secret must be at least 32 bytes; generate one with: openssl rand -hex 32")
    if not node_name:
        node_name = node_id
    raw_peers = raw.get("peers", [])
    if not isinstance(raw_peers, list) or len(raw_peers) > MAX_PEERS:
        raise ClusterConfigError("peers must be a list containing no more than %d nodes" % MAX_PEERS)
    peers = []
    seen = {node_id}
    for item in raw_peers:
        if not isinstance(item, dict):
            raise ClusterConfigError("Every peer must be an object with id, name and url")
        peer_id = str(item.get("id", "")).strip()
        if not _NODE_ID_RE.fullmatch(peer_id):
            raise ClusterConfigError("Peer IDs must use 1–48 letters, numbers, underscores or hyphens")
        if peer_id in seen:
            raise ClusterConfigError("Duplicate cluster node ID: %s" % peer_id)
        seen.add(peer_id)
        peer_name = " ".join(str(item.get("name", peer_id)).split())[:64] or peer_id
        peer_url = _clean_base_url(item.get("url", ""), allow_http)
        peers.append({"id": peer_id, "name": peer_name, "url": peer_url})
    video_worker = str(raw.get("video_worker", "") or "").strip()
    if video_worker and not any(item["id"] == video_worker for item in peers):
        raise ClusterConfigError("video_worker must name one of the configured peers")
    try:
        interval = int(raw.get("heartbeat_interval_seconds", 15))
    except (TypeError, ValueError) as exc:
        raise ClusterConfigError("heartbeat_interval_seconds must be a whole number") from exc
    if not 5 <= interval <= 300:
        raise ClusterConfigError("heartbeat_interval_seconds must be between 5 and 300")
    return {
        "enabled": True,
        "cluster_id": cluster_id,
        "node_id": node_id,
        "node_name": node_name,
        "node_url": node_url,
        "secret": secret.encode("utf-8"),
        "peers": peers,
        "video_worker": video_worker,
        "interval": interval,
        "allow_http": allow_http,
    }


def load_config(path):
    """Load a cluster config; an absent file means clustering is disabled."""
    path = Path(path).expanduser()
    if path.is_symlink():
        raise ClusterConfigError("Cluster config must not be a symbolic link")
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    if not path.is_file() or info.st_size > MAX_CONFIG_BYTES:
        raise ClusterConfigError("Cluster config must be a regular file smaller than 64 KiB")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ClusterConfigError("Cannot read cluster config: %s" % exc) from exc
    return validate_config(raw)


class ClusterManager:
    def __init__(self, config, opener=None, clock=None):
        if not config or not config.get("enabled"):
            raise ValueError("ClusterManager requires an enabled config")
        self.config = config
        self.opener = opener or urllib_request.urlopen
        self.clock = clock or time.time
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.thread = None
        self.seen = {}
        self.last_errors = {}
        self.replay = {}

    @property
    def enabled(self):
        return True

    def _signature(self, timestamp, sender_id, body):
        signed = str(timestamp).encode("ascii") + b"\n" + sender_id.encode("ascii") + b"\n" + body
        return hmac.new(self.config["secret"], signed, hashlib.sha256).hexdigest()

    def peer(self, peer_id):
        """Return a copy of a configured peer, never an arbitrary URL."""
        with self.lock:
            peer = next((item for item in self.config["peers"] if item["id"] == str(peer_id)), None)
            return dict(peer) if peer else None

    def make_request_headers(self, method, path, body=b"", range_header=""):
        """Sign a small cluster RPC, including its exact path and optional Range."""
        method = str(method or "GET").upper()
        path = str(path or "")
        if method not in ("GET", "POST") or not path.startswith(VIDEO_API_PREFIX) or len(path) > 4096:
            raise ClusterConfigError("Invalid cluster video request")
        if not isinstance(body, bytes):
            raise TypeError("Cluster request body must be bytes")
        timestamp = int(self.clock())
        nonce = secrets.token_urlsafe(18)
        digest = hashlib.sha256(body).hexdigest()
        sender = self.config["node_id"]
        range_header = str(range_header or "")
        signed = (str(timestamp) + "\n" + sender + "\n" + nonce + "\n" + method + "\n"
                  + path + "\n" + digest + "\n" + range_header).encode("utf-8")
        signature = hmac.new(self.config["secret"], signed, hashlib.sha256).hexdigest()
        return {
            "X-Filed-Cluster-Node": sender,
            "X-Filed-Cluster-Time": str(timestamp),
            "X-Filed-Cluster-Nonce": nonce,
            "X-Filed-Cluster-Body-SHA256": digest,
            "X-Filed-Cluster-Signature": signature,
            "User-Agent": "Filed-Cluster/1.2.139",
        }

    def authenticate_request(self, method, path, headers, body=b""):
        """Authenticate and replay-protect a signed peer video RPC."""
        method = str(method or "GET").upper()
        path = str(path or "")
        if method not in ("GET", "POST") or not path.startswith(VIDEO_API_PREFIX) or len(path) > 4096:
            raise ClusterConfigError("Invalid cluster video request")
        sender = str(headers.get("X-Filed-Cluster-Node", "")).strip()
        timestamp_text = str(headers.get("X-Filed-Cluster-Time", "")).strip()
        nonce = str(headers.get("X-Filed-Cluster-Nonce", "")).strip()
        digest = str(headers.get("X-Filed-Cluster-Body-SHA256", "")).strip().lower()
        signature = str(headers.get("X-Filed-Cluster-Signature", "")).strip().lower()
        try:
            timestamp = int(timestamp_text)
        except (TypeError, ValueError) as exc:
            raise ClusterConfigError("Invalid cluster request timestamp") from exc
        now = int(self.clock())
        if abs(now - timestamp) > CLOCK_SKEW_SECONDS:
            raise ClusterConfigError("Cluster request timestamp is outside the allowed window")
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", nonce):
            raise ClusterConfigError("Invalid cluster request nonce")
        if not re.fullmatch(r"[a-f0-9]{64}", digest) or not re.fullmatch(r"[a-f0-9]{64}", signature):
            raise ClusterConfigError("Invalid cluster request signature")
        actual_digest = hashlib.sha256(body).hexdigest()
        if not hmac.compare_digest(actual_digest, digest):
            raise ClusterConfigError("Cluster request body did not match its signature")
        if self.peer(sender) is None:
            raise ClusterConfigError("Sender is not a configured peer")
        range_header = str(headers.get("Range", ""))
        signed = (str(timestamp) + "\n" + sender + "\n" + nonce + "\n" + method + "\n"
                  + path + "\n" + digest + "\n" + range_header).encode("utf-8")
        expected = hmac.new(self.config["secret"], signed, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise ClusterConfigError("Cluster request signature did not match")
        with self.lock:
            self.replay = {key: seen_at for key, seen_at in self.replay.items()
                           if now - seen_at <= CLOCK_SKEW_SECONDS}
            replay_key = ("rpc:" + sender, nonce)
            if replay_key in self.replay:
                raise ClusterConfigError("Cluster request was already received")
            self.replay[replay_key] = now
        return sender

    def make_heartbeat(self):
        now = int(self.clock())
        payload = {
            "cluster_id": self.config["cluster_id"],
            "node_id": self.config["node_id"],
            "node_name": self.config["node_name"],
            "version": "1.2.139",
            "sent_at": now,
            "nonce": secrets.token_urlsafe(18),
        }
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "Filed-Cluster/1.2.139",
            "X-Filed-Cluster-Node": self.config["node_id"],
            "X-Filed-Cluster-Time": str(now),
            "X-Filed-Cluster-Signature": self._signature(now, self.config["node_id"], body),
        }
        return body, headers

    def accept_heartbeat(self, body, headers):
        if len(body) > MAX_HEARTBEAT_BYTES:
            raise ClusterConfigError("Heartbeat is too large")
        sender_id = str(headers.get("X-Filed-Cluster-Node", "")).strip()
        timestamp_text = str(headers.get("X-Filed-Cluster-Time", "")).strip()
        signature = str(headers.get("X-Filed-Cluster-Signature", "")).strip().lower()
        try:
            timestamp = int(timestamp_text)
            payload = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeError, json.JSONDecodeError) as exc:
            raise ClusterConfigError("Invalid heartbeat") from exc
        now = int(self.clock())
        if abs(now - timestamp) > CLOCK_SKEW_SECONDS:
            raise ClusterConfigError("Heartbeat timestamp is outside the allowed window")
        if not re.fullmatch(r"[a-f0-9]{64}", signature):
            raise ClusterConfigError("Invalid heartbeat signature")
        expected = self._signature(timestamp, sender_id, body)
        if not hmac.compare_digest(expected, signature):
            raise ClusterConfigError("Heartbeat signature did not match")
        peer = next((item for item in self.config["peers"] if item["id"] == sender_id), None)
        if peer is None:
            raise ClusterConfigError("Sender is not a configured peer")
        if not isinstance(payload, dict) or payload.get("cluster_id") != self.config["cluster_id"]:
            raise ClusterConfigError("Heartbeat belongs to a different cluster")
        if payload.get("node_id") != sender_id or int(payload.get("sent_at", 0) or 0) != timestamp:
            raise ClusterConfigError("Heartbeat identity or timestamp did not match its signature")
        nonce = str(payload.get("nonce", ""))
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", nonce):
            raise ClusterConfigError("Heartbeat nonce is invalid")
        version = str(payload.get("version", ""))[:32]
        with self.lock:
            # Expire old nonce entries to bound memory and reject replayed packets.
            self.replay = {key: seen_at for key, seen_at in self.replay.items() if now - seen_at <= CLOCK_SKEW_SECONDS}
            replay_key = (sender_id, nonce)
            if replay_key in self.replay:
                raise ClusterConfigError("Heartbeat was already received")
            self.replay[replay_key] = now
            self.seen[sender_id] = {"last_seen": now, "version": version}
            self.last_errors.pop(sender_id, None)
        return {"ok": True, "node_id": self.config["node_id"]}

    def send_heartbeats_once(self):
        peers = self.config["peers"]
        if not peers:
            return
        body, common_headers = self.make_heartbeat()

        def send_one(peer):
            request = urllib_request.Request(peer["url"] + HEARTBEAT_PATH, data=body,
                                             headers=dict(common_headers), method="POST")
            try:
                with self.opener(request, timeout=4) as response:
                    status = int(getattr(response, "status", response.getcode()))
                    if status != 200:
                        raise OSError("peer returned HTTP %s" % status)
                    response.read(2048)
                with self.lock:
                    self.last_errors.pop(peer["id"], None)
            except (OSError, urllib_error.URLError, TimeoutError, ValueError) as exc:
                with self.lock:
                    self.last_errors[peer["id"]] = str(exc)[:160]

        # A dead peer must not delay heartbeats to the rest of the network.
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, len(peers))) as pool:
            list(pool.map(send_one, peers))

    def start(self):
        if self.thread:
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, name="filed-cluster-heartbeats", daemon=True)
        self.thread.start()

    def _run(self):
        while not self.stop_event.is_set():
            self.send_heartbeats_once()
            if self.stop_event.wait(self.config["interval"]):
                break

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=6)
            self.thread = None

    def status(self):
        now = int(self.clock())
        stale_after = max(45, self.config["interval"] * 3)
        with self.lock:
            peers = []
            for peer in self.config["peers"]:
                received = self.seen.get(peer["id"], {})
                last_seen = int(received.get("last_seen", 0) or 0)
                age = max(0, now - last_seen) if last_seen else None
                online = bool(last_seen and age <= stale_after)
                peers.append({
                    "id": peer["id"], "name": peer["name"], "url": peer["url"],
                    "online": online, "last_seen": last_seen, "age_seconds": age,
                    "version": received.get("version", ""),
                    "last_error": self.last_errors.get(peer["id"], ""),
                })
        return {
            "enabled": True,
            "cluster_id": self.config["cluster_id"],
            "node_id": self.config["node_id"],
            "node_name": self.config["node_name"],
            "node_url": self.config["node_url"],
            "heartbeat_interval_seconds": self.config["interval"],
            "peers": peers,
        }
