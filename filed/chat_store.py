"""Append-only, file-backed chat transcript storage for Filed.

The transcript at <public-root>/chat/chat.txt is the canonical message log. Each
line is one compact JSON object so arbitrary message text, replies and attachments
remain lossless while the file is still human-readable in a text editor.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import stat
import tempfile
import threading
from collections import deque
from datetime import datetime
from pathlib import Path

_LOG_LOCK = threading.RLock()
_ID_RE = re.compile(r'"id"\s*:\s*(\d+)')
_OLD_ID_RE = re.compile(r"\[#(\d+)\]")


def initialize_chat_log(chat_folder: Path, existing_rows=()) -> Path:
    """Create /chat/chat.txt and migrate indexed messages once."""
    chat_folder = Path(chat_folder)
    if chat_folder.is_symlink():
        raise SystemExit("The public chat folder must not be a symbolic link")
    chat_folder.mkdir(mode=0o755, parents=True, exist_ok=True)
    log_path = chat_folder / "chat.txt"
    if log_path.is_symlink():
        raise SystemExit("The chat transcript must not be a symbolic link")
    if not log_path.exists():
        fd = os.open(str(log_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
        os.close(fd)
    marker = chat_folder / ".filed-chat-migrated"
    if not marker.exists():
        known = set()
        try:
            for line in log_path.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    record = json.loads(line)
                    known.add(int(record.get("id", 0)))
                except Exception:
                    match = _OLD_ID_RE.search(line)
                    if match:
                        known.add(int(match.group(1)))
        except OSError:
            pass
        for row in existing_rows:
            message_id = int(row["message_id"])
            if message_id not in known:
                append_chat_line(
                    log_path,
                    message_id,
                    row["sender_name"],
                    row["body"],
                    int(row["created_at"]),
                    row["attachment_name"] if "attachment_name" in row.keys() else None,
                    int(row["reply_to"]) if row["reply_to"] is not None else None,
                    row["file_id"],
                )
        tmp = marker.with_name(marker.name + "." + secrets.token_hex(5) + ".tmp")
        tmp.write_text("migration complete\n", encoding="utf-8")
        os.replace(tmp, marker)
    try:
        os.chmod(log_path, 0o644)
        os.chmod(marker, 0o600)
    except OSError:
        pass
    return log_path


def append_chat_line(path: Path, message_id: int, sender: str, body: str,
                     created_at: int, attachment_name: str | None = None,
                     reply_to: int | None = None, file_id: str | None = None) -> None:
    """Append one transcript entry, fsync it, and return only after it is durable."""
    timestamp = datetime.fromtimestamp(int(created_at)).astimezone().isoformat(timespec="seconds")
    record = {
        "id": int(message_id),
        "time": timestamp,
        "timestamp": int(created_at),
        "name": str(sender)[:32],
        "text": str(body or ""),
        "reply_to": int(reply_to) if reply_to is not None else None,
        "file_id": str(file_id) if file_id else None,
        "attachment_name": str(attachment_name)[:240] if attachment_name else None,
    }
    data = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8", "replace")
    path = Path(path)
    with _LOG_LOCK:
        fd = os.open(str(path), os.O_RDWR | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            # A user may turn an existing chat.txt into a transcript. Preserve
            # its contents and start the JSONL stream on a fresh line.
            end = os.lseek(fd, 0, os.SEEK_END)
            if end:
                os.lseek(fd, -1, os.SEEK_END)
                previous = os.read(fd, 1)
                if previous not in (b"\n", b"\r"):
                    os.write(fd, b"\n")
            view = memoryview(data)
            while view:
                written = os.write(fd, view)
                view = view[written:]
            os.fsync(fd)
        finally:
            os.close(fd)


def _parse_chat_line(raw):
    """Decode one JSONL record, returning None for old/plain-text lines."""
    try:
        item = json.loads(raw.decode("utf-8", "replace").strip())
        if not isinstance(item, dict):
            return None
        item_id = int(item.get("id", 0))
        if item_id <= 0:
            return None
        item["id"] = item_id
        item["timestamp"] = int(item.get("timestamp", 0))
        item["name"] = str(item.get("name", "Unknown"))[:32]
        item["text"] = str(item.get("text", ""))[:4000]
        return item
    except (ValueError, TypeError, json.JSONDecodeError):
        return None


def read_chat_log_window(path: Path, cursor=None, limit: int = 75):
    """Read a bounded initial tail or the next append-only page.

    The returned inode-and-byte-offset cursor lets polling continue at the previous
    file position and detects atomic rewrites such as message deletion. This avoids
    rereading large transcripts on every refresh. The initial page reads
    at most a 2 MiB tail (enough for hundreds of maximum-size messages).
    """
    path = Path(path)
    limit = max(1, min(int(limit), 200))
    try:
        file_stat = path.stat()
        size = file_stat.st_size
        inode = int(getattr(file_stat, "st_ino", 0) or 0)
        with path.open("rb") as stream:
            if cursor is not None:
                cursor_text = str(cursor)
                expected_inode = None
                try:
                    if ":" in cursor_text:
                        expected_text, offset_text = cursor_text.split(":", 1)
                        expected_inode = int(expected_text)
                        offset = max(0, int(offset_text))
                    else:
                        offset = max(0, int(cursor_text))  # compatibility with older clients
                except (TypeError, ValueError):
                    offset = 0
                if offset > size or (expected_inode is not None and expected_inode != inode):
                    # Atomic transcript replacement (for example message deletion) invalidates
                    # old byte offsets. Reload a fresh tail rather than skipping messages.
                    cursor = None
                else:
                    stream.seek(offset)
            if cursor is not None:
                records = []
                next_offset = offset
                while len(records) < limit:
                    line_start = stream.tell()
                    line = stream.readline()
                    if not line:
                        break
                    if not line.endswith(b"\n"):
                        # A writer may still be appending this record. Re-read
                        # it on the next poll once its newline has landed.
                        stream.seek(line_start)
                        break
                    next_offset = stream.tell()
                    item = _parse_chat_line(line)
                    if item:
                        records.append(item)
                return records, "%d:%d" % (inode, next_offset), next_offset < size, False

            tail_size = min(size, 2 * 1024 * 1024)
            start = size - tail_size
            stream.seek(start)
            raw = stream.read(tail_size)
            if start:
                first_newline = raw.find(b"\n")
                if first_newline < 0:
                    complete_raw = b""
                    complete_end = start
                else:
                    raw = raw[first_newline + 1:]
                    start += first_newline + 1
                    complete_end = start + (raw.rfind(b"\n") + 1 if b"\n" in raw else 0)
            else:
                complete_end = raw.rfind(b"\n") + 1 if b"\n" in raw else 0
            if start == 0:
                complete_raw = raw[:complete_end]
            else:
                complete_raw = raw[:max(0, complete_end - start)]
            records = []
            for line in complete_raw.splitlines():
                item = _parse_chat_line(line)
                if item:
                    records.append(item)
            records.sort(key=lambda item: item["id"])
            has_older = start > 0 or len(records) > limit
            return records[-limit:], "%d:%d" % (inode, complete_end), False, has_older
    except FileNotFoundError:
        return [], "0:0", False, False


def read_chat_log_before(path: Path, before_id: int, limit: int = 75):
    """Read the previous page by scanning backward in bounded byte chunks."""
    path = Path(path)
    before_id = max(0, int(before_id))
    limit = max(1, min(int(limit), 200))
    newest_first = []
    chunk_size = 64 * 1024
    carry = b""
    first_chunk = True
    try:
        size = path.stat().st_size
        end = size
        with path.open("rb") as stream:
            while end > 0 and len(newest_first) <= limit:
                start = max(0, end - chunk_size)
                stream.seek(start)
                data = stream.read(end - start) + carry
                parts = data.split(b"\n")

                # If the file is still being appended, ignore its unfinished
                # final record. It will be visible once the newline is written.
                if first_chunk:
                    if parts and parts[-1]:
                        parts.pop()
                    first_chunk = False

                if start:
                    complete_lines = parts[1:]
                    carry = parts[0]
                else:
                    complete_lines = parts
                    carry = b""

                for line in reversed(complete_lines):
                    item = _parse_chat_line(line)
                    if item and item["id"] < before_id:
                        newest_first.append(item)
                        if len(newest_first) > limit:
                            break
                end = start
    except FileNotFoundError:
        return [], False

    has_older = len(newest_first) > limit
    return list(reversed(newest_first[:limit])), has_older


def read_chat_log(path: Path):
    """Read valid JSONL transcript entries in id order (legacy/full export)."""
    records = []
    try:
        with Path(path).open("rb") as stream:
            for line in stream:
                item = _parse_chat_line(line)
                if item:
                    records.append(item)
    except FileNotFoundError:
        return []
    records.sort(key=lambda item: item["id"])
    return records


def ensure_chat_log_rows(path: Path, existing_rows=()) -> int:
    """Backfill missing indexed messages into one ChatFile's own transcript.

    Message IDs are global in SQLite, so an ID already present in this log is
    enough to make this operation idempotent. This repairs per-ChatFile logs
    after older releases mixed message paths.
    """
    path = Path(path)
    if path.is_symlink():
        raise ValueError("A chat transcript must not be a symbolic link")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if not path.exists():
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
    known = {item["id"] for item in read_chat_log(path)}
    added = 0
    for row in existing_rows:
        message_id = int(row["message_id"])
        if message_id in known:
            continue
        append_chat_line(
            path, message_id, row["sender_name"], row["body"], int(row["created_at"]),
            row["attachment_name"] if "attachment_name" in row.keys() else None,
            int(row["reply_to"]) if row["reply_to"] is not None else None,
            row["file_id"],
        )
        known.add(message_id)
        added += 1
    return added


def filter_chat_log_paths(path: Path, message_paths, allowed_chat_path="chat/chat.txt") -> int:
    """Remove known foreign-ChatFile rows from a transcript using an atomic rewrite.

    Rows with no database index entry are preserved for compatibility with old
    hand-written transcript content. Known messages are retained only in the log
    matching their canonical chat_path.
    """
    path = Path(path)
    allowed = str(allowed_chat_path or "chat/chat.txt").replace("\\", "/").strip("/") or "chat/chat.txt"
    if path.is_symlink() or not path.is_file():
        return 0
    normalized_paths = {
        int(message_id): str(chat_path or "chat/chat.txt").replace("\\", "/").strip("/") or "chat/chat.txt"
        for message_id, chat_path in dict(message_paths or {}).items()
    }
    removed = 0
    with _LOG_LOCK:
        original_mode = stat.S_IMODE(path.stat().st_mode)
        fd, temporary_name = tempfile.mkstemp(prefix=".chat-path-filter-", suffix=".tmp", dir=str(path.parent))
        try:
            with os.fdopen(fd, "wb") as output, path.open("rb") as source:
                for line in source:
                    item = _parse_chat_line(line)
                    owner_path = normalized_paths.get(int(item["id"])) if item else None
                    if owner_path is not None and owner_path != allowed:
                        removed += 1
                        continue
                    output.write(line)
                output.flush()
                os.fsync(output.fileno())
                os.fchmod(output.fileno(), original_mode)
            if removed:
                os.replace(temporary_name, path)
                try:
                    directory_fd = os.open(str(path.parent), os.O_RDONLY)
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                except OSError:
                    pass
            else:
                os.unlink(temporary_name)
            return removed
        except Exception:
            try:
                os.unlink(temporary_name)
            except OSError:
                pass
            raise


def update_chat_line(path: Path, message_id: int, body: str, edited_at: int) -> bool:
    """Update one message body and edit timestamp with an atomic transcript rewrite.

    Message IDs, original timestamps, replies and attachment references remain
    unchanged. Replacing the transcript inode also invalidates clients' byte
    cursors, so their next poll reloads a fresh bounded tail.
    """
    path = Path(path)
    message_id = int(message_id)
    with _LOG_LOCK:
        if not path.is_file() or path.is_symlink():
            return False
        try:
            original_mode = stat.S_IMODE(path.stat().st_mode)
            updated = False
            fd, temporary_name = tempfile.mkstemp(prefix=".chat-edit-", suffix=".tmp", dir=str(path.parent))
            try:
                with os.fdopen(fd, "wb") as output, path.open("rb") as source:
                    for line in source:
                        item = _parse_chat_line(line)
                        if item and item["id"] == message_id:
                            if updated:
                                # A transcript should never contain duplicate IDs.
                                raise ValueError("Message ID appears more than once in the transcript")
                            item["text"] = str(body)
                            item["edited_at"] = int(edited_at)
                            output.write((json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8", "replace"))
                            updated = True
                        else:
                            output.write(line)
                    output.flush()
                    os.fsync(output.fileno())
                    os.fchmod(output.fileno(), original_mode)
                if not updated:
                    os.unlink(temporary_name)
                    return False
                os.replace(temporary_name, path)
                try:
                    directory_fd = os.open(str(path.parent), os.O_RDONLY)
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                except OSError:
                    pass
                return True
            except Exception:
                try:
                    os.unlink(temporary_name)
                except OSError:
                    pass
                raise
        except FileNotFoundError:
            return False


def remove_chat_line(path: Path, message_id: int) -> bool:
    """Remove one message from a transcript with an atomic same-directory rewrite.

    Message IDs are never reused; deleting a line therefore leaves a harmless gap.
    The lock serializes this rewrite against appends from this process.
    """
    path = Path(path)
    message_id = int(message_id)
    with _LOG_LOCK:
        if not path.is_file() or path.is_symlink():
            return False
        try:
            original_mode = stat.S_IMODE(path.stat().st_mode)
            removed = False
            fd, temporary_name = tempfile.mkstemp(prefix=".chat-delete-", suffix=".tmp", dir=str(path.parent))
            try:
                with os.fdopen(fd, "wb") as output, path.open("rb") as source:
                    for line in source:
                        item = _parse_chat_line(line)
                        if item and item["id"] == message_id:
                            removed = True
                            continue
                        output.write(line)
                    output.flush()
                    os.fsync(output.fileno())
                    os.fchmod(output.fileno(), original_mode)
                if not removed:
                    os.unlink(temporary_name)
                    return False
                os.replace(temporary_name, path)
                try:
                    directory_fd = os.open(str(path.parent), os.O_RDONLY)
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                except OSError:
                    pass
                return True
            except Exception:
                try:
                    os.unlink(temporary_name)
                except OSError:
                    pass
                raise
        except FileNotFoundError:
            return False
