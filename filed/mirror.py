"""RAID 1 style replication of Filed's data across several drives (standard library only).

Configure with ``FILED_MIRRORS`` - one or more directories separated by ``:`` (os.pathsep)::

    FILED_ROOT=/mnt/nas/public
    FILED_MIRRORS=/home/servernas/filed

Each mirror directory receives a full replica::

    <mirror>/public     <- FILED_ROOT            (the shared files)
    <mirror>/chat       <- FILED_CHAT_ROOT       (chat db is copied with SQLite's online backup)
    <mirror>/tickets    <- FILED_TICKETS_ROOT
    <mirror>/site       <- FILED_SITE_ROOT
    <mirror>/manifest   <- activity log
    <mirror>/config     <- credentials.json / admin.json

How it behaves
* Writes land on the active drive first; changed paths are queued and copied to every
  mirror within about a second.  A full comparison sweep runs every
  ``FILED_MIRROR_INTERVAL`` seconds (default 120) to catch anything the queue missed.
* Each drive carries a ``.filed-mirror.json`` heartbeat.  At startup the drive with the
  newest heartbeat is the active one, so if the primary drive dies or is unmounted Filed keeps
  serving from a mirror, and when the old drive returns it is brought back up to date
  (never the other way round).
* Deletions propagate, but a sweep that would remove most of a replica is refused (a missing
  mount must never wipe the copies).
* Files are copied to a temporary name and renamed, so a replica never holds a half-written file.
"""
import json
import os
import queue
import shutil
import sqlite3
import sys
import threading
import time
import uuid
from pathlib import Path

STATE_NAME = ".filed-mirror.json"
TEMP_SUFFIX = ".filed-mirror-tmp"
DB_SUFFIXES = (".sqlite3", ".sqlite", ".db")
DB_SIDE_SUFFIXES = ("-wal", "-shm", "-journal")
SET_NAMES = ("public", "chat", "tickets", "site", "manifest")
# Sets whose live location is chosen at startup (the rest are restored only when missing).
SWITCHABLE = ("public", "chat", "tickets", "site")
MASS_DELETE_MIN = 100          # never refuse to delete fewer files than this
MASS_DELETE_FRACTION = 0.5     # refuse to delete more than this share of a replica
MTIME_TOLERANCE_NS = 2_000_000_000  # FAT/exFAT keep 2 second mtimes


def log(message):
    print("Filed mirror: %s" % message, file=sys.stderr, flush=True)


def parse_mirrors(text):
    found = []
    for part in str(text or "").split(os.pathsep):
        part = part.strip()
        if part and part.lower() not in ("off", "none", "0"):
            path = Path(os.path.expanduser(part))
            if path not in found:
                found.append(path)
    return found


def _read_epoch(state_path):
    try:
        with open(state_path, "r", encoding="utf-8") as handle:
            return float(json.load(handle).get("epoch", 0.0))
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _write_epoch(state_path, epoch):
    try:
        Path(state_path).parent.mkdir(parents=True, exist_ok=True)
        temporary = str(state_path) + TEMP_SUFFIX
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump({"epoch": epoch, "written_by": "filed"}, handle)
        os.replace(temporary, state_path)
    except OSError:
        pass


class Location:
    """One drive: the paths of every data set on it plus its heartbeat file."""

    def __init__(self, name, paths, state_path, config_dir=None):
        self.name = name
        self.paths = {key: Path(value) for key, value in paths.items()}
        self.state_path = Path(state_path)
        self.config_dir = Path(config_dir) if config_dir else None
        # Mirror directories are created on demand; the configured primary never is, so an
        # unmounted drive can't make Filed fill the system disk with a phantom copy.
        self.create_base = False

    def epoch(self):
        if not self.paths["public"].is_dir():
            return None
        return _read_epoch(self.state_path)

    def available(self):
        return self.paths["public"].is_dir()


def mirror_location(base):
    base = Path(base)
    location = Location(str(base), {key: base / key for key in SET_NAMES}, base / STATE_NAME, base / "config")
    location.create_base = True
    return location


