"""File-backed WebRTC signaling, mute/unmute controls, and live MP4 recordings."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

_ID_RE = re.compile(r"^[A-Za-z0-9_-]{20,48}$")
_USER_RE = re.compile(r"^[0-9]{1,12}$")
_SIGNAL_RE = re.compile(r"^[0-9]{20}-[A-Za-z0-9_-]{12}\.json$")
_CLIENT_SIGNAL_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

# A member stays listed this long after their last heartbeat. Browsers throttle
# background tabs and servers/networks stall, so this is deliberately generous;
# media flows peer-to-peer and must not die because one heartbeat was late.
PRESENCE_LEASE_SECONDS = 90
PRESENCE_REAP_SECONDS = 240


def _atomic_json(path: Path, payload):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = path.with_name(path.name + "." + secrets.token_hex(5) + ".tmp")
    with tmp.open("w", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, separators=(",", ":"))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


class VoiceStore:
    def __init__(self, private_root: Path, public_root: Path, room_relative_path="chat/vc"):
        self.file_root = Path(public_root).resolve()
        self.room_relative_path = str(room_relative_path or "chat/vc").strip("/")
        self.public_root = self.file_root.joinpath(*self.room_relative_path.split("/"))
        base_private = Path(private_root) / "voice"
        if self.room_relative_path == "chat/vc":
            # Keep the original room's state paths unchanged for existing users.
            self.private_root = base_private
        else:
            room_key = hashlib.sha256(self.room_relative_path.encode("utf-8")).hexdigest()[:32]
            self.private_root = base_private / "rooms" / room_key
        self.presence_root = self.private_root / "presence"
        self.signals_root = self.private_root / "signals"
        self.signal_dedupe_root = self.private_root / "signal-dedupe"
        self.meta_root = self.private_root / "recordings"
        self._last_signal_dedupe_cleanup = 0
        self._last_refresh = {}
        self.users_root = self.public_root / "users"
        self._lock = threading.RLock()
        self._recordings = {}
        self._by_user = {}
        self.ffmpeg = shutil.which("ffmpeg")

    def initialize(self):
        for path in (self.private_root, self.presence_root, self.signals_root,
                     self.signal_dedupe_root, self.meta_root):
            if path.is_symlink():
                raise SystemExit("Private voice storage must not contain symbolic links")
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
            os.chmod(path, 0o700)
        if self.public_root.is_symlink() or self.users_root.is_symlink():
            raise SystemExit("Public voice folders must not be symbolic links")
        self.users_root.mkdir(mode=0o755, parents=True, exist_ok=True)
        (self.public_root / "recordings").mkdir(mode=0o755, parents=True, exist_ok=True)

    def _user_dir(self, user_id):
        user_id = str(user_id)
        if not _USER_RE.fullmatch(user_id):
            raise ValueError("Invalid voice user")
        folder = self.users_root / user_id
        if folder.is_symlink():
            raise ValueError("Voice user folder may not be a symbolic link")
        folder.mkdir(mode=0o755, exist_ok=True)
        return folder

    def set_mute(self, user_id, muted):
        """Write persistent mute state plus two file-backed action controls.

        Both `mute` and `unmute` remain present as clickable command files; the
        actual state is kept separately in the hidden `.state.json` file.
        """
        folder = self._user_dir(user_id)
        state_file = folder / ".state.json"
        if state_file.is_symlink():
            raise ValueError("Voice state file may not be a symbolic link")
        for action in ("mute", "unmute"):
            action_file = folder / action
            if action_file.is_symlink():
                raise ValueError("Voice control file may not be a symbolic link")
            if not action_file.exists():
                action_file.write_text("Filed voice action: %s\n" % action, encoding="ascii")
            try:
                os.chmod(action_file, 0o644)
            except OSError:
                pass
        _atomic_json(state_file, {"muted": bool(muted), "updated": int(time.time())})
        return bool(muted)

    def is_muted(self, user_id):
        folder = self._user_dir(user_id)
        state_file = folder / ".state.json"
        try:
            state = json.loads(state_file.read_text(encoding="utf-8"))
            return bool(state.get("muted", False))
        except (OSError, ValueError, TypeError):
            # Compatibility with installations created before state.json existed.
            return (folder / "mute").is_file()

    def touch(self, user_id, username, sharing=None):
        """Create or renew a member's presence (used when joining)."""
        uid = str(int(user_id))
        muted = self.is_muted(uid)
        path = self.presence_root / (uid + ".json")
        with self._lock:
            previous = {}
            try:
                previous = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                pass
            payload = {
                "user_id": int(uid), "username": str(username)[:32],
                "last_seen": int(time.time()), "muted": muted,
                "sharing": bool(previous.get("sharing", False) if sharing is None else sharing),
            }
            _atomic_json(path, payload)
            self._last_refresh[int(uid)] = time.monotonic()
        return payload

    def refresh(self, user_id, username=None, sharing=None, min_interval=0):
        """Renew presence only for someone who is currently in the room.

        Heartbeats, mute changes and file actions must never resurrect a member
        who has already left (a late request would otherwise leave a ghost that
        peers keep trying to connect to). Returns None when the user is absent.
        """
        uid = int(user_id)
        path = self.presence_root / (str(uid) + ".json")
        with self._lock:
            if min_interval and time.monotonic() - self._last_refresh.get(uid, 0) < min_interval:
                return {"user_id": uid, "throttled": True} if path.exists() else None
            try:
                previous = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                return None
            payload = {
                "user_id": uid,
                "username": str(username if username is not None else previous.get("username", ""))[:32],
                "last_seen": int(time.time()), "muted": self.is_muted(uid),
                "sharing": bool(previous.get("sharing", False) if sharing is None else sharing),
            }
            _atomic_json(path, payload)
            self._last_refresh[uid] = time.monotonic()
            return payload

    def is_present(self, user_id):
        path = self.presence_root / (str(int(user_id)) + ".json")
        try:
            info = json.loads(path.read_text(encoding="utf-8"))
            return int(time.time()) - int(info.get("last_seen", 0)) <= PRESENCE_LEASE_SECONDS
        except (OSError, ValueError, TypeError):
            return False

    def leave(self, user_id):
        uid = int(user_id)
        path = self.presence_root / (str(uid) + ".json")
        with self._lock:
            self._last_refresh.pop(uid, None)
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    def online(self):
        now = int(time.time())
        people = []
        for path in self.presence_root.glob("*.json"):
            try:
                info = json.loads(path.read_text(encoding="utf-8"))
                # Browser background throttling and short network outages can
                # pause heartbeats. Keep a voice member visible long enough for
                # a tab to wake and refresh its lease, but still reap dead tabs.
                age = now - int(info.get("last_seen", 0))
                if age <= PRESENCE_LEASE_SECONDS:
                    people.append(info)
                elif age > PRESENCE_REAP_SECONDS:
                    path.unlink(missing_ok=True)
            except Exception:
                continue
        people.sort(key=lambda p: str(p.get("username", "")).casefold())
        return people

    def send_signal(self, sender_id, sender_name, recipient_id, kind, data, client_id=None):
        sender_id, recipient_id = int(sender_id), int(recipient_id)
        if sender_id == recipient_id or recipient_id <= 0:
            raise ValueError("Invalid voice recipient")
        if kind not in ("description", "candidate", "hangup"):
            raise ValueError("Invalid WebRTC signal")
        if client_id is not None:
            client_id = str(client_id)
            if not _CLIENT_SIGNAL_RE.fullmatch(client_id):
                raise ValueError("Invalid voice signal request ID")
        encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
        if len(encoded.encode("utf-8")) > 256 * 1024:
            raise ValueError("Voice signal is too large")
        inbox = self.signals_root / str(recipient_id)
        if inbox.is_symlink():
            raise ValueError("Voice signal inbox may not be a symbolic link")
        inbox.mkdir(mode=0o700, parents=True, exist_ok=True)
        now = int(time.time())
        dedupe_path = None
        with self._lock:
            if client_id:
                dedupe_key = hashlib.sha256((str(sender_id) + ":" + str(recipient_id) + ":" + client_id).encode("utf-8")).hexdigest()
                dedupe_path = self.signal_dedupe_root / (dedupe_key + ".json")
                if dedupe_path.is_symlink():
                    dedupe_path.unlink(missing_ok=True)
                if dedupe_path.is_file():
                    try:
                        previous = json.loads(dedupe_path.read_text(encoding="utf-8"))
                        if (int(previous.get("created", 0)) >= now - 600 and
                                int(previous.get("sender_id", 0)) == sender_id and
                                int(previous.get("recipient_id", 0)) == recipient_id and
                                previous.get("client_id") == client_id):
                            return str(previous.get("id", ""))
                    except Exception:
                        pass
                    dedupe_path.unlink(missing_ok=True)
                if now - self._last_signal_dedupe_cleanup > 60:
                    for old_path in self.signal_dedupe_root.glob("*.json"):
                        try:
                            if old_path.is_symlink():
                                old_path.unlink(missing_ok=True)
                                continue
                            old_record = json.loads(old_path.read_text(encoding="utf-8"))
                            if now - int(old_record.get("created", 0)) > 600:
                                old_path.unlink(missing_ok=True)
                        except Exception:
                            old_path.unlink(missing_ok=True)
                    self._last_signal_dedupe_cleanup = now
            existing = sorted(inbox.glob("*.json"), key=lambda p: p.name)
            active = []
            for path in existing:
                try:
                    if path.is_symlink():
                        path.unlink(missing_ok=True)
                        continue
                    payload = json.loads(path.read_text(encoding="utf-8"))
                    created = int(payload.get("created", 0))
                    if now - created > 180:
                        path.unlink(missing_ok=True)
                        continue
                    if client_id and int(payload.get("from", 0)) == sender_id and payload.get("client_id") == client_id:
                        return str(payload.get("id", path.stem))
                    active.append(path)
                except Exception:
                    path.unlink(missing_ok=True)
            if len(active) >= 500:
                raise ValueError("That voice inbox is full; reconnect and try again")
            # Timestamped names preserve delivery order. client_id makes POST
            # retries idempotent if the server accepted a signal but the HTTP
            # response was lost before the sender received it.
            signal_id = "%020d-%s" % (time.time_ns(), secrets.token_hex(6))
            payload = {"id": signal_id, "from": sender_id, "name": str(sender_name)[:32],
                       "kind": kind, "data": data, "created": now}
            if client_id:
                payload["client_id"] = client_id
            _atomic_json(inbox / (signal_id + ".json"), payload)
            if dedupe_path is not None:
                _atomic_json(dedupe_path, {"id": signal_id, "created": now,
                                           "sender_id": sender_id, "recipient_id": recipient_id,
                                           "client_id": client_id})
            return signal_id

    def pop_signals(self, user_id):
        """Read pending signals without deleting them; clients ACK after processing."""
        inbox = self.signals_root / str(int(user_id))
        if inbox.is_symlink() or not inbox.exists():
            return []
        now = int(time.time())
        results = []
        for path in sorted(inbox.glob("*.json"), key=lambda p: p.name)[:100]:
            try:
                if path.is_symlink():
                    path.unlink(missing_ok=True)
                    continue
                payload = json.loads(path.read_text(encoding="utf-8"))
                if now - int(payload.get("created", 0)) > 180:
                    path.unlink(missing_ok=True)
                    continue
                if _SIGNAL_RE.fullmatch(path.name):
                    results.append(payload)
            except Exception:
                path.unlink(missing_ok=True)
        return results

    def ack_signals(self, user_id, signal_ids):
        """Delete only signals the connected client confirms it processed."""
        inbox = self.signals_root / str(int(user_id))
        if inbox.is_symlink() or not inbox.exists():
            return 0
        if not isinstance(signal_ids, (list, tuple)) or len(signal_ids) > 100:
            raise ValueError("Invalid voice signal acknowledgement")
        removed = 0
        for signal_id in signal_ids:
            if not isinstance(signal_id, str) or not _SIGNAL_RE.fullmatch(signal_id + ".json"):
                continue
            target = inbox / (signal_id + ".json")
            try:
                if target.is_symlink():
                    target.unlink(missing_ok=True)
                elif target.is_file():
                    target.unlink()
                    removed += 1
            except OSError:
                continue
        return removed

    def start_recording(self, user_id, username):
        if not self.ffmpeg:
            raise ValueError("FFmpeg is required for live MP4 screen recording")
        uid = int(user_id)
        with self._lock:
            old_id = self._by_user.get(uid)
        if old_id:
            self.stop_recording(uid, old_id)
        folder = self._user_dir(uid)
        target = folder / "screenshare.mp4"
        if target.is_symlink():
            raise ValueError("Recording target may not be a symbolic link")
        if target.exists():
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            archive = folder / ("screenshare-" + stamp + ".mp4")
            suffix = 1
            while archive.exists():
                archive = folder / ("screenshare-" + stamp + "-" + str(suffix) + ".mp4")
                suffix += 1
            os.replace(target, archive)
        recording_id = secrets.token_urlsafe(18)
        log_path = self.meta_root / (recording_id + ".log")
        log_stream = log_path.open("wb")
        command = [
            self.ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin",
            "-fflags", "+genpts", "-f", "webm", "-i", "pipe:0",
            "-map", "0:v:0", "-map", "0:a?",
            "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
            "-pix_fmt", "yuv420p", "-g", "30", "-keyint_min", "30", "-sc_threshold", "0",
            "-c:a", "aac", "-b:a", "96k",
            "-movflags", "+empty_moov+default_base_moof+frag_keyframe",
            "-frag_duration", "500000", "-flush_packets", "1", "-f", "mp4", str(target),
        ]
        try:
            proc = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                    stderr=log_stream, bufsize=0)
        except Exception:
            log_stream.close()
            raise
        state = {"id": recording_id, "user_id": uid, "username": str(username)[:32],
                 "path": target, "proc": proc, "log": log_stream, "finished": False,
                 "condition": threading.Condition(), "started": int(time.time()),
                 "error": ""}
        meta = {"id": recording_id, "user_id": uid, "username": str(username)[:32],
                "relative_path": target.relative_to(self.file_root).as_posix(),
                "started": state["started"], "active": True}
        _atomic_json(self.meta_root / (recording_id + ".json"), meta)
        with self._lock:
            self._recordings[recording_id] = state
            self._by_user[uid] = recording_id
        return {"id": recording_id, "relative_path": meta["relative_path"], "url": "/vc/recording/" + recording_id}

    def write_recording_chunk(self, user_id, recording_id, data):
        if not _ID_RE.fullmatch(recording_id or ""):
            raise ValueError("Invalid recording")
        with self._lock:
            state = self._recordings.get(recording_id)
        if not state or state["user_id"] != int(user_id) or state["finished"]:
            raise ValueError("Screen recording is no longer active")
        if not data:
            return
        try:
            with state["condition"]:
                if state["proc"].poll() is not None:
                    raise ValueError("FFmpeg stopped recording. Check that libx264 is installed")
                state["proc"].stdin.write(data)
                state["proc"].stdin.flush()
                state["condition"].notify_all()
        except (BrokenPipeError, OSError) as exc:
            raise ValueError("Unable to write the live MP4 recording") from exc

    def stop_recording(self, user_id, recording_id):
        if not _ID_RE.fullmatch(recording_id or ""):
            raise ValueError("Invalid recording")
        with self._lock:
            state = self._recordings.get(recording_id)
        if not state or state["user_id"] != int(user_id):
            raise ValueError("Recording not found")
        if not state["finished"]:
            try:
                state["proc"].stdin.close()
                return_code = state["proc"].wait(timeout=60)
                if return_code:
                    try:
                        state["error"] = state["log"].name
                    except Exception:
                        state["error"] = "FFmpeg failed"
            except Exception as exc:
                state["error"] = str(exc)
                try:
                    state["proc"].terminate()
                except Exception:
                    pass
            state["finished"] = True
            try:
                state["log"].close()
            except Exception:
                pass
            with state["condition"]:
                state["condition"].notify_all()
            with self._lock:
                if self._by_user.get(int(user_id)) == recording_id:
                    self._by_user.pop(int(user_id), None)
            meta_path = self.meta_root / (recording_id + ".json")
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                meta["active"] = False
                meta["finished"] = int(time.time())
                meta["error"] = bool(state["error"])
                _atomic_json(meta_path, meta)
            except Exception:
                pass
        if not state["path"].is_file() or state["path"].stat().st_size < 1024:
            raise ValueError("The recording did not produce a playable MP4. Check FFmpeg and the browser's WebM support")
        return {"id": recording_id, "url": "/vc/recording/" + recording_id,
                "path": state["path"], "error": state["error"]}

    def active_recording_for_file(self, path):
        try:
            wanted = Path(path).resolve(strict=True)
        except OSError:
            return None
        with self._lock:
            states = list(self._recordings.values())
        for state in states:
            try:
                if not state.get("finished") and Path(state["path"]).resolve(strict=True) == wanted:
                    return state
            except OSError:
                continue
        return None

    def recording(self, recording_id):
        if not _ID_RE.fullmatch(recording_id or ""):
            return None
        with self._lock:
            state = self._recordings.get(recording_id)
        if state:
            return state
        meta_path = self.meta_root / (recording_id + ".json")
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            relative = str(meta.get("relative_path", ""))
            target = (self.file_root / relative).resolve(strict=True)
            target.relative_to(self.file_root)
            if target.is_symlink() or not target.is_file():
                return None
            return {"id": recording_id, "user_id": int(meta["user_id"]), "username": meta.get("username", ""),
                    "path": target, "finished": True, "error": ""}
        except Exception:
            return None
