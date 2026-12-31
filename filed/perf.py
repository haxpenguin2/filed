"""Speed helpers: compression, validators and cached static assets (standard library only)."""
import gzip
import hashlib
import os
import re
import threading
import time
import zlib
from email.utils import formatdate, parsedate_to_datetime

COMPRESSIBLE_PREFIXES = ("text/",)
COMPRESSIBLE_TYPES = {
    "application/javascript", "application/json", "application/xml", "application/xhtml+xml",
    "image/svg+xml", "application/x-javascript",
}
MIN_COMPRESS_BYTES = 512
MAX_FILE_COMPRESS_BYTES = 4 * 1024 * 1024
DYNAMIC_LEVEL = 4      # fast enough to do on every page view
STATIC_LEVEL = 9       # done once per asset version and cached

ASSET_REF = re.compile(r'((?:href|src)=")(/assets/[A-Za-z0-9._-]+\.(?:css|js|json))(")')


def is_compressible(content_type):
    base = str(content_type or "").split(";", 1)[0].strip().lower()
    return base in COMPRESSIBLE_TYPES or base.startswith(COMPRESSIBLE_PREFIXES)


def accepts_gzip(header_value):
    value = str(header_value or "").lower()
    for part in value.split(","):
        name, _, params = part.strip().partition(";")
        if name.strip() in ("gzip", "x-gzip"):
            quality = re.search(r"q=([0-9.]+)", params)
            try:
                return float(quality.group(1)) > 0 if quality else True
            except ValueError:
                return True
    return False


def gzip_bytes(data, level=DYNAMIC_LEVEL):
    # mtime=0 keeps the output deterministic (stable ETags, better caching downstream).
    compressor = zlib.compressobj(level, zlib.DEFLATED, 31)
    return compressor.compress(data) + compressor.flush()


def version_assets(html_text, version):
    """Add ?v=<version> to /assets/ references so browsers may cache them for a year."""
    suffix = "?v=" + version
    return ASSET_REF.sub(lambda m: m.group(1) + m.group(2) + suffix + m.group(3), html_text)


def make_etag(*parts):
    digest = hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:20]
    return '"%s"' % digest


def etag_matches(if_none_match, etag):
    if not if_none_match:
        return False
    if if_none_match.strip() == "*":
        return True
    candidates = [c.strip() for c in if_none_match.split(",")]
    bare = etag.lstrip("W/")
    return any(c.lstrip("W/") == bare for c in candidates)


def not_modified_since(header_value, mtime):
    if not header_value:
        return False
    try:
        since = parsedate_to_datetime(header_value).timestamp()
    except (TypeError, ValueError, IndexError, OverflowError):
        return False
    return int(mtime) <= int(since)


def http_date(timestamp):
    return formatdate(timestamp, usegmt=True)


class AssetCache:
    """Reads each static asset once, keeps it (plus a gzip copy) until the file changes."""

    def __init__(self):
        self.lock = threading.Lock()
        self.items = {}

    def get(self, path):
        info = os.stat(path)
        key = str(path)
        with self.lock:
            cached = self.items.get(key)
            if cached and cached["mtime_ns"] == info.st_mtime_ns and cached["size"] == info.st_size:
                return cached
        with open(path, "rb") as handle:
            raw = handle.read()
        entry = {
            "mtime_ns": info.st_mtime_ns,
            "size": info.st_size,
            "mtime": info.st_mtime,
            "raw": raw,
            "gzip": None,
            "etag": make_etag(os.path.basename(key), info.st_size, info.st_mtime_ns),
        }
        with self.lock:
            self.items[key] = entry
        return entry

    def gzipped(self, entry):
        if entry["gzip"] is None:
            packed = gzip_bytes(entry["raw"], STATIC_LEVEL)
            entry["gzip"] = packed if len(packed) < len(entry["raw"]) else b""
        return entry["gzip"] or None


ASSETS = AssetCache()


class TTLCache:
    """Tiny thread-safe time-limited cache."""

    def __init__(self, ttl, limit=4096):
        self.ttl = ttl
        self.limit = limit
        self.lock = threading.Lock()
        self.items = {}

    def get(self, key, default=None):
        now = time.monotonic()
        with self.lock:
            hit = self.items.get(key)
            if hit and hit[0] > now:
                return hit[1]
            if hit:
                del self.items[key]
        return default

    def set(self, key, value):
        with self.lock:
            if len(self.items) >= self.limit:
                now = time.monotonic()
                self.items = {k: v for k, v in self.items.items() if v[0] > now}
                if len(self.items) >= self.limit:
                    self.items.clear()
            self.items[key] = (time.monotonic() + self.ttl, value)

    def clear(self):
        with self.lock:
            self.items.clear()