def choose_active(locations):
    """Return the location holding the newest data (earliest listed wins ties)."""
    best = None
    best_epoch = None
    for location in locations:
        epoch = location.epoch()
        if epoch is None:
            if location.available() and best is None:
                best, best_epoch = location, 0.0
            continue
        if best_epoch is None or epoch > best_epoch:
            best, best_epoch = location, epoch
    return best or locations[0]


# ---------------------------------------------------------------------------
# Copy primitives
# ---------------------------------------------------------------------------

def _is_temp(name):
    return name.endswith(TEMP_SUFFIX) or (name.startswith(".") and name.endswith((".tmp", ".part")))


def _is_db(name):
    return name.endswith(DB_SUFFIXES)


def _is_db_side(name):
    return name.endswith(DB_SIDE_SUFFIXES)


def _same(src_stat, dst_stat):
    return (src_stat.st_size == dst_stat.st_size
            and abs(src_stat.st_mtime_ns - dst_stat.st_mtime_ns) <= MTIME_TOLERANCE_NS)


def copy_file(src, dst):
    """Copy atomically: write a temp name beside the target, then rename."""
    temporary = str(dst) + TEMP_SUFFIX
    try:
        shutil.copyfile(src, temporary)
        shutil.copystat(src, temporary)
        os.replace(temporary, dst)
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            pass


def backup_database(src, dst):
    """Consistent copy of a live SQLite database via the online backup API."""
    temporary = str(dst) + TEMP_SUFFIX
    source = sqlite3.connect("file:%s?mode=ro" % str(src).replace("?", "%3f"), uri=True, timeout=20)
    try:
        target = sqlite3.connect(temporary)
        try:
            source.backup(target)
        finally:
            target.close()
    finally:
        source.close()
    os.replace(temporary, dst)
    for suffix in DB_SIDE_SUFFIXES:
        try:
            os.unlink(str(dst) + suffix)
        except OSError:
            pass


def _db_signature(path):
    parts = []
    for suffix in ("",) + DB_SIDE_SUFFIXES[:1]:
        try:
            info = os.stat(str(path) + suffix)
            parts.append((info.st_size, info.st_mtime_ns))
        except OSError:
            parts.append(None)
    return tuple(parts)


class Stats:
    def __init__(self):
        self.copied = 0
        self.deleted = 0
        self.errors = 0
        self.refused = 0


