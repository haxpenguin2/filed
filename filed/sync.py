"""Filed multi-node data sync: portal files and chat handoff over signed peers.

filed.cluster connects peers for health and GPU video offload but replicates no
data ("It does not copy application databases, accounts, chat history or
files"). This module is the missing piece:

- Files under FILED_ROOT sync by manifest diff. Every node scans its tree,
  exchanges (path, size, mtime) manifests with each peer, and transfers only
  what differs. Deletes propagate as tombstones kept in a per-node state dir.
- The chat database is single-writer. The primary node snapshots it with the
  sqlite backup API and pushes snapshots to standbys, which merge them into
  their replica. A standby promotes itself to writer when the primary has been
  unreachable for promote_after_seconds; when the old primary returns it merges
  the promoted replica (outage messages) before resuming writes. Merges are
  INSERT OR IGNORE by primary key, so neither side ever loses history.
- Chat-side files (voice recordings, avatars, uploads under CHAT_ROOT) sync by
  the same manifest protocol, excluding the database itself.
- Static site assets (SITE_ROOT: favicon, game manifests) sync by the same
  manifest protocol when a site directory is configured, so every node serves
  identical branding and site files.

Requests are signed with the same HMAC scheme as filed.cluster, replay-
protected by timestamp and nonce, and only ever go to configured peers.
Pure standard library.
"""

import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import shutil
import sqlite3
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

SYNC_PREFIX = "/_filed/sync/"
MAX_CONFIG_BYTES = 64 * 1024
MAX_MANIFEST_ENTRIES = 2_000_000
CLOCK_SKEW_SECONDS = 300
TOMBSTONE_SECONDS = 30 * 86400
DEFAULT_PROMOTE_AFTER = 600
DEFAULT_SCAN_SECONDS = 300
DEFAULT_CHAT_SECONDS = 120
DEFAULT_MAX_FILE_BYTES = 16 * 1024 * 1024 * 1024
DEFAULT_WORKERS = 4
DEFAULT_STARTUP_TIMEOUT = 300
# Tables merged across nodes when a promoted replica returns to the primary.
# Every other table is left alone; merges only ever INSERT OR IGNORE missing
# rows, never overwrite or delete.
MERGE_TABLES = (
    "chat_messages", "chat_message_attachments", "chat_reactions",
    "chat_notifications", "chat_files", "video_watch_progress", "file_tags",
    "book_reading_progress", "chat_pins",
)
NODE_ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
SCOPE_FILES = "files"
SCOPE_CHATFILES = "chatfiles"
SCOPE_SITE = "site"


class SyncConfigError(ValueError):
    """Raised when a sync config is missing fields or holds unsafe values."""


def _clean_url(value, allow_http=False):
    text = str(value or "").strip()
    if not text:
        raise SyncConfigError("Peer URL is required")
    parsed = urlsplit(text)
    if parsed.scheme not in ("https", "http") or parsed.path.strip("/") or parsed.query or parsed.fragment:
        # Bare origins only ("https://host:port"); reject paths, queries, fragments.
        raise SyncConfigError("Peer URL must be an HTTPS origin (or http with allow_insecure_http)")
    if parsed.scheme == "http" and not allow_http:
        raise SyncConfigError("Peer URL must use https unless allow_insecure_http is set")
    return text.rstrip("/")


def validate_config(raw):
    if not isinstance(raw, dict):
        raise SyncConfigError("Sync config must be a JSON object")
    if not raw.get("enabled"):
        raise SyncConfigError("Sync config must set enabled: true")
    role = str(raw.get("role", "")).strip()
    if role not in ("primary", "standby"):
        raise SyncConfigError("Sync role must be 'primary' or 'standby'")
    node_id = str(raw.get("node_id", "")).strip()
    if not NODE_ID_RE.fullmatch(node_id):
        raise SyncConfigError("Sync node_id must be lowercase letters, digits and dashes")
    secret_text = str(raw.get("shared_secret", ""))
    try:
        secret = bytes.fromhex(secret_text)
    except ValueError as exc:
        raise SyncConfigError("Sync shared_secret must be hex") from exc
    if len(secret) < 32:
        raise SyncConfigError("Sync shared_secret must be at least 32 bytes (openssl rand -hex 32)")
    peers_raw = raw.get("peers")
    if not isinstance(peers_raw, list) or not 1 <= len(peers_raw) <= 32:
        raise SyncConfigError("Sync needs between 1 and 32 peers")
    allow_http = bool(raw.get("allow_insecure_http"))
    peers = {}
    for item in peers_raw:
        if not isinstance(item, dict):
            raise SyncConfigError("Sync peers must be objects")
        peer_id = str(item.get("id", "")).strip()
        if not NODE_ID_RE.fullmatch(peer_id) or peer_id == node_id:
            raise SyncConfigError("Peer id must be lowercase and differ from this node's")
        if peer_id in peers:
            raise SyncConfigError("Duplicate peer id")
        url = _clean_url(item.get("url", ""), allow_http)
        peers[peer_id] = {"id": peer_id, "url": url}
    def number(name, default, low, high):
        try:
            value = int(raw.get(name, default))
        except (TypeError, ValueError) as exc:
            raise SyncConfigError("Sync %s must be an integer" % name) from exc
        if not low <= value <= high:
            raise SyncConfigError("Sync %s out of range" % name)
        return value
    return {
        "enabled": True,
        "role": role,
        "node_id": node_id,
        "secret": secret,
        "peers": list(peers.values()),
        "promote_after": number("promote_after_seconds", DEFAULT_PROMOTE_AFTER, 60, 86400),
        "scan_seconds": number("file_scan_seconds", DEFAULT_SCAN_SECONDS, 30, 86400),
        "chat_seconds": number("chat_snapshot_seconds", DEFAULT_CHAT_SECONDS, 30, 86400),
        "max_file_bytes": number("max_file_bytes", DEFAULT_MAX_FILE_BYTES, 1024, DEFAULT_MAX_FILE_BYTES),
        "workers": number("transfer_workers", DEFAULT_WORKERS, 1, 16),
        "startup_timeout": number("startup_timeout_seconds", DEFAULT_STARTUP_TIMEOUT, 0, 86400),
    }


