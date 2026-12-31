import os
import tempfile
import unittest
from pathlib import Path

from filed import storage_guard as guard


class FakeHost:
    """A throwaway /sys + /proc/self/mountinfo describing LUKS, LVM-on-LUKS, plain and FUSE mounts."""

    def __init__(self, root):
        self.root = Path(root)
        self.sysfs = self.root / "sys"
        self.mounts = []

    def block(self, name, majmin, uuid=None, slaves=()):
        base = self.sysfs / "class" / "block" / name
        (base / "dm").mkdir(parents=True, exist_ok=True)
        (base / "slaves").mkdir(parents=True, exist_ok=True)
        if uuid:
            (base / "dm" / "uuid").write_text(uuid + "\n")
        for slave in slaves:
            (base / "slaves" / slave).mkdir()
        link = self.sysfs / "dev" / "block" / majmin
        link.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(str(base), str(link))

    def mount(self, name, majmin, fstype, source):
        point = self.root / "mnt" / name
        point.mkdir(parents=True, exist_ok=True)
        self.mounts.append("%d 1 %s / %s rw - %s %s rw" % (len(self.mounts) + 30, majmin, point, fstype, source))
        return point

    def mountinfo(self):
        return "\n".join(self.mounts) + "\n"


class StorageGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.host = FakeHost(os.path.realpath(self.tmp.name))

    def check(self, path, environ=None):
        return guard.check_paths([path], environ=environ or {}, mountinfo_text=self.host.mountinfo(),
                                 sysfs=str(self.host.sysfs))[0]

    def test_luks_volume_is_encrypted(self):
        self.host.block("dm-0", "253:0", uuid="CRYPT-LUKS2-0123abcd-cryptdata")
        point = self.host.mount("data", "253:0", "ext4", "/dev/mapper/cryptdata")
        report = self.check(point / "public")
        self.assertTrue(report.encrypted, report.detail)
        self.assertIn("LUKS", report.detail)

    def test_plain_partition_is_flagged(self):
        self.host.block("sda1", "8:1")
        point = self.host.mount("plain", "8:1", "ext4", "/dev/sda1")
        report = self.check(point)
        self.assertFalse(report.encrypted)
        self.assertEqual(report.method, "plain")

    def test_lvm_on_luks_counts_but_lvm_on_plain_does_not(self):
        self.host.block("dm-0", "253:0", uuid="CRYPT-LUKS2-aaaa-pv")
        self.host.block("dm-1", "253:1", uuid="LVM-xyz", slaves=["dm-0"])
        good = self.host.mount("lvm-good", "253:1", "ext4", "/dev/mapper/vg-data")
        self.host.block("sdb1", "8:17")
        self.host.block("dm-2", "253:2", uuid="LVM-abc", slaves=["sdb1"])
        bad = self.host.mount("lvm-bad", "253:2", "ext4", "/dev/mapper/vg-other")
        self.assertTrue(self.check(good).encrypted)
        self.assertFalse(self.check(bad).encrypted)

    def test_mixed_composite_device_is_not_trusted(self):
        self.host.block("dm-0", "253:0", uuid="CRYPT-LUKS2-aaaa-a")
        self.host.block("sdc1", "8:33")
        self.host.block("md0", "9:0", slaves=["dm-0", "sdc1"])
        point = self.host.mount("raid", "9:0", "ext4", "/dev/md0")
        self.assertFalse(self.check(point).encrypted)

    def test_encrypting_filesystems_and_ram(self):
        gocryptfs = self.host.mount("gcfs", "0:50", "fuse.gocryptfs", "gocryptfs")
        ram = self.host.mount("ram", "0:51", "tmpfs", "tmpfs")
        self.assertEqual(self.check(gocryptfs).method, "gocryptfs")
        self.assertTrue(self.check(ram).encrypted)

    def test_unknown_filesystem_is_not_assumed_safe(self):
        point = self.host.mount("nfs", "0:60", "nfs4", "server:/export")
        self.assertFalse(self.check(point).encrypted)

    def test_attestation_is_explicit_and_reported(self):
        self.host.block("sda1", "8:1")
        point = self.host.mount("zfs", "8:1", "ext4", "/dev/sda1")
        report = self.check(point, {guard.ATTEST_ENV: str(point)})
        self.assertTrue(report.encrypted)
        self.assertEqual(report.method, "attested")

    def test_nonexistent_path_uses_nearest_existing_ancestor(self):
        self.host.block("dm-0", "253:0", uuid="CRYPT-LUKS2-0123-x")
        point = self.host.mount("data", "253:0", "ext4", "/dev/mapper/x")
        self.assertTrue(self.check(point / "not" / "created" / "yet").encrypted)

    def test_mountinfo_escapes_are_decoded(self):
        mounts = guard.parse_mountinfo("36 1 8:1 / /mnt/my\\040drive rw - ext4 /dev/sda1 rw\n")
        self.assertEqual(mounts[0]["mount_point"], "/mnt/my drive")

    def test_longest_mount_prefix_wins(self):
        self.host.block("sda1", "8:1")
        self.host.block("dm-0", "253:0", uuid="CRYPT-LUKS2-a-b")
        outer = self.host.mount("outer", "8:1", "ext4", "/dev/sda1")
        inner = outer / "inner"
        inner.mkdir()
        self.host.mounts.append("99 1 253:0 / %s rw - ext4 /dev/mapper/b rw" % inner)
        self.assertFalse(self.check(outer / "file").encrypted)
        self.assertTrue(self.check(inner / "file").encrypted)

    def test_policy_enforce_refuses_and_warn_continues(self):
        self.host.block("sda1", "8:1")
        point = self.host.mount("plain", "8:1", "ext4", "/dev/sda1")
        logs = []
        kwargs = dict(mountinfo_text=self.host.mountinfo(), sysfs=str(self.host.sysfs), log=logs.append)
        with self.assertRaises(SystemExit) as caught:
            guard.enforce_policy([point], environ={guard.POLICY_ENV: "enforce"}, **kwargs)
        self.assertIn("Refusing to start", str(caught.exception))
        reports = guard.enforce_policy([point], environ={guard.POLICY_ENV: "warn"}, **kwargs)
        self.assertFalse(reports[0].encrypted)
        self.assertTrue(any("UNENCRYPTED" in line for line in logs))
        self.assertEqual(guard.enforce_policy([point], environ={guard.POLICY_ENV: "off"}, **kwargs), [])

    def test_policy_defaults_to_warn_and_rejects_nonsense(self):
        self.assertEqual(guard.policy({}), "warn")
        with self.assertRaises(ValueError):
            guard.policy({guard.POLICY_ENV: "maybe"})


if __name__ == "__main__":
    unittest.main()