class Replicator:
    def __init__(self, active, replicas, interval=120.0, manifest_source=None):
        self.active = active
        # The activity log is written locally by the server whichever drive is active.
        self.manifest_source = Path(manifest_source) if manifest_source else None
        self.replicas = list(replicas)
        self.interval = max(5.0, float(interval))
        self.pending = queue.Queue()
        self.stop_event = threading.Event()
        self.thread = None
        self.epoch = time.time()
        self.db_seen = {}
        self.offline_logged = set()
        self.last_sweep = 0.0
        self.last_status = "starting"
        self.lock = threading.RLock()

    # -- public API -------------------------------------------------------
    def start(self):
        if self.thread or not self.replicas:
            return
        self.thread = threading.Thread(target=self._run, name="filed-mirror", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout=10)

    def mark_dirty(self, set_name, relative):
        """Queue one changed path (relative to its data set) for prompt replication."""
        if self.replicas:
            self.pending.put((set_name, str(relative or "").strip("/")))

    def sweep_now(self):
        """Run a full comparison immediately (also used by tests)."""
        return self._sweep()

    # -- worker -----------------------------------------------------------
    def _run(self):
        self._sweep()
        while not self.stop_event.is_set():
            try:
                item = self.pending.get(timeout=1.0)
            except queue.Empty:
                item = None
            if item is not None:
                batch = {item}
                try:
                    while len(batch) < 500:
                        batch.add(self.pending.get_nowait())
                except queue.Empty:
                    pass
                time.sleep(0.2)  # let a burst of writes settle
                for set_name, relative in batch:
                    self._sync_path(set_name, relative)
                self._heartbeat()
            if time.time() - self.last_sweep >= self.interval:
                self._sweep()

    def _heartbeat(self):
        self.epoch = time.time()
        _write_epoch(self.active.state_path, self.epoch)

    def _sweep(self):
        stats = Stats()
        started = time.time()
        with self.lock:
            self._heartbeat()
            for replica in self.replicas:
                if not replica.paths["public"].is_dir():
                    if not replica.create_base:
                        if replica.name not in self.offline_logged:
                            self.offline_logged.add(replica.name)
                            log("%s is offline; skipping it until it returns" % replica.name)
                        continue
                    try:
                        replica.paths["public"].mkdir(parents=True, exist_ok=True)
                    except OSError as exc:
                        log("cannot use %s: %s" % (replica.name, exc))
                        stats.errors += 1
                        continue
                self.offline_logged.discard(replica.name)
                for key in SET_NAMES:
                    src = self._source(key)
                    if src.is_dir() and src != replica.paths[key]:
                        self._sync_tree(src, replica.paths[key], stats, key == "chat")
                self._sync_config(replica, stats)
                if not stats.refused and not stats.errors:
                    _write_epoch(replica.state_path, self.epoch)
        self.last_sweep = time.time()
        self.last_status = "copied %d, removed %d, errors %d, refused %d in %.1fs" % (
            stats.copied, stats.deleted, stats.errors, stats.refused, time.time() - started)
        if stats.copied or stats.deleted or stats.errors or stats.refused:
            log("sweep: " + self.last_status)
        return stats

    def _source(self, key):
        if key == "manifest" and self.manifest_source is not None:
            return self.manifest_source
        return self.active.paths[key]

    def _sync_config(self, replica, stats):
        for source in self.active.config_dir_files():
            try:
                destination_dir = replica.config_dir
                destination_dir.mkdir(parents=True, exist_ok=True)
                destination = destination_dir / source.name
                src_stat = source.stat()
                if not destination.exists() or not _same(src_stat, destination.stat()):
                    copy_file(source, destination)
                    os.chmod(destination, 0o600)
                    stats.copied += 1
            except OSError as exc:
                stats.errors += 1
                log("config copy failed: %s" % exc)

    # -- tree sync --------------------------------------------------------
    def _sync_path(self, set_name, relative):
        if set_name not in SET_NAMES:
            return
        src_base = self._source(set_name)
        if not src_base.is_dir():
            return
        stats = Stats()
        with self.lock:
            for replica in self.replicas:
                dst_base = replica.paths[set_name]
                if dst_base == src_base or (not replica.create_base and not replica.paths["public"].is_dir()):
                    continue
                try:
                    if not relative:
                        self._sync_tree(src_base, dst_base, stats, set_name == "chat")
                        continue
                    src = src_base.joinpath(*relative.split("/"))
                    dst = dst_base.joinpath(*relative.split("/"))
                    self._sync_entry(src, dst, stats, set_name == "chat")
                    # A rename shows up as a change of the parent folder as well.
                    if src.parent != src_base:
                        self._sync_tree(src.parent, dst.parent, stats, set_name == "chat", recursive=False)
                except OSError as exc:
                    stats.errors += 1
                    log("sync %s/%s failed: %s" % (set_name, relative, exc))

    def _sync_entry(self, src, dst, stats, databases):
        try:
            src_stat = os.lstat(src)
        except FileNotFoundError:
            self._remove(dst, stats)
            return
        if os.path.islink(src):
            return
        if os.path.isdir(src):
            self._sync_tree(src, dst, stats, databases)
        elif not _is_temp(src.name) and not _is_db_side(src.name):
            self._sync_file(src, dst, src_stat, stats, databases)

    def _sync_file(self, src, dst, src_stat, stats, databases):
        try:
            if dst.is_dir() and not dst.is_symlink():
                shutil.rmtree(dst)
            if databases and _is_db(src.name):
                signature = _db_signature(src)
                if self.db_seen.get(str(dst)) == signature and dst.exists():
                    return
                dst.parent.mkdir(parents=True, exist_ok=True)
                backup_database(src, dst)
                self.db_seen[str(dst)] = signature
                stats.copied += 1
                return
            try:
                dst_stat = os.lstat(dst)
            except FileNotFoundError:
                dst_stat = None
            if dst_stat is None or not _same(src_stat, dst_stat):
                dst.parent.mkdir(parents=True, exist_ok=True)
                copy_file(src, dst)
                stats.copied += 1
        except (OSError, sqlite3.Error) as exc:
            stats.errors += 1
            log("copy %s failed: %s" % (src, exc))

    def _remove(self, path, stats):
        try:
            if os.path.isdir(path) and not os.path.islink(path):
                shutil.rmtree(path)
                stats.deleted += 1
            elif os.path.lexists(path):
                os.unlink(path)
                stats.deleted += 1
        except OSError as exc:
            stats.errors += 1
            log("remove %s failed: %s" % (path, exc))

    def _sync_tree(self, src_dir, dst_dir, stats, databases, recursive=True):
        """Make dst_dir match src_dir (files compared by size + mtime)."""
        try:
            dst_dir.mkdir(parents=True, exist_ok=True)
            with os.scandir(src_dir) as scanner:
                entries = list(scanner)
        except OSError as exc:
            stats.errors += 1
            log("cannot read %s: %s" % (src_dir, exc))
            return
        wanted = set()
        subdirs = []
        for entry in entries:
            name = entry.name
            if entry.is_symlink() or _is_temp(name):
                continue
            if _is_db_side(name):
                continue
            wanted.add(name)
            try:
                if entry.is_dir(follow_symlinks=False):
                    subdirs.append(entry)
                elif entry.is_file(follow_symlinks=False):
                    self._sync_file(Path(entry.path), dst_dir / name, entry.stat(follow_symlinks=False),
                                    stats, databases)
            except OSError as exc:
                stats.errors += 1
                log("stat %s failed: %s" % (entry.path, exc))
        # Remove extras on the replica, unless that looks like a wiped source.
        try:
            with os.scandir(dst_dir) as scanner:
                extras = [e for e in scanner if e.name not in wanted and not _is_temp(e.name)
                          and not _is_db_side(e.name)]
        except OSError:
            extras = []
        if extras:
            existing = len(extras) + len(wanted)
            if len(extras) >= MASS_DELETE_MIN and len(extras) > existing * MASS_DELETE_FRACTION:
                stats.refused += 1
                log("refusing to delete %d of %d entries in %s (source looks empty/unmounted)" % (
                    len(extras), existing, dst_dir))
            else:
                for entry in extras:
                    self._remove(Path(entry.path), stats)
        if recursive:
            for entry in subdirs:
                self._sync_tree(Path(entry.path), dst_dir / entry.name, stats, databases)
        try:
            shutil.copystat(src_dir, dst_dir)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Startup planning
