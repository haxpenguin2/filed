"""Verify that the drives Filed writes to are encrypted, and optionally refuse to run if not.

Why this is a guard and not an in-app cipher
--------------------------------------------
Filed streams, seeks into, transcodes (ffmpeg), unzips, indexes and mirrors the files it
serves.  Encrypting the bytes *inside* the application would break every one of those, and a
home-grown file format is far weaker than the kernel's battle-tested full-volume encryption.
So bulk data is encrypted by the operating system (LUKS/dm-crypt, or an encrypted FUSE
filesystem such as gocryptfs), which covers everything on the drive at once: files, the chat
database and its write-ahead log, thumbnails, transcode caches and mirror replicas.  This
module's job is to make sure that is *actually true* for every directory Filed uses, instead
of trusting that someone remembered.

Policy (``FILED_REQUIRE_ENCRYPTED_STORAGE``): ``off`` | ``warn`` (default) | ``enforce``.

Storage that is encrypted by a means this module cannot see (ZFS native encryption, fscrypt,
a self-encrypting drive, ...) can be declared with ``FILED_STORAGE_ENCRYPTION_ATTEST`` -
a comma-separated list of directories.  Attested paths are reported as such, never silently.
"""

import os
from pathlib import Path

POLICY_ENV = "FILED_REQUIRE_ENCRYPTED_STORAGE"
ATTEST_ENV = "FILED_STORAGE_ENCRYPTION_ATTEST"
POLICIES = ("off", "warn", "enforce")

# Filesystem types that are themselves encrypting layers.
ENCRYPTING_FSTYPES = {
    "ecryptfs": "eCryptfs",
    "fuse.ecryptfs": "eCryptfs",
    "fuse.gocryptfs": "gocryptfs",
    "fuse.cryfs": "CryFS",
    "fuse.encfs": "EncFS",
    "fuse.securefs": "securefs",
}


class StorageReport:
    def __init__(self, path, encrypted, method, detail=""):
        self.path = str(path)
        self.encrypted = bool(encrypted)
        self.method = method
        self.detail = detail

    def __repr__(self):
        return "StorageReport(%r, %r, %r)" % (self.path, self.encrypted, self.method)


def policy(environ=None):
    environ = os.environ if environ is None else environ
    value = str(environ.get(POLICY_ENV, "warn")).strip().lower() or "warn"
    if value not in POLICIES:
        raise ValueError("%s must be one of: %s" % (POLICY_ENV, ", ".join(POLICIES)))
    return value


def _unescape_mount_field(text):
    # /proc/self/mountinfo escapes space, tab, newline and backslash as \040 \011 \012 \134.
    out, index = [], 0
    while index < len(text):
        if text[index] == "\\" and index + 3 < len(text) and text[index + 1:index + 4].isdigit():
            out.append(chr(int(text[index + 1:index + 4], 8)))
            index += 4
        else:
            out.append(text[index])
            index += 1
    return "".join(out)


def parse_mountinfo(text):
    """Yield dicts with dev ('maj:min'), mount_point, fstype and source for each mount."""
    mounts = []
    for line in str(text).splitlines():
        parts = line.split()
        if "-" not in parts:
            continue
        separator = parts.index("-")
        if separator < 6 or len(parts) < separator + 3:
            continue
        mounts.append({
            "dev": parts[2],
            "mount_point": _unescape_mount_field(parts[4]),
            "fstype": parts[separator + 1],
            "source": _unescape_mount_field(parts[separator + 2]),
        })
    return mounts


def mount_for_path(path, mounts):
    """The mount whose mount point is the longest prefix of ``path`` (later entries win ties)."""
    path = os.path.realpath(str(path))
    best = None
    for mount in mounts:
        point = mount["mount_point"].rstrip("/") or "/"
        if path == point or point == "/" or path.startswith(point + "/"):
            if best is None or len(point) >= len((best["mount_point"].rstrip("/") or "/")):
                best = mount
    return best


def _read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


def block_device_encryption(name, sysfs, _depth=0):
    """Is the kernel block device ``name`` (e.g. dm-3, sda1) dm-crypt, or built only on dm-crypt?

    Returns (encrypted, description).  A device is accepted when it *is* a dm-crypt/LUKS
    mapping, or when it is a composite (LVM, md) whose every underlying device is encrypted.
    """
    if _depth > 8 or not name:
        return False, "device stack too deep"
    base = Path(sysfs) / "class" / "block" / name
    uuid = _read_text(base / "dm" / "uuid")
    if uuid.upper().startswith("CRYPT-"):
        kind = "LUKS" if "LUKS" in uuid.upper() else "dm-crypt"
        return True, "%s (%s)" % (kind, name)
    slaves_dir = base / "slaves"
    try:
        slaves = sorted(entry.name for entry in slaves_dir.iterdir())
    except OSError:
        slaves = []
    if not slaves:
        return False, "%s is a plain block device" % name
    results = [block_device_encryption(slave, sysfs, _depth + 1) for slave in slaves]
    if results and all(ok for ok, _ in results):
        return True, "%s on %s" % (name, ", ".join(detail for _, detail in results))
    return False, "%s sits on unencrypted device(s): %s" % (
        name, ", ".join(slave for slave, (ok, _) in zip(slaves, results) if not ok))


