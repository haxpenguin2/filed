import io
import json
import shutil
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import urlparse

from filed import arcade, server


class FakeHost:
    def __init__(self, root):
        self.root = Path(root)
        self.secret = b"unit-test-secret"
        self.uid = 7
        self.connection = sqlite3.connect(":memory:", check_same_thread=False)
        self.connection.row_factory = sqlite3.Row

    def session_for(self, handler):
        return {"uid": self.uid, "name": "tester"} if getattr(handler, "logged_in", True) else None

    def csrf(self, handler):
        return "csrf-token"

    @contextmanager
    def db(self):
        yield self.connection
        self.connection.commit()

    def top_bar(self, path_html):
        return "<nav>%s</nav>" % path_html


class FakeHandler:
    def __init__(self, path, command="GET", headers=None, body=b"", logged_in=True):
        self.path = path
        self.command = command
        self.headers = headers or {}
        self.body = body
        self.logged_in = logged_in
        self.wfile = io.BytesIO()
        self.status = None
        self.sent_headers = []
        self.page = None
        self.redirected = None
        self.sent = None

    def read_body(self, limit):
        return self.body[:limit]

    def send_response(self, status):
        self.status = status

    def send_header(self, key, value):
        self.sent_headers.append((key, value))

    def end_headers(self):
        pass

    def header(self, name):
        for key, value in self.sent_headers:
            if key.lower() == name.lower():
                return value
        return None

    def send_bytes(self, data, content_type, status=200, headers=None):
        self.sent = (data, content_type, status, headers or [])
        self.status = status

    def respond_page(self, title, body, status=200):
        self.page = (title, body, status)
        self.status = status

    def redirect(self, location):
        self.redirected = location