# ---------------------------------------------------------------------------

def plan(primary_paths, primary_state, config_files, mirror_dirs, interval=120.0):
    """Pick the active drive and build the replicator.

    primary_paths: dict set-name -> Path for the configured (first) drive.
    primary_state: path of the heartbeat file for the first drive.
    config_files:  credentials.json / admin.json paths to back up.
    Returns (replicator or None, active Location).
    """
    primary = Location("primary", primary_paths, primary_state)
    mirrors = [mirror_location(path) for path in mirror_dirs]
    if not mirrors:
        return None, primary
    locations = [primary] + mirrors
    active = choose_active(locations)
    replicas = [location for location in locations if location is not active]
    for location in locations:
        location.config_files = list(config_files)
    active.config_dir_files = lambda files=list(config_files): [Path(f) for f in files if Path(f).is_file()]
    for location in replicas:
        if location.config_dir is None:
            location.config_dir = Path(location.paths["public"]).parent / ".filed-config"
    if active is not primary:
        log("primary drive is stale or offline; serving from %s (newest data)" % active.name)
        # Restore small local metadata if it is missing on the primary.
        _restore_if_missing(active.paths["manifest"], primary.paths["manifest"])
    return Replicator(active, replicas, interval, manifest_source=primary.paths["manifest"]), active


def _restore_if_missing(src, dst):
    try:
        if Path(src).is_dir() and not Path(dst).exists():
            shutil.copytree(src, dst)
    except OSError:
        pass
