import os
import shutil
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from filed import mirror


def write(path, text, mtime=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if mtime:
        os.utime(path, (mtime, mtime))


class MirrorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.nas = self.tmp / "nas"
        self.paths = {"public": self.nas / "public", "chat": self.nas / "chat", "tickets": self.nas / "tickets",
                      "site": self.nas / "site", "manifest": self.tmp / "manifest"}
        for path in self.paths.values():
            path.mkdir(parents=True)
        self.cred = self.tmp / "credentials.json"
        self.cred.write_text("{}")
        self.mir = self.tmp / "mirror"
        self.state = self.nas / mirror.STATE_NAME

    def plan(self):
        return mirror.plan(self.paths, self.state, [self.cred], [self.mir], interval=5)

    def test_parse_mirrors(self):
        self.assertEqual(mirror.parse_mirrors(""), [])
        self.assertEqual(mirror.parse_mirrors("off"), [])
        found = mirror.parse_mirrors("/a%s/b%s/a" % (os.pathsep, os.pathsep))
        self.assertEqual(found, [Path("/a"), Path("/b")])

    def test_full_sweep_copies_everything_and_chat_db(self):
        write(self.paths["public"] / "a.txt", "hello")
        write(self.paths["public"] / "dir" / "b.txt", "deep")
        (self.paths["public"] / "empty").mkdir()
        db = self.paths["chat"] / "chat.sqlite3"
        con = sqlite3.connect(db)
        con.execute("PRAGMA journal_mode=WAL")
        con.execute("create table t(x)")
        con.execute("insert into t values (42)")
        con.commit()
        write(self.paths["manifest"] / "log.txt", "log")
        replicator, active = self.plan()
        stats = replicator.sweep_now()
        con.close()
        self.assertEqual(stats.errors, 0)
        self.assertEqual((self.mir / "public" / "a.txt").read_text(), "hello")
        self.assertEqual((self.mir / "public" / "dir" / "b.txt").read_text(), "deep")
        self.assertTrue((self.mir / "public" / "empty").is_dir())
        self.assertEqual((self.mir / "manifest" / "log.txt").read_text(), "log")
        self.assertEqual((self.mir / "config" / "credentials.json").read_text(), "{}")
        copy = sqlite3.connect(self.mir / "chat" / "chat.sqlite3")
        self.assertEqual(copy.execute("select x from t").fetchone()[0], 42)
        copy.close()

    def test_changes_and_deletes_propagate_without_temp_leftovers(self):
        write(self.paths["public"] / "a.txt", "one")
        write(self.paths["public"] / "gone.txt", "bye")
        replicator, _ = self.plan()
        replicator.sweep_now()
        write(self.paths["public"] / "a.txt", "two!", time.time() + 10)
        (self.paths["public"] / "gone.txt").unlink()
        replicator.mark_dirty("public", "a.txt")
        replicator.mark_dirty("public", "gone.txt")
        replicator._sync_path("public", "a.txt")
        replicator._sync_path("public", "gone.txt")
        self.assertEqual((self.mir / "public" / "a.txt").read_text(), "two!")
        self.assertFalse((self.mir / "public" / "gone.txt").exists())
        leftovers = [p for p in self.mir.rglob("*") if p.name.endswith(mirror.TEMP_SUFFIX)]
        self.assertEqual(leftovers, [])

    def test_rename_is_reflected(self):
        write(self.paths["public"] / "old.txt", "data")
        replicator, _ = self.plan()
        replicator.sweep_now()
        (self.paths["public"] / "old.txt").rename(self.paths["public"] / "new.txt")
        replicator._sync_path("public", "old.txt")
        replicator._sync_path("public", "new.txt")
        self.assertFalse((self.mir / "public" / "old.txt").exists())
        self.assertEqual((self.mir / "public" / "new.txt").read_text(), "data")

    def test_refuses_mass_delete_when_source_looks_wiped(self):
        for index in range(150):
            write(self.paths["public"] / ("f%03d.txt" % index), "x")
        replicator, _ = self.plan()
        replicator.sweep_now()
        for item in self.paths["public"].iterdir():
            item.unlink()
        stats = replicator.sweep_now()
        self.assertGreaterEqual(stats.refused, 1)
        self.assertEqual(len(list((self.mir / "public").iterdir())), 150)

    def test_symlinks_and_in_progress_temp_files_are_skipped(self):
        write(self.paths["public"] / "real.txt", "r")
        os.symlink("/etc/passwd", self.paths["public"] / "link")
        write(self.paths["public"] / ".upload.tmp", "partial")
        replicator, _ = self.plan()
        replicator.sweep_now()
        self.assertTrue((self.mir / "public" / "real.txt").exists())
        self.assertFalse((self.mir / "public" / "link").exists())
        self.assertFalse((self.mir / "public" / ".upload.tmp").exists())

    def test_newest_drive_becomes_active_when_primary_is_gone(self):
        write(self.paths["public"] / "a.txt", "x")
        replicator, active = self.plan()
        self.assertIs(active.paths["public"], active.paths["public"])
        replicator.sweep_now()
        # Active drive keeps beating; the mirror gets a newer heartbeat than a dead primary.
        shutil.rmtree(self.nas)
        replicator2, active2 = self.plan()
        self.assertEqual(active2.paths["public"], self.mir / "public")
        self.assertEqual([r.paths["public"] for r in replicator2.replicas], [self.paths["public"]])

    def test_returning_stale_primary_is_resynced_not_preferred(self):
        write(self.paths["public"] / "a.txt", "old")
        replicator, _ = self.plan()
        replicator.sweep_now()
        # Primary goes offline; work continues on the mirror.
        offline = self.tmp / "nas-offline"
        self.nas.rename(offline)
        replicator2, active2 = self.plan()
        self.assertEqual(active2.paths["public"], self.mir / "public")
        write(self.mir / "public" / "a.txt", "newer data", time.time() + 20)
        time.sleep(0.01)
        replicator2.sweep_now()   # heartbeat on the mirror
        offline.rename(self.nas)
        replicator3, active3 = self.plan()
        self.assertEqual(active3.paths["public"], self.mir / "public")
        replicator3.sweep_now()
        self.assertEqual((self.paths["public"] / "a.txt").read_text(), "newer data")

    def test_no_mirrors_means_no_replicator(self):
        replicator, active = mirror.plan(self.paths, self.state, [self.cred], [])
        self.assertIsNone(replicator)


if __name__ == "__main__":
    unittest.main()
