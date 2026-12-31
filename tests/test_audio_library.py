import os
import sqlite3
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import audiotags, server

PNG = b"\x89PNG\r\n\x1a\n" + b"c" * 16


def syncsafe(n):
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def frame(frame_id, text):
    body = b"\x03" + text.encode("utf-8")
    return frame_id.encode() + syncsafe(len(body)) + b"\x00\x00" + body


def mp3(title="", artist="", album="", track="", albumartist="", year="", cover=False):
    frames = [frame(i, v) for i, v in (("TIT2", title), ("TPE1", artist), ("TALB", album), ("TRCK", track),
                                       ("TPE2", albumartist), ("TDRC", year)) if v]
    if cover:
        body = b"\x00image/png\x00\x03\x00" + PNG
        frames.append(b"APIC" + syncsafe(len(body)) + b"\x00\x00" + body)
    payload = b"".join(frames)
    return b"ID3\x04\x00\x00" + syncsafe(len(payload)) + payload + b"\xff\xfb\x90\x00" * 20


class AudioLibraryBase(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "root"
        self.root.mkdir()
        self.db_path = Path(self.temp.name) / "chat.sqlite3"
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE file_owners(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL);
                CREATE TABLE file_preview_settings(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL, updated_at INTEGER NOT NULL);
                CREATE TABLE chat_files(file_id INTEGER PRIMARY KEY, source_path TEXT NOT NULL DEFAULT '', chat_path TEXT NOT NULL DEFAULT '');
                CREATE TABLE chat_messages(message_id INTEGER PRIMARY KEY, chat_path TEXT NOT NULL DEFAULT '');
                CREATE TABLE chat_user_profiles(user_id INTEGER PRIMARY KEY, aboutme_path TEXT NOT NULL DEFAULT '');
                CREATE TABLE chat_file_settings(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL, updated_at INTEGER NOT NULL);
                CREATE TABLE chat_file_access(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL, updated_at INTEGER NOT NULL);
                CREATE TABLE chat_file_members(relative_path TEXT NOT NULL, user_id INTEGER NOT NULL, added_at INTEGER NOT NULL);
            """)
        for patcher in (mock.patch.object(server, "ROOT", self.root),
                        mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
                        mock.patch.object(server, "ensure_chat_user_profile_columns")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def put(self, relative, data):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def seed(self):
        self.put("Music/Band/02 Second.mp3", mp3("Second", "The Band", "Debut", "2/3", year="1999", cover=True))
        self.put("Music/Band/01 First.mp3", mp3("First", "The Band", "Debut", "1/3", year="1999"))
        self.put("Music/Band/03 Third.mp3", mp3("Third", "The Band", "Debut", "3/3", year="1999"))
        self.put("Music/Mix/a.mp3", mp3("Hit A", "Alpha", "Compilation", "1"))
        self.put("Music/Mix/b.mp3", mp3("Hit B", "Beta", "Compilation", "2"))
        self.put("Loose/untagged.mp3", b"\xff\xfb\x90\x00" * 50)

class AudioLibraryTests(AudioLibraryBase):
    def test_library_groups_orders_and_handles_compilations(self):
        self.seed()
        index = server.library_index(1)
        by_album = {(a["artist"], a["album"]): a for a in index["albums"]}
        self.assertEqual(set(by_album), {("The Band", "Debut"), ("Various artists", "Compilation"), ("Unknown artist", "Loose")})
        debut = by_album[("The Band", "Debut")]
        self.assertEqual([t["title"] for t in debut["tracks"]], ["First", "Second", "Third"])
        self.assertEqual(debut["year"], 1999)
        self.assertTrue(debut["cover"].startswith("/cover?"))
        self.assertTrue(all(t["cover"] for t in debut["tracks"]))
        self.assertEqual(by_album[("Unknown artist", "Loose")]["tracks"][0]["title"], "untagged")
        self.assertEqual(index["pending"], 0)

    def test_search_filters_by_tag(self):
        self.seed()
        albums = server.library_index(1)["albums"]
        hits = server.library_filter_albums(albums, "beta compilation")
        self.assertEqual([(a["album"], [t["title"] for t in a["tracks"]]) for a in hits], [("Compilation", ["Hit B"])])
        self.assertEqual(server.library_filter_albums(albums, "nothing-here"), [])

    def test_tags_are_cached_until_the_file_changes(self):
        path = self.put("Music/a.mp3", mp3("One", "A", "X"))
        real = audiotags.read_audio_tags
        with mock.patch.object(audiotags, "read_audio_tags", side_effect=real) as spy:
            server.library_index(1)
            server.library_index(1)
            self.assertEqual(spy.call_count, 1)
            path.write_bytes(mp3("Two", "A", "X") + b"pad")
            os.utime(path, ns=(2_000_000_000_000_000_000, 2_000_000_000_000_000_000))
            titles = [t["title"] for a in server.library_index(1)["albums"] for t in a["tracks"]]
            self.assertEqual(spy.call_count, 2)
            self.assertEqual(titles, ["Two"])

    def test_read_budget_reports_pending_files(self):
        self.seed()
        index = server.library_index(1, time_budget=1e-9)
        self.assertGreater(index["pending"], 0)

    def test_chat_private_and_system_folders_are_excluded(self):
        self.put("Music/ok.mp3", mp3("ok", "A", "B"))
        self.put("Music/secret.mp3", mp3("secret", "A", "B"))
        self.put("Music/chatsong.mp3", mp3("chatsong", "A", "B"))
        self.put("chat/vc/recording.ogg", b"OggS")
        self.put("logs/x.mp3", mp3("log", "A", "B"))
        self.put("Music/video.webm", b"\x1a\x45\xdf\xa3")
        with sqlite3.connect(self.db_path) as db:
            db.execute("INSERT INTO chat_file_access VALUES('Music/secret.mp3', 9, 1)")
            db.execute("INSERT INTO chat_file_settings VALUES('Music/chatsong.mp3', 9, 1)")
        titles = lambda uid: sorted(t["title"] for a in server.library_index(uid)["albums"] for t in a["tracks"])
        self.assertEqual(titles(1), ["ok"])
        self.assertEqual(titles(9), ["ok", "secret"])
        with sqlite3.connect(self.db_path) as db:
            db.execute("INSERT INTO chat_file_members VALUES('Music/secret.mp3', 1, 1)")
        self.assertEqual(titles(1), ["ok", "secret"])

    def test_cache_follows_move_and_delete(self):
        self.put("Music/a.mp3", mp3("One", "A", "X"))
        server.library_index(1)
        server.update_file_owner_prefix(self.root / "Music", self.root / "Old")
        with server.chat_db() as db:
            paths = [r[0] for r in db.execute("SELECT relative_path FROM audio_tag_cache")]
        self.assertEqual(paths, ["Old/a.mp3"])
        server.remove_file_owner_prefix(self.root / "Old")
        with server.chat_db() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM audio_tag_cache").fetchone()[0], 0)

    def test_playlist_uses_tag_titles_and_album_order(self):
        self.seed()
        folder = self.root / "Music" / "Band"
        (folder / ".filed-playlist").write_text("Filed playlist folder v1\n")
        with mock.patch.object(server, "order_directory_entries", side_effect=lambda _d, e: sorted(e, key=lambda p: p.name)), \
             mock.patch.object(server, "chat_file_enabled", return_value=False), \
             mock.patch.object(server, "require_chat_file_access"):
            tracks = server.playlist_audio_tracks(folder, 1)
        self.assertEqual([t["title"] for t in tracks], ["First", "Second", "Third"])
        self.assertEqual(tracks[0]["sub"], "The Band · Debut")
        self.assertEqual(tracks[1]["name"], "02 Second.mp3")
        self.assertTrue(tracks[1]["cover"].startswith("/cover?"))
        self.assertEqual(tracks[0]["cover"], "")
        album = next(item for item in server.library_index(1)["albums"] if item["album"] == "Debut")
        self.assertEqual(tracks[0]["album_id"], album["id"])
        self.assertEqual(tracks[0]["albumartist"], "")
        self.assertEqual(tracks[0]["year"], 1999)


    def test_public_library_track_links_exclude_private_and_chat_files(self):
        self.put("Music/public.mp3", mp3("Public", "A", "Album"))
        self.put("Music/private.mp3", mp3("Private", "A", "Album"))
        self.put("Music/chat.mp3", mp3("Chat", "A", "Album"))
        self.put("logs/hidden.mp3", mp3("Log", "A", "Album"))
        with sqlite3.connect(self.db_path) as db:
            db.execute("INSERT INTO chat_file_access VALUES('Music/private.mp3', 9, 1)")
            db.execute("INSERT INTO chat_file_settings VALUES('Music/chat.mp3', 9, 1)")
        self.assertTrue(server.is_public_library_track("Music/public.mp3"))
        self.assertFalse(server.is_public_library_track("Music/private.mp3"))
        self.assertFalse(server.is_public_library_track("Music/chat.mp3"))
        self.assertFalse(server.is_public_library_track("logs/hidden.mp3"))

    def test_playlist_keeps_folder_order_when_not_every_song_is_numbered(self):
        self.put("P/b.mp3", mp3("B", "A", "X", "1"))
        self.put("P/a.mp3", mp3("A", "A", "X"))
        (self.root / "P" / ".filed-playlist").write_text("x")
        with mock.patch.object(server, "order_directory_entries", side_effect=lambda _d, e: sorted(e, key=lambda p: p.name, reverse=True)), \
             mock.patch.object(server, "chat_file_enabled", return_value=False), \
             mock.patch.object(server, "require_chat_file_access"):
            tracks = server.playlist_audio_tracks(self.root / "P", 1)
        self.assertEqual([t["title"] for t in tracks], ["B", "A"])


class Capture:
    def __init__(self):
        self.sent = None
        self.page = None

    def send_bytes(self, data, content_type="text/html", status=200, headers=None, precompressed=None):
        self.sent = (data, content_type, status, headers)

    def respond_page(self, title, body, status=200, headers=None):
        self.page = (title, body, status)


class LibraryPageTests(AudioLibraryBase):
    def test_cover_route_returns_image_only_for_real_images(self):
        self.seed()
        handler = Capture()
        server.Handler.handle_audio_cover(handler, {"path": ["Music/Band/02 Second.mp3"]}, 1)
        self.assertEqual((handler.sent[1], handler.sent[0]), ("image/png", PNG))
        handler = Capture()
        server.Handler.handle_audio_cover(handler, {"path": ["Music/Band/01 First.mp3"]}, 1)
        self.assertEqual(handler.sent[2], 404)
        handler = Capture()
        server.Handler.handle_audio_cover(handler, {"path": ["../etc/passwd"]}, 1)
        self.assertEqual(handler.sent[2], 404)

    def test_cover_route_respects_private_chats(self):
        self.put("Music/s.mp3", mp3("s", "a", "b", cover=True))
        with sqlite3.connect(self.db_path) as db:
            db.execute("INSERT INTO chat_file_access VALUES('Music/s.mp3', 9, 1)")
        handler = Capture()
        with mock.patch.object(server, "chat_file_access", return_value={"members": {9}}):
            server.Handler.handle_audio_cover(handler, {"path": ["Music/s.mp3"]}, 1)
        self.assertEqual(handler.sent[2], 404)

    def test_library_and_album_pages_render(self):
        self.seed()
        handler = Capture()
        with mock.patch.object(server, "csrf_for", return_value="tok"):
            server.Handler.library_page(handler, "", "", 1, "t")
            html_text = handler.page[1]
            self.assertIn("The Band", html_text)
            self.assertIn("3 songs", html_text)
            self.assertIn('class="library-cover"', html_text)
            album = next(a for a in server.library_index(1)["albums"] if a["album"] == "Debut")
            handler = Capture()
            server.Handler.library_page(handler, "", album["id"], 1, "t")
            self.assertIn("data-playlist-cover", handler.page[1])
            self.assertIn("First", handler.page[1])
            handler = Capture()
            server.Handler.library_page(handler, "", "deadbeef", 1, "t")
            self.assertEqual(handler.page[2], 404)
            handler = Capture()
            server.Handler.library_page(handler, "<script>", "", 1, "t")
            self.assertNotIn("<script>alert", handler.page[1])
            self.assertIn("No songs match", handler.page[1])


if __name__ == "__main__":
    unittest.main()