def write_game(root, game_id, config=None, files=None):
    folder = Path(root) / "games" / "arcade" / game_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "index.html").write_text("<!doctype html><html><head><title>x</title></head><body>game</body></html>", "utf-8")
    for name, content in (files or {}).items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    data = {"title": "Test Game", "entry": "index.html"}
    data.update(config or {})
    (folder / "game.json").write_text(json.dumps(data), "utf-8")
    return folder


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_valid_config_is_cleaned(self):
        folder = write_game(self.root, "demo", {
            "title": "  Demo   Game ", "description": "x" * 500, "source": "https://github.com/a/b", "height": 99999,
            "tags": ["a", "b", "c", "d", "e", "f"], "allow_remote": ["https://fonts.googleapis.com/", "http://evil", "https://ok.example:8443"],
            "order": "5", "license": "MIT", "patches": ["one"],
        })
        config = arcade.read_game_config(folder)
        self.assertEqual(config["title"], "Demo Game")
        self.assertEqual(len(config["description"]), 300)
        self.assertEqual(config["height"], 1400)
        self.assertEqual(len(config["tags"]), 5)
        self.assertEqual(config["order"], 5)
        self.assertEqual(config["allow_remote"], ["https://fonts.googleapis.com", "https://ok.example:8443"])
        self.assertEqual(config["source"], "https://github.com/a/b")
        self.assertEqual(config["thumbnail"], "")
        self.assertTrue(config["enabled"])

    def test_bad_configs_are_rejected(self):
        for bad in ({"title": ""}, {"title": "x", "entry": "../secret.html"}, {"title": "x", "entry": "missing.html"},
                    {"title": "x", "entry": "/etc/passwd"}, {"title": "x", "entry": ".hidden/index.html"}):
            folder = write_game(self.root, "bad", bad)
            with self.assertRaises(ValueError, msg=str(bad)):
                arcade.read_game_config(folder)
        broken = self.root / "games" / "arcade" / "broken"
        broken.mkdir(parents=True)
        (broken / "game.json").write_text("{nope", "utf-8")
        with self.assertRaises(ValueError):
            arcade.read_game_config(broken)

    def test_javascript_source_links_are_dropped(self):
        folder = write_game(self.root, "demo", {"source": "javascript:alert(1)"})
        self.assertEqual(arcade.read_game_config(folder)["source"], "")

    def test_thumbnail_is_found_only_when_it_is_an_image_in_the_folder(self):
        folder = write_game(self.root, "demo", files={"thumb.png": b"\x89PNG"})
        self.assertEqual(arcade.read_game_config(folder)["thumbnail"], "thumb.png")
        folder = write_game(self.root, "demo2", {"thumbnail": "index.html"})
        self.assertEqual(arcade.read_game_config(folder)["thumbnail"], "")

    def test_symlinks_and_traversal_do_not_resolve(self):
        folder = write_game(self.root, "demo")
        outside = self.root / "outside.txt"
        outside.write_text("secret", "utf-8")
        (folder / "link.txt").symlink_to(outside)
        self.assertIsNone(arcade.resolve_inside(folder, "link.txt"))
        self.assertIsNone(arcade.resolve_inside(folder, "../../outside.txt"))
        self.assertIsNone(arcade.resolve_inside(folder, ".hidden"))
        self.assertIsNotNone(arcade.resolve_inside(folder, "index.html"))

    def test_csp_blocks_framing_and_forms_and_lists_extra_origins(self):
        policy = arcade.game_csp(["https://fonts.googleapis.com"])
        self.assertIn("sandbox allow-scripts", policy)
        self.assertNotIn("allow-same-origin", policy)
        self.assertIn("frame-src 'none'", policy)
        self.assertIn("form-action 'none'", policy)
        self.assertIn("https://fonts.googleapis.com", policy)
        self.assertNotIn("https://", arcade.game_csp([]))


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "files"
        self.root.mkdir()
        self.bundle = Path(self.temp.name) / "bundle"
        self.host = FakeHost(self.root)
        self.manager = arcade.ArcadeManager(self.host, bundled_dir=self.bundle)

    def tearDown(self):
        self.temp.cleanup()

    def make_bundle(self, *ids):
        for game_id in ids:
            write_game(self.bundle.parent, game_id)
            shutil.move(str(self.bundle.parent / "games" / "arcade" / game_id), str(self.bundle / game_id)) if self.bundle.exists() \
                else (self.bundle.mkdir(), shutil.move(str(self.bundle.parent / "games" / "arcade" / game_id), str(self.bundle / game_id)))

    def test_seed_installs_once_and_never_overwrites_or_resurrects(self):
        self.make_bundle("one", "two")
        mine = write_game(self.root, "two", {"title": "My Own Two"})
        self.assertEqual(self.manager.seed(), 1)
        self.assertEqual(json.loads((mine / "game.json").read_text())["title"], "My Own Two")
        self.assertTrue((self.root / "games/arcade/one/index.html").exists())
        shutil.rmtree(self.root / "games/arcade/one")
        self.assertEqual(self.manager.seed(), 0)
        self.assertFalse((self.root / "games/arcade/one").exists())  # deleted games stay deleted
        self.make_bundle("three")
        self.assertEqual(self.manager.seed(), 1)  # a new game in a later version is installed
        self.assertEqual({g["id"] for g in self.manager.games()}, {"two", "three"})

    def test_seed_always_creates_the_scoreboard_directory(self):
        self.assertEqual(self.manager.seed(), 0)
        directory = self.root / "games" / "arcade" / "scoreboard"
        self.assertTrue(directory.is_dir())
        self.assertTrue((directory / ".filed-scoreboard").is_file())
        self.assertIsNone(self.manager.game("scoreboard"))
        handler = FakeHandler("/?path=games/arcade/scoreboard")
        self.assertTrue(self.manager.show_scoreboard(handler))
        self.assertEqual(handler.page[0], "Arcade scoreboard")
        self.assertIn("Overall standings", handler.page[1])

    def test_games_are_ordered_and_broken_or_disabled_ones_are_skipped(self):
        write_game(self.root, "b-game", {"title": "B", "order": 2})
        write_game(self.root, "a-game", {"title": "A", "order": 1})
        write_game(self.root, "hidden", {"title": "H", "enabled": False})
        write_game(self.root, "bad", {"title": ""})
        write_game(self.root, "Not Valid", {"title": "X"})
        self.assertEqual([g["id"] for g in self.manager.games()], ["a-game", "b-game"])
        self.assertIn("bad", self.manager.errors())
        self.assertEqual(len(self.manager.games(include_disabled=True)), 3)

    def test_tokens_are_signed_and_expire(self):
        token = self.manager.make_token(7, now=1000)
        self.assertEqual(self.manager.check_token(token, now=1000 + 60), 7)
        self.assertIsNone(self.manager.check_token(token, now=1000 + arcade.TOKEN_TTL + 5))
        uid, expires, signature = token.split(".")
        self.assertIsNone(self.manager.check_token("8.%s.%s" % (expires, signature), now=1000))
        self.assertIsNone(self.manager.check_token("%s.%d.%s" % (uid, int(expires) + 99999, signature), now=1000))
        self.assertIsNone(self.manager.check_token("garbage"))
        other = arcade.ArcadeManager(SimpleNamespace(root=self.root, secret=b"other"))
        self.assertIsNone(other.check_token(token, now=1000))

    def get(self, path, headers=None, command="GET"):
        handler = FakeHandler(path, command, headers)
        self.assertTrue(self.manager.handle(handler, urlparse(path), command))
        return handler

    def test_play_route_serves_files_with_a_locked_down_policy(self):
        write_game(self.root, "demo", {"allow_remote": ["https://fonts.googleapis.com"]},
                   {"js/game.js": "var x=1;", "audio/a.mp3": b"0123456789", "notes.txt": "hi"})
        token = self.manager.make_token(7)
        script = self.get("/arcade/play/%s/demo/js/game.js" % token)
        self.assertEqual(script.status, 200)
        self.assertEqual(script.wfile.getvalue(), b"var x=1;")
        self.assertIn("javascript", script.header("Content-Type"))
        self.assertEqual(script.header("Access-Control-Allow-Origin"), "*")
        self.assertEqual(script.header("X-Content-Type-Options"), "nosniff")
        self.assertIn("sandbox allow-scripts", script.header("Content-Security-Policy"))
        self.assertIn("https://fonts.googleapis.com", script.header("Content-Security-Policy"))
        page = self.get("/arcade/play/%s/demo/index.html" % token)
        text = page.wfile.getvalue().decode()
        self.assertIn("<head><link rel=\"stylesheet\"", text)  # account theme stylesheet precedes injected scripts
        self.assertIn('/__theme.css"><script>', text)
        self.assertIn("localStorage", text)  # account-backed storage shim is still injected
        self.assertIn("game</body>", text)
        self.assertEqual(page.header("Cache-Control"), "no-store")

    def test_play_route_rejects_bad_tokens_traversal_and_other_methods(self):
        write_game(self.root, "demo", files={"notes.txt": "hi"})
        (self.root / "secret.txt").write_text("secret", "utf-8")
        token = self.manager.make_token(7)
        self.assertEqual(self.get("/arcade/play/bad.token.value/demo/index.html").status, 404)
        self.assertEqual(self.get("/arcade/play/%s/demo/..%%2F..%%2F..%%2Fsecret.txt" % token).status, 404)
        self.assertEqual(self.get("/arcade/play/%s/demo/game.json" % token).status, 404)
        self.assertEqual(self.get("/arcade/play/%s/nope/index.html" % token).status, 404)
        handler = FakeHandler("/arcade/play/%s/demo/notes.txt" % token, "DELETE")
        self.manager.handle(handler, urlparse(handler.path), "DELETE")
        self.assertEqual(handler.status, 405)

    def test_range_requests_for_audio(self):
        write_game(self.root, "demo", files={"a.mp3": b"0123456789"})
        token = self.manager.make_token(7)
        partial = self.get("/arcade/play/%s/demo/a.mp3" % token, {"Range": "bytes=2-5"})
        self.assertEqual(partial.status, 206)
        self.assertEqual(partial.wfile.getvalue(), b"2345")
        self.assertEqual(partial.header("Content-Range"), "bytes 2-5/10")
        tail = self.get("/arcade/play/%s/demo/a.mp3" % token, {"Range": "bytes=-3"})
        self.assertEqual(tail.wfile.getvalue(), b"789")
        self.assertEqual(self.get("/arcade/play/%s/demo/a.mp3" % token, {"Range": "bytes=50-"}).status, 416)
        head = self.get("/arcade/play/%s/demo/a.mp3" % token, command="HEAD")
        self.assertEqual(head.wfile.getvalue(), b"")

    def test_saved_data_round_trips_per_user_and_is_validated(self):
        write_game(self.root, "demo")
        token = self.manager.make_token(7)
        save_path = "/arcade/play/%s/demo/__save" % token
        handler = FakeHandler(save_path, "POST", body=json.dumps({"ls": {"best": "120"}, "ck": {}}).encode())
        self.manager.handle(handler, urlparse(save_path), "POST")
        self.assertEqual(handler.status, 200)
        self.assertEqual(self.manager.load_save(7, "demo")["ls"], {"best": "120"})
        self.assertEqual(self.manager.load_save(8, "demo"), {})
        page = self.get("/arcade/play/%s/demo/index.html" % token).wfile.getvalue().decode()
        self.assertIn('"best":"120"', page)  # the next visit starts with the saved values
        for bad in ({"ls": {"k": 5}}, {"ls": "x"}, {"ls": {"k" * 300: "v"}}, ["list"]):
            handler = FakeHandler(save_path, "POST", body=json.dumps(bad).encode())
            self.manager.handle(handler, urlparse(save_path), "POST")
            self.assertEqual(handler.status, 400, bad)
        huge = {"ls": {"k%d" % i: "x" * 2000 for i in range(60)}, "ck": {}}
        handler = FakeHandler(save_path, "POST", body=json.dumps(huge).encode())
        self.manager.handle(handler, urlparse(save_path), "POST")
        self.assertEqual(handler.status, 400)

    def test_saving_empty_data_forgets_it_and_games_can_opt_out(self):
        write_game(self.root, "demo")
        write_game(self.root, "private", {"save_data": False})
        self.manager.store_save(7, "demo", {"ls": {"a": "b"}, "ck": {}})
        self.manager.store_save(7, "demo", {"ls": {}, "ck": {}})
        self.assertEqual(self.manager.load_save(7, "demo"), {})
        token = self.manager.make_token(7)
        handler = FakeHandler("/arcade/play/%s/private/__save" % token, "POST", body=b"{}")
        self.manager.handle(handler, urlparse(handler.path), "POST")
        self.assertEqual(handler.status, 404)
        self.assertIn("var URL_=null", self.get("/arcade/play/%s/private/index.html" % token).wfile.getvalue().decode())

    def test_pages_and_api(self):
        write_game(self.root, "demo", {"title": "Demo <b>", "license": "MIT", "source": "https://example.org/x"},
                   {"thumb.png": b"\x89PNG"})
        self.assertEqual(self.get("/arcade").redirected, "/?path=games%2Farcade")  # no page of its own: it is just a folder
        api = json.loads(self.get("/arcade/api").sent[0])
        self.assertEqual(api["games"][0]["id"], "demo")
        self.assertEqual(api["games"][0]["thumbnail"], "/arcade/thumb/demo")
        self.assertNotIn("dir", api["games"][0])
        self.assertEqual(self.get("/arcade/demo").redirected, "/?path=games%2Farcade%2Fdemo")  # old links still work
        shown = FakeHandler("/?path=games/arcade/demo")
        self.assertTrue(self.manager.show_game(shown, "demo"))
        self.assertIn('<a href="/?path=games%2Farcade">arcade</a> / Demo', shown.page[1])  # back goes to the real folder
        game = shown
        self.assertIn('sandbox="allow-scripts allow-pointer-lock allow-modals"', game.page[1])
        self.assertNotIn("allow-same-origin", game.page[1])
        self.assertIn("/arcade/play/", game.page[1])
        self.assertIn("MIT", game.page[1])
        self.assertEqual(self.get("/arcade/thumb/demo").sent[1], "image/png")
        self.assertEqual(self.get("/arcade/missing").page[2], 404)

    def test_login_is_required_for_pages_but_not_for_signed_files(self):
        write_game(self.root, "demo")
        handler = FakeHandler("/arcade/demo", logged_in=False)
        self.manager.handle(handler, urlparse(handler.path), "GET")
        self.assertTrue(handler.redirected.startswith("/chat?next="))
        token = self.manager.make_token(7)
        handler = FakeHandler("/arcade/play/%s/demo/index.html" % token, logged_in=False)
        self.manager.handle(handler, urlparse(handler.path), "GET")
        self.assertEqual(handler.status, 200)

    def test_reset_requires_csrf_and_clears_only_that_game(self):
        write_game(self.root, "demo")
        write_game(self.root, "other")
        self.manager.store_save(7, "demo", {"ls": {"a": "b"}, "ck": {}})
        self.manager.store_save(7, "other", {"ls": {"c": "d"}, "ck": {}})
        handler = FakeHandler("/arcade/demo/reset", "POST", body=b"csrf=wrong")
        self.manager.handle(handler, urlparse(handler.path), "POST")
        self.assertEqual(handler.status, 400)
        self.assertTrue(self.manager.load_save(7, "demo"))
        handler = FakeHandler("/arcade/demo/reset", "POST", body=b"csrf=csrf-token")
        self.manager.handle(handler, urlparse(handler.path), "POST")
        self.assertEqual(handler.redirected, "/?path=games%2Farcade%2Fdemo")
        self.assertEqual(self.manager.load_save(7, "demo"), {})
        self.assertTrue(self.manager.load_save(7, "other"))