def load_config(path):
    """Load a sync config; an absent file means sync is disabled."""
    path = Path(path).expanduser()
    if path.is_symlink():
        raise SyncConfigError("Sync config must not be a symbolic link")
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    if not path.is_file() or info.st_size > MAX_CONFIG_BYTES:
        raise SyncConfigError("Sync config must be a regular file smaller than 64 KiB")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise SyncConfigError("Cannot read sync config: %s" % exc) from exc
    return validate_config(raw)


class SyncManager:
    """Keeps portal files and the chat database identical across Filed nodes."""

    def __init__(self, config, files_root, chat_root, site_root=None, opener=None, clock=None):
        if not config or not config.get("enabled"):
            raise ValueError("SyncManager requires an enabled config")
        self.config = config
        self.files_root = Path(files_root).resolve()
        self.chat_root = Path(chat_root).resolve()
        self.site_root = Path(site_root).resolve() if site_root else None
        self.chat_db = self.chat_root / "chat.sqlite3"
        self.state_dir = self.chat_root.parent / ".filed-sync"
        self.opener = opener or __import__("urllib.request", fromlist=["urlopen"]).urlopen
        self.clock = clock or time.time
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.threads = []
        self.replay = {}
        self.local = {scope: {} for scope in self.scopes}
        self.local_dirs = {scope: [] for scope in self.scopes}
        self.tombstones = {scope: {} for scope in self.scopes}
        self.peers = {}
        for peer in config["peers"]:
            self.peers[peer["id"]] = {"url": peer["url"], "manifest": {}, "dirs": [], "tombstones": {},
                                      "last_contact": 0.0, "failures": 0, "chat_sha": ""}
        self.promoted = False
        self.last_error = ""
        self._load_state()

    @property
    def scopes(self):
        """Sync scopes this node runs: portal files and chat files, plus site
        assets when a site directory is configured."""
        if self.site_root is not None:
            return (SCOPE_FILES, SCOPE_CHATFILES, SCOPE_SITE)
        return (SCOPE_FILES, SCOPE_CHATFILES)

    def _scope_root(self, scope):
        if scope == SCOPE_FILES:
            return self.files_root
        if scope == SCOPE_CHATFILES:
            return self.chat_root
        return self.site_root

    def _load_state(self):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        try:
            data = json.loads((self.state_dir / "tombstones.json").read_text(encoding="utf-8"))
            for scope in self.scopes:
                self.tombstones[scope] = {str(k): int(v) for k, v in data.get(scope, {}).items()}
            self.promoted = bool(json.loads((self.state_dir / "role.json").read_text(encoding="utf-8")).get("promoted"))
        except (OSError, ValueError):
            pass
        try:
            manifests = json.loads((self.state_dir / "manifests.json").read_text(encoding="utf-8"))
            for scope in self.scopes:
                entry = manifests.get(scope, {})
                if isinstance(entry.get("files"), dict):
                    # Current layout: {"files": {rel: [size, mtime]}, "dirs": [rel, ...]}
                    self.local[scope] = {str(k): [int(v[0]), int(v[1])] for k, v in entry["files"].items()}
                    self.local_dirs[scope] = [str(d) for d in entry.get("dirs", [])]
                else:
                    # Legacy layout: a bare {rel: [size, mtime]} mapping.
                    self.local[scope] = {str(k): [int(v[0]), int(v[1])] for k, v in entry.items()}
                    self.local_dirs[scope] = []
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save_state(self):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        data = {scope: self.tombstones[scope] for scope in self.scopes}
        tmp = self.state_dir / "tombstones.json.tmp"
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, self.state_dir / "tombstones.json")
        tmp = self.state_dir / "role.json.tmp"
        tmp.write_text(json.dumps({"promoted": self.promoted}), encoding="utf-8")
        os.replace(tmp, self.state_dir / "role.json")
        # The last-seen manifests let a restarted node tombstone files it lost
        # while it was down; without them the first scan sees an empty history.
        tmp = self.state_dir / "manifests.json.tmp"
        tmp.write_text(json.dumps({scope: {"files": self.local[scope], "dirs": self.local_dirs[scope]}
                                   for scope in self.scopes}),
                       encoding="utf-8")
        os.replace(tmp, self.state_dir / "manifests.json")

    def is_writer(self):
        """Chat writes are allowed on the primary and on a promoted standby."""
        return self.config["role"] == "primary" or self.promoted

    @property
    def primary_url(self):
        """Base URL this standby forwards chat traffic to, or None when this
        node serves chat itself (primary role, or a promoted standby)."""
        if self.config["role"] != "standby" or self.promoted:
            return None
        for peer in self.config["peers"]:
            return peer["url"]
        return None

    def promote(self):
        if not self.promoted:
            self.promoted = True
            self._save_state()
            print("Filed sync: PROMOTED to chat writer (primary unreachable) — chat writes now land here", flush=True)

    def demote(self):
        if self.promoted:
            self.promoted = False
            self._save_state()
            print("Filed sync: primary reachable again — chat writes handed back", flush=True)

    # -- signing (mirrors filed.cluster, sync-prefixed) ----------------------

    def _headers(self, method, path, body=b"", digest=None):
        if not isinstance(body, bytes):
            raise TypeError("Sync request body must be bytes")
        timestamp = int(self.clock())
        nonce = secrets.token_urlsafe(18)
        if digest is None:
            digest = hashlib.sha256(body).hexdigest()
        sender = self.config["node_id"]
        signed = (str(timestamp) + "\n" + sender + "\n" + nonce + "\n" + method + "\n"
                  + path + "\n" + digest).encode("utf-8")
        signature = hmac.new(self.config["secret"], signed, hashlib.sha256).hexdigest()
        return {
            "X-Filed-Sync-Node": sender,
            "X-Filed-Sync-Time": str(timestamp),
            "X-Filed-Sync-Nonce": nonce,
            "X-Filed-Sync-Body-SHA256": digest,
            "X-Filed-Sync-Signature": signature,
            "User-Agent": "Filed-Sync/1",
        }

    def _authenticate(self, method, path, headers, body=b"", body_digest=None):
        sender = str(headers.get("X-Filed-Sync-Node", "")).strip()
        try:
            timestamp = int(str(headers.get("X-Filed-Sync-Time", "")).strip())
        except (TypeError, ValueError) as exc:
            raise SyncConfigError("Invalid sync timestamp") from exc
        now = int(self.clock())
        if abs(now - timestamp) > CLOCK_SKEW_SECONDS:
            raise SyncConfigError("Sync request timestamp outside the allowed window")
        nonce = str(headers.get("X-Filed-Sync-Nonce", "")).strip()
        digest = str(headers.get("X-Filed-Sync-Body-SHA256", "")).strip().lower()
        signature = str(headers.get("X-Filed-Sync-Signature", "")).strip().lower()
        if not re.fullmatch(r"[A-Za-z0-9_-]{16,64}", nonce):
            raise SyncConfigError("Invalid sync nonce")
        if not re.fullmatch(r"[a-f0-9]{64}", digest) or not re.fullmatch(r"[a-f0-9]{64}", signature):
            raise SyncConfigError("Invalid sync signature")
        if body_digest is not None:
            supplied = body_digest
        else:
            supplied = hashlib.sha256(body).hexdigest()
        if not hmac.compare_digest(supplied, digest):
            raise SyncConfigError("Sync request body did not match its signature")
        if sender not in self.peers:
            raise SyncConfigError("Sender is not a configured peer")
        signed = (str(timestamp) + "\n" + sender + "\n" + nonce + "\n" + method + "\n"
                  + path + "\n" + digest).encode("utf-8")
        expected = hmac.new(self.config["secret"], signed, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature):
            raise SyncConfigError("Sync request signature did not match")
        with self.lock:
            self.replay = {k: v for k, v in self.replay.items() if now - v <= CLOCK_SKEW_SECONDS}
            key = ("req:" + sender, nonce)
            if key in self.replay:
                raise SyncConfigError("Sync request was already received")
            self.replay[key] = now
        return sender

    # -- manifests -----------------------------------------------------------

    def _scan(self, scope):
        root = self._scope_root(scope)
        manifest = {}
        for path in root.rglob("*"):
            rel = path.relative_to(root).as_posix()
            try:
                info = path.lstat()
            except OSError:
                continue
            if not path.is_file() or info.st_size > self.config["max_file_bytes"]:
                continue
            if scope == SCOPE_CHATFILES and (rel == "chat.sqlite3" or rel.startswith("chat.sqlite3-")):
                continue
            manifest[rel] = [info.st_size, info.st_mtime_ns]
            if len(manifest) >= MAX_MANIFEST_ENTRIES:
                break
        return manifest

    def _scan_dirs(self, scope):
        """Relative paths of every directory under the scope root.

        Empty folders carry no files, so the file manifest never sees them;
        a peer listing them lets each node mkdir the others. Creation only:
        a missing directory is never deleted locally, so a folder created on
        one node can never race a delete on the other."""
        root = self._scope_root(scope)
        dirs = []
        for path in root.rglob("*"):
            if not path.is_dir():
                continue
            dirs.append(path.relative_to(root).as_posix())
            if len(dirs) >= MAX_MANIFEST_ENTRIES:
                break
        return dirs

    def _record_deletions(self, scope, manifest):
        """Files that vanished since the last scan become tombstones.

        Tombstone stamps are nanoseconds so a same-second delete-and-recreate
        on either node still orders correctly against file mtimes."""
        previous = self.local[scope]
        now = int(self.clock() * 1_000_000_000)
        for rel in previous:
            if rel not in manifest:
                self.tombstones[scope][rel] = now
        self.local[scope] = manifest

    def _prune_tombstones(self):
        cutoff = int(self.clock() * 1_000_000_000) - TOMBSTONE_SECONDS * 1_000_000_000
        for scope in self.scopes:
            for rel in [k for k, ts in self.tombstones[scope].items() if ts < cutoff]:
                del self.tombstones[scope][rel]

    def _scope_param(self, query):
        from urllib.parse import parse_qs
        values = parse_qs(str(query or ""))
        scope = (values.get("scope") or [""])[0]
        if scope not in self.scopes:
            raise SyncConfigError("Unknown sync scope")
        return scope

    def _read_limited(self, handler, cap):
        try:
            length = int(handler.headers.get("Content-Length", "0"))
        except ValueError as exc:
            raise SyncConfigError("Bad Content-Length") from exc
        if length < 0 or length > cap:
            raise SyncConfigError("Sync request body too large")
        body = b""
        while len(body) < length:
            chunk = handler.rfile.read(min(65536, length - len(body)))
            if not chunk:
                break
            body += chunk
        return body

    # -- request dispatch (called from server.py before the entry gate) -----

    def serve_get(self, handler, path, query):
        """Answer a signed peer GET. JSON endpoints return (status, type, body);
        file and chat-snapshot endpoints are streamed and return None."""
        target = path + (("?" + query) if query else "")
        self._authenticate("GET", target, handler.headers, body=b"")
        if path == SYNC_PREFIX + "manifest":
            scope = self._scope_param(query)
            manifest = self._scan(scope)
            dirs = self._scan_dirs(scope)
            with self.lock:
                self.local[scope] = manifest
                self.local_dirs[scope] = dirs
            return 200, "application/json", json.dumps({"files": manifest, "dirs": dirs}).encode("utf-8")
        if path == SYNC_PREFIX + "tombstones":
            scope = self._scope_param(query)
            return 200, "application/json", json.dumps(self.tombstones[scope]).encode("utf-8")
        if path == SYNC_PREFIX + "chat/manifest":
            info = self.chat_info()
            if not info:
                raise SyncConfigError("Chat database not available")
            return 200, "application/json", json.dumps(info).encode("utf-8")
        if path == SYNC_PREFIX + "chat":
            fd, tmp_name = tempfile.mkstemp(dir=self.state_dir, suffix=".sqlite3")
            os.close(fd)
            tmp = Path(tmp_name)
            self._snapshot(tmp)
            try:
                info = tmp.stat()
                handler.send_response(200)
                handler.send_header("Content-Type", "application/octet-stream")
                handler.send_header("Content-Length", str(info.st_size))
                handler.send_header("Cache-Control", "no-store")
                handler.end_headers()
                with open(tmp, "rb") as handle:
                    while True:
                        chunk = handle.read(1024 * 1024)
                        if not chunk:
                            break
                        handler.wfile.write(chunk)
                return None
            finally:
                try:
                    tmp.unlink()
                except OSError:
                    pass
        if path.startswith(SYNC_PREFIX):
            remainder = unquote(path[len(SYNC_PREFIX):])
            scope, _, rel = remainder.partition("/")
            if scope in self.scopes and rel:
                rel = self._safe_rel(rel)
                root = self._scope_root(scope)
                src = root / rel
                info = src.lstat()
                if not src.is_file() or info.st_size > self.config["max_file_bytes"]:
                    raise SyncConfigError("Not a syncable file: " + rel)
                handler.send_response(200)
                handler.send_header("Content-Type", "application/octet-stream")
                handler.send_header("Content-Length", str(info.st_size))
                handler.send_header("Cache-Control", "no-store")
                handler.end_headers()
                with open(src, "rb") as handle:
                    while True:
                        chunk = handle.read(1024 * 1024)
                        if not chunk:
                            break
                        handler.wfile.write(chunk)
                return None
        raise SyncConfigError("Unknown sync endpoint")

    def serve_post(self, handler, path, query):
        """Answer a signed peer POST: tombstone exchange, file uploads, or chat
        snapshots. JSON endpoints return (status, type, body)."""
        headers = handler.headers
        target = path + (("?" + query) if query else "")
        if path == SYNC_PREFIX + "tombstones":
            body = self._read_limited(handler, 1024 * 1024)
            self._authenticate("POST", target, headers, body=body)
            payload = json.loads(body.decode("utf-8"))
            scope = payload.get("scope")
            tombstones = payload.get("tombstones")
            if scope not in self.scopes or not isinstance(tombstones, dict):
                raise SyncConfigError("Invalid tombstone payload")
            with self.lock:
                for rel, stamp in tombstones.items():
                    rel = self._safe_rel(rel)
                    try:
                        stamp = int(stamp)
                    except (TypeError, ValueError):
                        continue
                    if stamp > self.tombstones[scope].get(rel, 0):
                        self.tombstones[scope][rel] = stamp
                self._prune_tombstones()
                self._save_state()
            return 200, "application/json", b'{"ok":true}'
        remainder = unquote(path[len(SYNC_PREFIX):])
        scope, _, rel = remainder.partition("/")
        is_chat = path == SYNC_PREFIX + "chat"
        if not is_chat and scope not in self.scopes:
            raise SyncConfigError("Unknown sync endpoint")
        try:
            size = int(headers.get("X-Filed-Sync-Size", "-1"))
        except ValueError as exc:
            raise SyncConfigError("Missing upload size") from exc
        cap = 512 * 1024 * 1024 if is_chat else self.config["max_file_bytes"]
        if size < 0 or size > cap:
            raise SyncConfigError("Upload size out of range")
        try:
            mtime_ns = int(headers.get("X-Filed-Sync-Mtime", "0"))
        except ValueError:
            mtime_ns = 0
        fd, tmp_name = tempfile.mkstemp(dir=self.state_dir, suffix=".sqlite3" if is_chat else ".bin")
        os.close(fd)
        tmp = Path(tmp_name)
        digest = hashlib.sha256()
        try:
            with open(tmp, "wb") as handle:
                remaining = size
                while remaining > 0:
                    chunk = handler.rfile.read(min(1024 * 1024, remaining))
                    if not chunk:
                        raise SyncConfigError("Upload ended early")
                    remaining -= len(chunk)
                    digest.update(chunk)
                    handle.write(chunk)
            self._authenticate("POST", target, headers, body_digest=digest.hexdigest())
            if is_chat:
                added = self.merge_snapshot(tmp)
                return 200, "application/json", json.dumps({"ok": True, "added": added}).encode("utf-8")
            self.finalize_upload(scope, self._safe_rel(rel), tmp, size, mtime_ns)
            return 200, "application/json", b'{"ok":true}'
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

    # -- loops, gate, lifecycle ---------------------------------------------

    def files_loop(self):
        while not self.stop_event.wait(self.config["scan_seconds"]):
            for peer_id in self.peers:
                if self.stop_event.is_set():
                    return
                try:
                    self.round_peer(peer_id)
                except Exception as exc:  # noqa: BLE001 - peer outage is not fatal
                    peer = self.peers.get(peer_id)
                    if peer is not None:
                        peer["failures"] = int(peer.get("failures", 0)) + 1
                    self.last_error = str(exc)

    def chat_loop(self):
        while not self.stop_event.wait(self.config["chat_seconds"]):
            try:
                if self.config["role"] == "primary":
                    self._chat_push_once()
                else:
                    self._chat_standby_once()
            except Exception as exc:  # noqa: BLE001
                self.last_error = str(exc)

    def startup_gate(self, timeout):
        """Sync-before-serve: fold every peer in before the server starts.

        Runs one full file round per peer (retrying until the timeout) and
        merges each peer's chat snapshot, so a node that was down collects
        everything it missed — including outage messages written on a promoted
        standby — before it serves anyone. Returns (synced, detail).
        """
        deadline = self.clock() + timeout
        detail = []
        pending = list(self.peers)
        while True:
            for peer_id in list(pending):
                try:
                    self.round_peer(peer_id)
                    detail.append("%s: files synced" % peer_id)
                    pending.remove(peer_id)
                except Exception as exc:  # noqa: BLE001
                    peer = self.peers.get(peer_id)
                    if peer is not None:
                        peer["failures"] = int(peer.get("failures", 0)) + 1
                    detail.append("%s: %s" % (peer_id, exc))
            if not pending or self.clock() >= deadline:
                break
            self.stop_event.wait(min(10.0, max(0.0, deadline - self.clock())))
        for peer_id in self.peers:
            try:
                added = self.chat_pull(peer_id)
                detail.append("%s: chat merged %d rows" % (peer_id, added))
            except Exception as exc:  # noqa: BLE001
                detail.append("%s: chat %s" % (peer_id, exc))
        return not pending, "; ".join(detail)

    def start(self):
        for name, target in (("filed-sync-files", self.files_loop),
                             ("filed-sync-chat", self.chat_loop)):
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self.threads.append(thread)

    def stop(self):
        self.stop_event.set()
        for thread in self.threads:
            thread.join(timeout=5)

    def status(self):
        return {
            "role": self.config["role"],
            "node_id": self.config["node_id"],
            "promoted": self.promoted,
            "chat_writer": self.is_writer(),
            "last_error": self.last_error,
            "peers": {peer_id: {"url": peer["url"], "last_contact": peer["last_contact"],
                                "failures": peer["failures"]}
                      for peer_id, peer in self.peers.items()},
        }

    # -- peer transport ------------------------------------------------------

    def _file_digest(self, path):
        digest = hashlib.sha256()
        with open(path, "rb") as handle:
            while True:
                chunk = handle.read(1024 * 1024)
                if not chunk:
                    break
                digest.update(chunk)
        return digest.hexdigest()

    def _peer_url(self, peer_id, path):
        peer = self.peers.get(peer_id)
        if not peer:
            raise SyncConfigError("Unknown peer")
        return peer["url"] + path

    def _fetch(self, peer_id, path, body=b"", method="GET"):
        url = self._peer_url(peer_id, path)
        headers = self._headers(method, path, body)
        request = __import__("urllib.request", fromlist=["Request"]).Request(
            url, headers=headers, data=body or None, method=method)
        try:
            response = self.opener(request, timeout=600)
        except Exception as exc:  # noqa: BLE001 - peer reachability is data, not a crash
            raise SyncConfigError("Peer %s unreachable: %s" % (peer_id, exc)) from exc
        with response:
            payload = response.read()
        return payload

    def _fetch_stream(self, peer_id, path, dest, expected_size):
        """Stream one file from a peer into dest (a temp file already open)."""
        url = self._peer_url(peer_id, path)
        headers = self._headers("GET", path)
        request = __import__("urllib.request", fromlist=["Request"]).Request(url, headers=headers, method="GET")
        response = self.opener(request, timeout=600)
        written = 0
        with response:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                written += len(chunk)
                if written > expected_size or written > self.config["max_file_bytes"]:
                    raise SyncConfigError("Peer sent more bytes than declared")
                dest.write(chunk)
        if written != expected_size:
            raise SyncConfigError("Peer sent %d bytes, manifest said %d" % (written, expected_size))

    @staticmethod
    def _safe_rel(rel):
        rel = str(rel or "")
        if not rel or rel.startswith("/") or "\\" in rel or "\x00" in rel:
            raise SyncConfigError("Invalid sync path")
        parts = rel.split("/")
        if any(part in ("", ".", "..") for part in parts):
            raise SyncConfigError("Invalid sync path")
        return rel

    def finalize_upload(self, scope, rel, tmp_path, size, mtime_ns):
        """Verify and atomically install a file uploaded by a peer."""
        rel = self._safe_rel(rel)
        root = self._scope_root(scope)
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and (dest.is_symlink() or not dest.is_file()):
            raise SyncConfigError("Refusing to overwrite a non-file at " + rel)
        try:
            actual = os.path.getsize(tmp_path)
        except OSError as exc:
            raise SyncConfigError("Upload temp file missing: %s" % exc) from exc
        if actual != int(size) or int(size) > self.config["max_file_bytes"]:
            raise SyncConfigError("Upload size mismatch (%d of %d)" % (actual, size))
        try:
            os.chmod(tmp_path, 0o644)  # mkstemp defaults to 0600; portal files should be world-readable
        except OSError:
            pass
        try:
            if mtime_ns:
                os.utime(tmp_path, ns=(0, int(mtime_ns)))
            os.replace(tmp_path, dest)
        except OSError as exc:
            raise SyncConfigError("Cannot install uploaded file: %s" % exc) from exc

    def round_peer(self, peer_id):
        """One full sync round with a peer: manifests, tombstones, transfers."""
        peer = self.peers.get(peer_id)
        if peer is None:
            raise SyncConfigError("Unknown peer")
        for scope in self.scopes:
            self._record_deletions(scope, self._scan(scope))
            raw = self._fetch(peer_id, SYNC_PREFIX + "manifest?scope=" + scope)
            peer_payload = json.loads(raw.decode("utf-8"))
            peer_manifest = peer_payload.get("files", {})
            # Older peers do not send a directory list; treat it as empty.
            peer_dirs = [str(d) for d in peer_payload.get("dirs", [])]
            peer_tombstones = json.loads(self._fetch(peer_id, SYNC_PREFIX + "tombstones?scope=" + scope).decode("utf-8"))
            peer["manifest"] = peer_manifest
            peer["dirs"] = peer_dirs
            peer["tombstones"] = {str(k): int(v) for k, v in peer_tombstones.items()}
            local_manifest = self.local[scope]
            my_tombstones = self.tombstones[scope]
            # Empty folders: create any directory the peer has that we lack.
            # Creation only — never delete a local directory the peer's list
            # lacks, so a folder born on one node can never race a delete on
            # the other and vanish under the user.
            root = self._scope_root(scope)
            local_dirs = set(self.local_dirs[scope])
            for rel in peer_dirs:
                try:
                    rel = self._safe_rel(rel)
                except SyncConfigError:
                    continue
                if rel in local_dirs:
                    continue
                try:
                    (root / rel).mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    self.last_error = "mkdir %s: %s" % (rel, exc)
            downloads, uploads, deletes = [], [], []
            for rel, meta in peer_manifest.items():
                try:
                    rel = self._safe_rel(rel)
                except SyncConfigError:
                    continue
                size, mtime_ns = meta
                mine = local_manifest.get(rel)
                if mine is None or mine[0] != size or mine[1] != mtime_ns:
                    downloads.append((rel, int(size), int(mtime_ns)))
                if my_tombstones.get(rel, 0) >= int(mtime_ns):
                    deletes.append((rel, "mine"))
            for rel, ts in peer["tombstones"].items():
                if rel in local_manifest and ts >= local_manifest[rel][1]:
                    deletes.append((rel, "peer"))
            # apply deletes
            deleted = set()
            for rel, who in deletes:
                deleted.add(rel)
                target = self._scope_root(scope) / rel
                try:
                    target.unlink()
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    self.last_error = "delete %s: %s" % (rel, exc)
                local_manifest.pop(rel, None)
            # a tombstone always beats a stale peer copy: never re-download it
            downloads = [item for item in downloads if item[0] not in deleted]
            downloads_rels = {item[0] for item in downloads}
            for rel, meta in local_manifest.items():
                if rel in downloads_rels:
                    continue
                if rel not in peer_manifest or peer_manifest[rel] != meta:
                    uploads.append(rel)
            # transfers (parallel, bounded)
            with ThreadPoolExecutor(max_workers=self.config["workers"]) as pool:
                futures = []
                for rel, size, mtime_ns in downloads:
                    futures.append(pool.submit(self._download_one, peer_id, scope, rel, size, mtime_ns))
                for rel in uploads:
                    futures.append(pool.submit(self._upload_one, peer_id, scope, rel))
                for future in futures:
                    future.result()
            # exchange tombstones
            body = json.dumps({"scope": scope, "tombstones": my_tombstones}).encode("utf-8")
            try:
                self._fetch(peer_id, SYNC_PREFIX + "tombstones", body, method="POST")
            except SyncConfigError:
                pass
            self.local[scope] = self._scan(scope)
            self.local_dirs[scope] = self._scan_dirs(scope)
        self._save_state()
        peer["last_contact"] = self.clock()
        peer["failures"] = 0
        self.last_error = ""

    def _download_one(self, peer_id, scope, rel, size, mtime_ns):
        root = self._scope_root(scope)
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and (dest.is_symlink() or not dest.is_file()):
            raise SyncConfigError("Refusing to overwrite a non-file at " + rel)
        tmp = dest.with_name(dest.name + ".filed-sync-dl")
        try:
            with open(tmp, "wb") as handle:
                self._fetch_stream(peer_id, SYNC_PREFIX + scope + "/" + quote(rel), handle, size)
            if mtime_ns:
                os.utime(tmp, ns=(0, int(mtime_ns)))
            os.replace(tmp, dest)
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

    def _upload_one(self, peer_id, scope, rel):
        root = self._scope_root(scope)
        src = root / rel
        try:
            info = src.lstat()
        except OSError:
            return
        if not src.is_file() or info.st_size > self.config["max_file_bytes"]:
            return
        path = SYNC_PREFIX + scope + "/" + quote(rel)
        headers = self._headers("POST", path, digest=self._file_digest(src))
        headers["X-Filed-Sync-Size"] = str(info.st_size)
        headers["X-Filed-Sync-Mtime"] = str(info.st_mtime_ns)
        self._post_stream(peer_id, path, headers, src)

    def _post_stream(self, peer_id, path, headers, src):
        """POST a file's bytes with a declared length, streamed off disk."""
        parsed = urlsplit(self.peers[peer_id]["url"])
        factory = http.client.HTTPSConnection if parsed.scheme == "https" else http.client.HTTPConnection
        conn = factory(parsed.netloc, timeout=1800)
        try:
            conn.putrequest("POST", path, skip_accept_encoding=True)
            for key, value in headers.items():
                conn.putheader(key, value)
            conn.putheader("Content-Length", str(os.path.getsize(src)))
            conn.endheaders()
            with open(src, "rb") as handle:
                while True:
                    chunk = handle.read(1024 * 1024)
                    if not chunk:
                        break
                    conn.send(chunk)
            response = conn.getresponse()
            response.read()
            if response.status != 200:
                raise SyncConfigError("Peer refused upload (HTTP %d)" % response.status)
        finally:
            conn.close()

    # -- chat handoff --------------------------------------------------------

    def _snapshot(self, dest):
        """Copy the live chat database with the sqlite backup API."""
        source = sqlite3.connect(str(self.chat_db), timeout=20)
        try:
            target = sqlite3.connect(str(dest), timeout=20)
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()

    def merge_snapshot(self, snapshot_path):
        """INSERT OR IGNORE a snapshot's rows into the live database.

        Missing rows are added; existing primary keys keep the live version,
        so neither side ever loses or overwrites history. Autoincrement
        sequences are bumped past merged rows so inserts cannot collide.
        """
        replica = sqlite3.connect(str(snapshot_path), timeout=20)
        live = sqlite3.connect(str(self.chat_db), timeout=20)
        added = 0
        try:
            live.execute("PRAGMA busy_timeout = 20000")
            names = {row[0] for row in live.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table in MERGE_TABLES:
                if table not in names:
                    continue
                cols = [row[1] for row in replica.execute("PRAGMA table_info(%s)" % table)]
                if not cols:
                    continue
                col_list = ", ".join('"%s"' % col for col in cols)
                rows = replica.execute('SELECT %s FROM "%s"' % (col_list, table)).fetchall()
                before = live.total_changes
                live.executemany('INSERT OR IGNORE INTO "%s" (%s) VALUES (%s)'
                                 % (table, col_list, ", ".join("?" * len(cols))), rows)
                added += live.total_changes - before
            if "sqlite_sequence" in names:
                for table, col in (("chat_messages", "message_id"),
                                   ("chat_notifications", "notification_id")):
                    if table in names:
                        top = live.execute('SELECT COALESCE(MAX("%s"), 0) FROM "%s"' % (col, table)).fetchone()[0]
                        live.execute("UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = ?", (top, table))
            live.commit()
        finally:
            replica.close()
            live.close()
        return added

    def chat_info(self):
        try:
            info = self.chat_db.stat()
        except OSError:
            return None
        return {"size": info.st_size, "mtime_ns": info.st_mtime_ns}

    def _chat_push_once(self):
        info = self.chat_info()
        if not info:
            return
        stamp = (info["size"], info["mtime_ns"])
        for peer_id, peer in self.peers.items():
            if peer.get("chat_stamp") == stamp:
                continue
            tmp = self.state_dir / ("chat-push-%s.sqlite3" % peer_id)
            self._snapshot(tmp)
            path = SYNC_PREFIX + "chat"
            headers = self._headers("POST", path, digest=self._file_digest(tmp))
            headers["X-Filed-Sync-Size"] = str(tmp.stat().st_size)
            try:
                self._post_stream(peer_id, path, headers, tmp)
                peer["chat_stamp"] = stamp
            finally:
                try:
                    tmp.unlink()
                except OSError:
                    pass

    def chat_pull(self, peer_id):
        """Fetch a peer's current chat snapshot and merge it. Returns rows added."""
        manifest = json.loads(self._fetch(peer_id, SYNC_PREFIX + "chat/manifest").decode("utf-8"))
        size = int(manifest["size"])
        if size > 512 * 1024 * 1024:
            raise SyncConfigError("Peer chat snapshot too large to merge")
        tmp = self.state_dir / ("chat-pull.sqlite3")
        try:
            with open(tmp, "wb") as handle:
                self._fetch_stream(peer_id, SYNC_PREFIX + "chat", handle, size)
            added = self.merge_snapshot(tmp)
            return added
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass

    def _chat_standby_once(self):
        pulled = False
        errors = []
        for peer_id in self.peers:
            try:
                self.chat_pull(peer_id)
                pulled = True
            except Exception as exc:  # noqa: BLE001 - silence is the promotion signal
                errors.append(str(exc))
        if pulled:
            self.demote()
            return
        now = self.clock()
        silent = all(peer["last_contact"] and now - peer["last_contact"] > self.config["promote_after"]
                     for peer in self.peers.values())
        if silent and errors:
            self.promote()