def _block_name_for_mount(mount, sysfs, realpath):
    """Map a mount to its kernel block-device name using major:minor, then the source node."""
    dev = mount.get("dev", "")
    link = Path(sysfs) / "dev" / "block" / dev
    try:
        if link.exists():
            return Path(realpath(str(link))).name
    except OSError:
        pass
    source = mount.get("source", "")
    if source.startswith("/dev/"):
        return Path(realpath(source)).name
    return ""


def check_path(path, mounts, sysfs="/sys", attested=(), realpath=os.path.realpath):
    """Report whether the storage under ``path`` is encrypted (nearest existing ancestor if missing)."""
    probe = Path(path)
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    resolved = realpath(str(probe))
    for allowed in attested:
        allowed_real = realpath(str(allowed))
        if resolved == allowed_real or resolved.startswith(allowed_real.rstrip("/") + "/"):
            return StorageReport(path, True, "attested",
                                 "declared encrypted by the administrator via %s" % ATTEST_ENV)
    mount = mount_for_path(resolved, mounts)
    if mount is None:
        return StorageReport(path, False, "unknown", "could not determine which filesystem holds this path")
    fstype = mount["fstype"]
    if fstype in ENCRYPTING_FSTYPES:
        return StorageReport(path, True, ENCRYPTING_FSTYPES[fstype], "mounted at %s" % mount["mount_point"])
    if fstype in ("tmpfs", "ramfs"):
        return StorageReport(path, True, "memory", "RAM-backed (%s): never reaches a drive" % fstype)
    name = _block_name_for_mount(mount, sysfs, realpath)
    if name:
        encrypted, detail = block_device_encryption(name, sysfs)
        if encrypted:
            return StorageReport(path, True, "dm-crypt", detail)
        return StorageReport(path, False, "plain", "%s mounted at %s (%s)" % (detail, mount["mount_point"], fstype))
    return StorageReport(path, False, "unknown",
                         "%s filesystem '%s' at %s: cannot tell whether it is encrypted" % (
                             fstype, mount["source"], mount["mount_point"]))


def check_paths(paths, environ=None, mountinfo_text=None, sysfs="/sys", realpath=os.path.realpath):
    environ = os.environ if environ is None else environ
    if mountinfo_text is None:
        try:
            mountinfo_text = Path("/proc/self/mountinfo").read_text(encoding="utf-8", errors="replace")
        except OSError:
            mountinfo_text = ""
    mounts = parse_mountinfo(mountinfo_text)
    attested = [item.strip() for item in str(environ.get(ATTEST_ENV, "")).split(",") if item.strip()]
    seen, reports = set(), []
    for path in paths:
        if not path:
            continue
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        reports.append(check_path(path, mounts, sysfs=sysfs, attested=attested, realpath=realpath))
    return reports


def describe(reports):
    lines = []
    for report in reports:
        lines.append("  [%s] %s  -  %s%s" % (
            "encrypted" if report.encrypted else "NOT ENCRYPTED", report.path, report.method,
            (": " + report.detail) if report.detail else ""))
    return "\n".join(lines)


def enforce_policy(paths, environ=None, mountinfo_text=None, sysfs="/sys", log=None):
    """Check ``paths`` and apply the configured policy. Returns the reports.

    Raises SystemExit(2) under ``enforce`` when anything is unencrypted.
    """
    environ = os.environ if environ is None else environ
    log = log or (lambda message: None)
    chosen = policy(environ)
    if chosen == "off":
        log("Storage encryption check: off (%s=off)" % POLICY_ENV)
        return []
    reports = check_paths(paths, environ=environ, mountinfo_text=mountinfo_text, sysfs=sysfs)
    bad = [report for report in reports if not report.encrypted]
    log("Storage encryption check:\n" + describe(reports))
    if bad and chosen == "enforce":
        raise SystemExit(
            "Refusing to start: %d storage location(s) are not on encrypted drives and %s=enforce.\n%s\n"
            "Put them on a LUKS/dm-crypt volume (see tools/encrypt-drives.sh and SECURITY.md), "
            "declare other encryption with %s, or set %s=warn."
            % (len(bad), POLICY_ENV, describe(bad), ATTEST_ENV, POLICY_ENV))
    if bad:
        log("WARNING: data on the drives above is stored UNENCRYPTED. Set %s=enforce once they are encrypted." % POLICY_ENV)
    return reports
