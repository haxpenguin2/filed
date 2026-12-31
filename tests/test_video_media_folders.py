import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode
from unittest import mock

from filed import server


class FakeHandler:
    def __init__(self, pairs=()):
        self.body = urlencode(pairs)
        self.sent = None
        self.redirected_to = None
        self.page = None

    def read_body(self, limit=64 * 1024):
        return self.body.encode("utf-8")

    def send_bytes(self, data, content_type, status=200, headers=None):
        self.sent = (data, content_type, status, headers)

    def redirect(self, location, headers=None):
        self.redirected_to = location

    def respond_page(self, title, body, status=200, headers=None):
        self.page = (title, body, status)


class VideoMediaFolderTests(unittest.TestCase):
    def make_progress_db(self, path):
        with sqlite3.connect(path) as db:
            db.execute("""CREATE TABLE video_watch_progress (
                user_id INTEGER NOT NULL,
                file_path TEXT NOT NULL,
                position REAL NOT NULL DEFAULT 0,
                duration REAL NOT NULL DEFAULT 0,
                completed INTEGER NOT NULL DEFAULT 0,
                updated_at INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(user_id, file_path)
            )""")

    def test_mark_show_and_numbered_seasons(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            show = root / "Example Show"
            season_one = show / "Season 01"
            season_two = show / "Season 2"
            season_one.mkdir(parents=True)
            season_two.mkdir()
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "assign_tree_owner") as assign_owner, \
                 mock.patch.object(server, "remove_file_owner_prefix") as remove_owner:
                self.assertTrue(server.set_video_media_folder(show, True, 42))
                self.assertTrue(server.is_video_media_folder(show))
                self.assertEqual(assign_owner.call_count, 1)
                self.assertTrue(server.set_video_season_folder(season_one, True, 1, 42))
                self.assertTrue(server.set_video_season_folder(season_two, True, 2, 42))
                self.assertEqual(server.video_season_metadata(season_one), {"number": 1})
                self.assertEqual(server.video_season_metadata(season_two), {"number": 2})
                duplicate = show / "Another Season"
                duplicate.mkdir()
                with self.assertRaisesRegex(ValueError, "already assigned"):
                    server.set_video_season_folder(duplicate, True, 2)
                self.assertEqual(server.suggested_season_number(show / "Season 3"), 3)
                self.assertEqual(server.suggested_season_number(show / "Season 2 extra"), 3)
                self.assertTrue(server.set_video_season_folder(season_two, True, 3, 42))
                self.assertEqual(server.video_season_metadata(season_two), {"number": 3})
                self.assertEqual(server.suggested_season_number(show / "Season 2 extra"), 2)
                self.assertTrue(server.set_video_season_folder(season_two, False, owner_user_id=42))
                self.assertFalse(server.is_video_season_folder(season_two))
                self.assertTrue(server.set_video_media_folder(show, False, 42))
                self.assertFalse(server.is_video_media_folder(show))
                self.assertGreaterEqual(remove_owner.call_count, 2)

    def test_folder_types_are_exclusive_and_seasons_must_be_inside_a_show(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            music = root / "Music"
            show = root / "Show"
            season = show / "Season 1"
            unrelated = root / "Unrelated"
            for folder in (music, season, unrelated):
                folder.mkdir(parents=True)
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "assign_tree_owner"):
                server.set_playlist_folder(music, True)
                with self.assertRaisesRegex(ValueError, "one media type"):
                    server.set_video_media_folder(music, True)
                with self.assertRaisesRegex(ValueError, "directly inside"):
                    server.set_video_season_folder(unrelated, True, 1)
                server.set_video_media_folder(show, True)
                server.set_video_season_folder(season, True, 1)
                with self.assertRaisesRegex(ValueError, "one media type"):
                    server.set_video_media_folder(season, True)
                nested = show / "Nested Show"
                nested.mkdir()
                with self.assertRaisesRegex(ValueError, "nested inside"):
                    server.set_video_media_folder(nested, True)

    def test_context_menu_groups_folder_markers_under_mark_as(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            show = root / "Show"
            season = show / "Season 1"
            season.mkdir(parents=True)
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "assign_tree_owner"):
                server.set_video_media_folder(show, True)
                menu = server.folder_mark_menu_html(season, "Show/Season 1", "csrf-token")
            self.assertIn('class="menu-mark-group"', menu)
            self.assertIn('class="menu-action-button menu-mark-toggle"', menu)
            self.assertIn('aria-expanded="false">Mark as</button>', menu)
            self.assertIn('class="menu-mark-options" hidden', menu)
            self.assertIn("playlist-setting", menu)
            self.assertIn("video-season-setting", menu)
            self.assertIn("Season number", menu)
            self.assertNotIn("video-media-setting", menu)  # a season cannot also be a show

    def test_show_dashboard_groups_seasons_and_lists_continue_watching(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            show = root / "Example Show"
            season_one = show / "Season 1"
            season_two = show / "Season 2"
            season_one.mkdir(parents=True)
            season_two.mkdir()
            (season_one / "Episode 1.mp4").write_bytes(b"video")
            (season_one / "Episode 2.mp4").write_bytes(b"video")
            (season_two / "Episode 1.mp4").write_bytes(b"video")
            db_path = root / "chat.sqlite3"
            self.make_progress_db(db_path)
            with sqlite3.connect(db_path) as db:
                db.executemany(
                    "INSERT INTO video_watch_progress(user_id,file_path,position,duration,completed,updated_at) VALUES(?,?,?,?,?,?)",
                    [
                        (42, "Example Show/Season 1/Episode 1.mp4", 0, 120, 1, 100),
                        (42, "Example Show/Season 1/Episode 2.mp4", 50, 120, 0, 200),
                    ],
                )
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "CHAT_DB_PATH", db_path), \
                 mock.patch.object(server, "chat_file_enabled", return_value=False), \
                 mock.patch.object(server, "require_chat_file_access"):
                server.set_video_media_folder(show, True)
                server.set_video_season_folder(season_one, True, 1)
                server.set_video_season_folder(season_two, True, 2)
                dashboard = server.video_media_dashboard_html(show, 42)
            for expected in (
                "Example Show", "Season 1", "Season 2", "1 of 3 watched",
                "Continue watching", "Episode 2", "0:50",
            ):
                with self.subTest(expected=expected):
                    self.assertIn(expected, dashboard)
            self.assertNotIn("VIDEO SHOW", dashboard)

    def test_video_progress_is_saved_per_account_and_loaded_from_server(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            show = root / "Show"
            season = show / "Season 1"
            season.mkdir(parents=True)
            episode = season / "Episode 1.mp4"
            episode.write_bytes(b"video")
            db_path = root / "chat.sqlite3"
            self.make_progress_db(db_path)
            with mock.patch.object(server, "ROOT", root), \
                 mock.patch.object(server, "CHAT_DB_PATH", db_path), \
                 mock.patch.object(server, "assign_tree_owner"), \
                 mock.patch.object(server, "require_chat_file_access"), \
                 mock.patch.object(server, "csrf_for", return_value="valid-csrf"):
                server.set_video_media_folder(show, True)
                server.set_video_season_folder(season, True, 1)
                handler = FakeHandler([
                    ("csrf", "valid-csrf"), ("position", "51.5"), ("duration", "120"), ("completed", "0")
                ])
                server.Handler.handle_video_progress_save(
                    handler, {"path": ["Show/Season 1/Episode 1.mp4"]}, "session-token", 42
                )
                self.assertEqual(handler.sent[2], 200)
                with sqlite3.connect(db_path) as db:
                    row = db.execute(
                        "SELECT position,duration,completed FROM video_watch_progress WHERE user_id=42"
                    ).fetchone()
                self.assertEqual(row, (51.5, 120.0, 0))

                get_handler = FakeHandler()
                server.Handler.handle_video_progress_get(
                    get_handler, {"path": ["Show/Season 1/Episode 1.mp4"]}, 42
                )
                payload = json.loads(get_handler.sent[0].decode("utf-8"))
                self.assertEqual(payload["progress"]["position"], 51.5)
                self.assertFalse(payload["progress"]["completed"])

    def test_video_navigation_continues_across_season_boundaries(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            show = root / "Show"
            season_one = show / "Season 1"
            season_two = show / "Season 2"
            season_one.mkdir(parents=True)
            season_two.mkdir()
            first = season_one / "Episode 1.mp4"
            last = season_one / "Episode 2.mp4"
            next_episode = season_two / "Episode 1.mp4"
            for episode in (first, last, next_episode):
                episode.write_bytes(b"video")
            with mock.patch.object(server, "ROOT", root),                  mock.patch.object(server, "url_for", side_effect=lambda relative, suffix: "/" + relative + suffix):
                server.set_video_media_folder(show, True)
                server.set_video_season_folder(season_one, True, 1)
                server.set_video_season_folder(season_two, True, 2)
                neighbors = server.video_neighbors(last)
            self.assertIn("next_url", neighbors)
            self.assertTrue(neighbors["next_url"].endswith("Show/Season 2/Episode 1.mp4/preview"))
            self.assertEqual(neighbors["next_title"], "Season 2 · Episode 1.mp4")

    def test_progress_follows_renamed_or_moved_folders_and_is_removed_on_delete(self):
        with tempfile.TemporaryDirectory() as temporary:
            db_path = Path(temporary) / "chat.sqlite3"
            self.make_progress_db(db_path)
            with sqlite3.connect(db_path) as db:
                db.executemany(
                    "INSERT INTO video_watch_progress(user_id,file_path,position,duration,completed,updated_at) VALUES(?,?,?,?,?,?)",
                    [
                        (42, "Old Show/Season 1/Episode.mp4", 35, 100, 0, 20),
                        (43, "Old Show/Season 1/Episode.mp4", 80, 100, 0, 30),
                        (42, "Old Show Extra/Episode.mp4", 10, 100, 0, 10),
                    ],
                )
            with mock.patch.object(server, "CHAT_DB_PATH", db_path):
                server.remap_video_watch_progress("Old Show", "New Show")
                with sqlite3.connect(db_path) as db:
                    moved = db.execute(
                        "SELECT user_id,file_path,position FROM video_watch_progress ORDER BY user_id,file_path"
                    ).fetchall()
                self.assertIn((42, "New Show/Season 1/Episode.mp4", 35.0), moved)
                self.assertIn((43, "New Show/Season 1/Episode.mp4", 80.0), moved)
                self.assertIn((42, "Old Show Extra/Episode.mp4", 10.0), moved)
                server.delete_video_watch_progress("New Show")
                with sqlite3.connect(db_path) as db:
                    remaining = db.execute(
                        "SELECT file_path FROM video_watch_progress ORDER BY file_path"
                    ).fetchall()
                self.assertEqual(remaining, [("Old Show Extra/Episode.mp4",)])

    def test_video_preview_has_authenticated_progress_attributes(self):
        handler = object.__new__(server.Handler)
        body = server.Handler.preview_body(
            handler, "Episode.mp4", "video/mp4", "/media?path=Show/Episode.mp4",
            "/download?path=Show/Episode.mp4", "/Show/", "/stream/start?path=Show/Episode.mp4",
            video_progress_url="/api/video-progress?path=Show%2FEpisode.mp4", video_progress_csrf="csrf-value"
        )
        self.assertIn('data-progress-url="/api/video-progress?path=Show%2FEpisode.mp4"', body)
        self.assertIn('data-progress-csrf="csrf-value"', body)
        self.assertIn('/assets/stream-player.js', body)
        player = (Path(server.__file__).parent / "assets" / "stream-player.js").read_text(encoding="utf-8")
        self.assertIn("loadRemoteProgress", player)
        self.assertIn("saveRemoteProgress", player)
        self.assertIn("Import an older device-local resume point", player)


if __name__ == "__main__":
    unittest.main()
