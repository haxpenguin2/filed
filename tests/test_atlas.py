import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from filed import atlas


def make(root, relative, size, age_days=0):
    path = Path(root, relative)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as handle:
        handle.truncate(size)
    if age_days:
        stamp = time.time() - age_days * 86400
        os.utime(path, (stamp, stamp))
    return path


def find(node, name):
    for child in node.get("c", []):
        if child["n"] == name:
            return child
    raise AssertionError("%s not in %s" % (name, [c["n"] for c in node.get("c", [])]))


class AtlasScanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        make(self.root, "movies/a.mkv", 5000, 400)
        make(self.root, "movies/b.mp4", 3000, 10)
        make(self.root, "docs/c.pdf", 800, 900)
        make(self.root, "docs/deep/d.txt", 200)
        make(self.root, "top.py", 10)
        make(self.root, "empty/zero.dat", 0)

    def tearDown(self):
        self.tmp.cleanup()

    def test_totals_tree_and_types(self):
        result = atlas.build_atlas(self.root)
        stats = result["stats"]
        self.assertEqual((stats["files"], stats["folders"], stats["bytes"]), (6, 4, 9010))
        root = result["root"]
        self.assertEqual(root["s"], 9010)
        movies = find(root, "movies")
        self.assertEqual((movies["s"], movies["f"]), (8000, 2))
        self.assertEqual(atlas.CATEGORIES[movies["t"]], "video")
        self.assertEqual(find(movies, "a.mkv")["s"], 5000)
        self.assertEqual(stats["types"]["video"], [8000, 2])
        self.assertEqual(stats["types"]["document"], [1000, 2])
        self.assertEqual(stats["biggest"][0][:2], ["movies/a.mkv", 5000])
        self.assertEqual(stats["depth"], 2)
        empty = find(root, "empty")                                      # a zero-byte file still counts as a file
        self.assertEqual((empty["s"], empty["f"]), (0, 1))
        json.dumps(result)                                               # the payload is plain JSON

    def test_hidden_files_symlinks_and_dotfiles_are_left_out(self):
        make(self.root, ".secret/x.bin", 999)
        make(self.root, ".dotfile", 999)
        os.symlink(os.path.join(self.root, "top.py"), os.path.join(self.root, "link.py"))
        os.symlink(self.root, os.path.join(self.root, "loop"))
        result = atlas.build_atlas(self.root, hidden={"docs/c.pdf"})
        names = {c["n"] for c in result["root"]["c"]}
        self.assertEqual(names, {"movies", "docs", "top.py", "empty"})
        self.assertEqual(result["stats"]["files"], 5)                    # c.pdf is hidden from this viewer
        self.assertEqual(find(result["root"], "docs")["s"], 200)
        self.assertNotIn("docs/c.pdf", [item[0] for item in result["stats"]["biggest"]])

    def test_big_folders_are_rolled_up_and_the_tree_stays_small(self):
        for index in range(atlas.MAX_CHILDREN + 25):
            make(self.root, "many/f%03d.bin" % index, 1000 + index)
        many = find(atlas.build_atlas(self.root)["root"], "many")
        self.assertEqual(len(many["c"]), atlas.MAX_CHILDREN)
        rolled = many["c"][-1]
        self.assertEqual(rolled["o"], 1)
        self.assertEqual(sum(child["s"] for child in many["c"]), many["s"])  # nothing is lost in the roll-up

    def test_node_budget_keeps_biggest_folders_expanded(self):
        original = atlas.NODE_BUDGET
        atlas.NODE_BUDGET = 6
        try:
            for index in range(10):
                make(self.root, "bulk/d%02d/file.bin" % index, 100 + index)
            result = atlas.build_atlas(self.root)
        finally:
            atlas.NODE_BUDGET = original

        def count(node):
            return 1 + sum(count(child) for child in node.get("c", []))
        self.assertLessEqual(count(result["root"]), 6 + 2)               # budget plus the root and roll-ups
        self.assertEqual(result["root"]["s"], result["stats"]["bytes"])

    def test_scan_limits_mark_the_result_truncated(self):
        result = atlas.build_atlas(self.root, max_files=2)
        self.assertTrue(result["truncated"])
        self.assertLessEqual(result["stats"]["files"], 2)

    def test_months_extensions_and_clamped_dates(self):
        make(self.root, "ancient.txt", 5)
        os.utime(os.path.join(self.root, "ancient.txt"), (0, 0))
        with mock.patch.dict(os.environ, {"FILED_ATLAS_DATES": "modified"}):
            stats = atlas.build_atlas(self.root)["stats"]
        self.assertEqual(stats["months"][0][0], "1980-01")               # 1970 timestamps are clamped
        self.assertEqual(sum(row[2] for row in stats["months"]), stats["files"])
        self.assertEqual(stats["extensions"][0][0], "mkv")
        self.assertEqual(atlas.category_for("Song.FLAC"), "audio")
        self.assertEqual(atlas.category_for("noext"), "other")

    def test_added_date_ignores_an_old_modified_date(self):
        """Files copied in from an old drive keep their old mtime; the map must date them by when they arrived."""
        result = atlas.build_atlas(self.root)
        stats = result["stats"]
        now = time.time()
        self.assertLess(abs(stats["oldest"][0] - now), 3600)             # a 900-day-old mtime did not make it into "oldest"
        self.assertLess(abs(stats["newest"][0] - now), 3600)
        self.assertEqual([row[0] for row in stats["months"]], [atlas._month_key(now)])
        a_mkv = find(find(result["root"], "movies"), "a.mkv")
        self.assertLess(abs(a_mkv["m"] - now), 3600)                     # added: just now
        self.assertLess(abs(a_mkv["d"] - (now - 400 * 86400)), 3600)     # the file's own date is kept separately
        self.assertGreater(len(stats["modified_months"]), 1)             # and the modified chart still sees the old dates
        with mock.patch.dict(os.environ, {"FILED_ATLAS_DATES": "modified"}):
            old = atlas.build_atlas(self.root)
        self.assertEqual(old["date_source"], "modified")
        self.assertGreater(len(old["stats"]["months"]), 1)

    def test_hourly_buckets_busiest_folders_and_recent_files(self):
        stats = atlas.build_atlas(self.root)["stats"]
        self.assertEqual(sum(row[3] for row in stats["hours"]), stats["files"])
        self.assertEqual(sum(row[2] for row in stats["hours"]), stats["bytes"])
        self.assertTrue(all(len(row) == 4 for row in stats["hours"]))
        self.assertEqual(stats["older"], [0, 0])
        self.assertEqual(len(stats["recent"]), stats["files"])           # fewer files than the limit
        self.assertEqual(stats["busiest"][0][:2], ["movies", 2])
        self.assertEqual({tuple(row[:2]) for row in stats["busiest"]},
                         {("movies", 2), ("docs", 1), ("docs/deep", 1), ("", 1), ("empty", 1)})

    def test_hours_older_than_the_cap_are_folded_into_older(self):
        original = atlas.MAX_HOURS
        atlas.MAX_HOURS = 1
        try:
            make(self.root, "later/x.bin", 77)
            with mock.patch.object(atlas, "added_time", side_effect=lambda info: 1600000000 + (info.st_size == 77) * 7200):
                stats = atlas.build_atlas(self.root)["stats"]
        finally:
            atlas.MAX_HOURS = original
        self.assertEqual(sum(row[3] for row in stats["hours"]), 1)
        self.assertEqual(stats["older"][1], stats["files"] - 1)
        self.assertEqual(stats["older"][0] + stats["hours"][0][2], stats["bytes"])

    def test_pruning_keeps_folders_with_many_small_files_expanded(self):
        """A folder of lots of tiny files is as important as one with a few big files when measuring by file count."""
        original = atlas.NODE_BUDGET
        try:
            for index in range(30):
                make(self.root, "tiny/f%02d.txt" % index, 1)
            make(self.root, "huge/a.bin", 10 ** 9)
            make(self.root, "huge/b.bin", 10 ** 9)
            atlas.NODE_BUDGET = 12   # room for the top level, the huge files, and only ONE more folder to expand
            root = atlas.build_atlas(self.root)["root"]
        finally:
            atlas.NODE_BUDGET = original
        tiny = find(root, "tiny")
        self.assertEqual(tiny["f"], 30)
        self.assertIn("c", tiny)                                         # expanded even though it is a few bytes

    def test_empty_directory(self):
        with tempfile.TemporaryDirectory() as empty:
            result = atlas.build_atlas(empty)
        self.assertEqual(result["stats"]["files"], 0)
        self.assertNotIn("c", result["root"])