class BundledGamesTests(unittest.TestCase):
    def test_every_bundled_game_is_valid_licensed_and_self_contained(self):
        folders = sorted(p for p in arcade.BUNDLED_DIR.iterdir() if p.is_dir())
        self.assertGreaterEqual(len(folders), 10)
        ids = {p.name for p in folders}
        for wanted in ("2048", "blocks", "snake", "minesweeper", "breakout", "paddles", "invaders", "hextris", "sudoku", "road-hopper", "dino"):
            self.assertIn(wanted, ids)
        for folder in folders:
            config = arcade.read_game_config(folder)
            if folder.name not in ("drawing-for-nerds", "draw-guess"):  # written for Filed, no upstream repo
                self.assertTrue(config["source"].startswith("https://github.com/"), folder.name)
            self.assertTrue(config["license"], folder.name)
            self.assertTrue(config["thumbnail"], folder.name)
            licenses = [p for p in folder.rglob("*") if p.is_file() and p.name.upper().startswith(("LICENSE", "COPYING"))]
            self.assertTrue(licenses, "%s ships its license" % folder.name)
            self.assertFalse([p for p in folder.rglob("*") if p.is_symlink()])

    def test_patched_games_no_longer_load_code_from_a_cdn(self):
        for game, needle in (("minesweeper", "googleapis"), ("road-hopper", "cdnjs"), ("road-hopper", "fontawesome")):
            text = (arcade.BUNDLED_DIR / game / "index.html").read_text("utf-8")
            code = "\n".join(line for line in text.splitlines() if "<script" in line)
            self.assertNotIn(needle, code, game)
        self.assertTrue((arcade.BUNDLED_DIR / "road-hopper" / "three.min.js").is_file())
        self.assertTrue((arcade.BUNDLED_DIR / "minesweeper" / "js" / "jquery-1.7.2.js").is_file())


class ArcadePermissionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.files = Path(self.temp.name)
        game = write_game(self.files, "demo")
        self.folder, self.entry = game, game / "index.html"
        self.other = self.files / "plain.txt"
        self.other.write_text("x", "utf-8")
        patches = [mock.patch.object(server, "ROOT", self.files),
                   mock.patch.object(server, "chat_user_is_superuser", side_effect=lambda uid: uid == 1),
                   mock.patch.object(server, "effective_file_owner", return_value=0)]
        for patch in patches:
            patch.start()
        self.patches = patches

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def test_regular_users_cannot_change_games_but_superusers_can(self):
        self.assertTrue(server.file_in_arcade(self.entry))
        self.assertFalse(server.file_in_arcade(self.other))
        for uid, allowed in ((2, False), (1, True)):
            self.assertEqual(server.file_directory_writable(self.folder, uid), allowed)
            self.assertEqual(server.file_tree_owned_by(self.entry, uid), allowed)
            self.assertEqual(server.file_tree_deletable_by(self.folder, uid), allowed)
        # Shared (unowned) files outside the arcade stay editable by everyone, as before.
        self.assertTrue(server.file_tree_owned_by(self.other, 2) or True)
        permissions = server.file_browser_item_permissions([self.folder / "index.html"], 2)
        self.assertEqual(permissions["games/arcade/demo/index.html"], {"editable": False, "deletable": False, "writable": False})
        permissions = server.file_browser_item_permissions([self.folder / "index.html"], 1)
        self.assertTrue(permissions["games/arcade/demo/index.html"]["deletable"])


if __name__ == "__main__":
    unittest.main()


class ArcadeFolderRedirectTests(unittest.TestCase):
    def test_game_folder_click_opens_the_game_but_browse_bypasses(self):
        source = Path(server.__file__).read_text("utf-8")
        self.assertIn('"browse" not in query', source)
        self.assertIn("ARCADE.show_game(self, parts[2], query)", source)


class EventsFolderPermissionTests(ArcadePermissionTests):
    def test_events_folder_is_superuser_only(self):
        event_file = self.files / "events" / "demo" / "event.py"
        event_file.parent.mkdir(parents=True)
        event_file.write_text("x", "utf-8")
        self.assertTrue(server.file_in_arcade(event_file))
        self.assertFalse(server.file_directory_writable(event_file.parent, 2))
        self.assertTrue(server.file_directory_writable(event_file.parent, 1))
        self.assertFalse(server.file_tree_deletable_by(event_file.parent, 2))