if __name__ == "__main__":
    unittest.main()


class AtlasServerTests(unittest.TestCase):
    """The Atlas must obey the same private-chat-file rules as the normal file listing."""

    def setUp(self):
        import sqlite3
        from unittest import mock
        from filed import server
        self.server = server
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.root = base / "public"
        make(self.root, "shared/open.txt", 100)
        make(self.root, "private/room-chat.txt", 5000)
        make(self.root, "private/other-chat.txt", 7000)
        db_path = base / "chat.sqlite3"
        with sqlite3.connect(db_path) as db:
            db.executescript("""
                CREATE TABLE chat_file_access(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL, updated_at INTEGER NOT NULL);
                CREATE TABLE chat_file_members(relative_path TEXT NOT NULL, user_id INTEGER NOT NULL);
                INSERT INTO chat_file_access VALUES ('private/room-chat.txt', 1, 0), ('private/other-chat.txt', 2, 0);
                INSERT INTO chat_file_members VALUES ('private/room-chat.txt', 3);
            """)
        patches = [mock.patch.object(server, "ROOT", self.root), mock.patch.object(server, "CHAT_DB_PATH", db_path)]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        server.ATLAS_CACHE.clear()
        self.addCleanup(server.ATLAS_CACHE.clear)
        self.addCleanup(self.tmp.cleanup)

    def sizes(self, uid):
        stats = self.server.atlas_payload(uid)["stats"]
        return stats["files"], stats["bytes"]

    def test_private_chat_files_only_count_for_their_members(self):
        self.assertEqual(self.sizes(1), (2, 5100))      # owner of room-chat, not a member of other-chat
        self.assertEqual(self.sizes(2), (2, 7100))      # owner of other-chat
        self.assertEqual(self.sizes(3), (2, 5100))      # a member of room-chat
        self.assertEqual(self.sizes(9), (1, 100))       # a stranger sees only the public file

    def test_hidden_paths_helper_and_cache_are_per_account(self):
        self.assertEqual(self.server.atlas_hidden_paths(9), {"private/room-chat.txt", "private/other-chat.txt"})
        self.assertEqual(self.server.atlas_hidden_paths(3), {"private/other-chat.txt"})
        first = self.server.atlas_payload(9)
        self.assertIs(self.server.atlas_payload(9), first)                  # served from the cache
        self.assertIsNot(self.server.atlas_payload(1), first)               # never shared between accounts
        biggest = [item[0] for item in self.server.atlas_payload(9)["stats"]["biggest"]]
        self.assertEqual(biggest, ["shared/open.txt"])


class MapFolderAndPageTests(unittest.TestCase):
    """/map, the real ``map`` folder, and the page markup the script relies on."""

    def setUp(self):
        from unittest import mock
        from filed import server
        self.server = server
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        patch = mock.patch.object(server, "ROOT", self.root)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_map_folder_is_created_and_marked_once(self):
        self.assertTrue(self.server.ensure_map_folder())
        self.assertTrue((self.root / "map" / ".filed-map").exists())
        self.assertTrue(self.server.ensure_map_folder())                 # idempotent

    def test_a_map_folder_that_holds_real_files_is_left_alone(self):
        make(self.root, "map/holiday.jpg", 10)
        self.assertFalse(self.server.ensure_map_folder())
        self.assertFalse((self.root / "map" / ".filed-map").exists())    # so /?path=map still lists the photos

    def test_a_map_symlink_or_file_is_never_touched(self):
        (self.root / "map").write_text("not a folder")
        self.assertFalse(self.server.ensure_map_folder())
        self.assertEqual((self.root / "map").read_text(), "not a folder")

    def test_page_markup_has_everything_the_script_needs(self):
        captured = {}

        class Handler:
            def respond_page(self, title, body, *args, **kwargs):
                captured["title"], captured["body"] = title, body

        self.server.Handler.atlas_page(Handler(), 'photos/"2026"')
        body = captured["body"]
        self.assertEqual(captured["title"], "Filed / Map")
        self.assertIn('data-focus="photos/&quot;2026&quot;"', body)      # the focus path is escaped
        for needed in ("atlas-measure", "atlas-color", 'data-view="uploads"', "atlas-recent", "atlas-biggest-title",
                       "atlas-stage", "atlas-types", "atlas-timeline", "atlas-side", "atlas-k-newest", "/assets/atlas.js"):
            self.assertIn(needed, body)
        self.assertNotIn("Atlas", body)

    def test_script_and_routes_use_the_map_address(self):
        base = Path(__file__).resolve().parent.parent / "filed"
        script = (base / "assets" / "atlas.js").read_text("utf-8")
        server = (base / "server.py").read_text("utf-8")
        self.assertIn('"/api/map"', script)
        self.assertIn('"/api/map", "/api/atlas"', server)                # old address kept working
        self.assertIn('parsed.path.startswith("/map/")', server)
        self.assertIn('<a href="/map">Map</a>', server)
        self.assertNotIn('<a href="/atlas">', server)
        css = (base / "assets" / "site.css").read_text("utf-8")
        for rule in (".atlas-heat", ".atlas-growth", ".atlas-chart-pair", ".atlas-tl-stack", ".atlas-controls"):
            self.assertIn(rule, css)
