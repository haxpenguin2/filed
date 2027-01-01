import email.message
import io
import json
import sqlite3
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from filed import server
from filed import sync as filed_sync

SECRET = "21" * 32


def make_manager_config(node_id, role, peer_id, url):
    return filed_sync.validate_config({
        "enabled": True,
        "role": role,
        "node_id": node_id,
        "shared_secret": SECRET,
        "allow_insecure_http": True,
        "peers": [{"id": peer_id, "url": url}],
    })


def make_chat_db(path):
    with sqlite3.connect(str(path)) as db:
        db.execute("CREATE TABLE chat_messages(message_id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT)")
        db.execute("CREATE TABLE chat_files(file_id TEXT PRIMARY KEY, name TEXT)")
        db.commit()


class SyncConfigTests(unittest.TestCase):
    def base(self, **overrides):
        raw = {
            "enabled": True,
            "role": "primary",
            "node_id": "node-a",
            "shared_secret": SECRET,
            "peers": [{"id": "node-b", "url": "https://node-b.example.ts.net"}],
        }
        raw.update(overrides)
        return raw

    def test_accepts_minimal_config(self):
        config = filed_sync.validate_config(self.base())
        self.assertEqual(config["role"], "primary")
        self.assertEqual(len(config["secret"]), 32)
        self.assertEqual(config["peers"][0]["id"], "node-b")

    def test_rejects_bad_values(self):
        cases = [
            self.base(enabled=False),
            self.base(role="mirror"),
            self.base(node_id="Node A"),
            self.base(shared_secret="00"),
            self.base(peers=[]),
            self.base(peers=[{"id": "node-a", "url": "https://x.example.ts.net"}]),
            self.base(peers=[{"id": "node-b", "url": "https://node-b.example.ts.net/path"}]),
            self.base(peers=[{"id": "node-b", "url": "http://node-b.example.ts.net"}]),
        ]
        for raw in cases:
            with self.subTest(raw=raw):
                with self.assertRaises(filed_sync.SyncConfigError):
                    filed_sync.validate_config(raw)

    def test_rejects_symlink_config(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "real.json"
            target.write_text("{}")
            link = Path(temp) / "link.json"
            link.symlink_to(target)
            with self.assertRaises(filed_sync.SyncConfigError):
                filed_sync.load_config(link)

    def test_missing_config_disables_sync(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertIsNone(filed_sync.load_config(Path(temp) / "absent.json"))


class SyncServerHarness:
    """Two SyncManagers talking over real localhost HTTP, like production."""

    def __init__(self, test):
        self.test = test
        self.base = Path(test._sync_tmp.name)
        self.managers = {}
        self.servers = []

    def setup(self):
        for name in ("a", "b"):
            (self.base / name / "public").mkdir(parents=True)
            (self.base / name / "chat").mkdir(parents=True)
            (self.base / name / "site").mkdir(parents=True)
            make_chat_db(self.base / name / "chat" / "chat.sqlite3")
        self.servers = []
        self.managers = {}
        ports = {}
        for name in ("a", "b"):
            server_obj = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(self))
            server_obj.manager_ref = self
            threading.Thread(target=server_obj.serve_forever, daemon=True).start()
            self.servers.append(server_obj)
            ports[name] = server_obj.server_port
        self.managers["a"] = filed_sync.SyncManager(
            make_manager_config("node-a", "primary", "node-b", "http://127.0.0.1:%d" % ports["b"]),
            self.base / "a" / "public", self.base / "a" / "chat", self.base / "a" / "site")
        self.managers["b"] = filed_sync.SyncManager(
            make_manager_config("node-b", "standby", "node-a", "http://127.0.0.1:%d" % ports["a"]),
            self.base / "b" / "public", self.base / "b" / "chat", self.base / "b" / "site")
        for manager in self.managers.values():
            for peer in manager.config["peers"]:
                peer_id = peer["id"]
                peer["url"] = "http://127.0.0.1:%d" % (ports["a"] if peer_id == "node-a" else ports["b"])
            manager.peers = {p["id"]: {"url": p["url"], "manifest": {}, "tombstones": {},
                                       "last_contact": 0.0, "failures": 0, "chat_sha": ""}
                             for p in manager.config["peers"]}

    def teardown(self):
        for server_obj in self.servers:
            server_obj.shutdown()

    def manager(self, node):
        return self.managers[node]

    def files(self, node):
        return self.base / node / "public"

    def chat(self, node):
        return self.base / node / "chat"

    def site(self, node):
        return self.base / node / "site"


class _SyncRequestHandler(BaseHTTPRequestHandler):
    def _dispatch(self, method):
        harness = self.server.manager_ref
        manager = harness.managers["a"] if self.server.server_port == harness.port_a else harness.managers["b"]
        parsed = urlsplit(self.path)
        try:
            if method == "GET":
                result = manager.serve_get(self, parsed.path, parsed.query)
            else:
                result = manager.serve_post(self, parsed.path, parsed.query)
        except filed_sync.SyncConfigError:
            self.send_response(400)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        except Exception:
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if result is None:
            return
        status, content_type, body = result
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def log_message(self, *args):
        pass


def _make_handler(harness):
    class Bound(_SyncRequestHandler):
        pass
    return Bound


class SyncRoundTripTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._sync_tmp = tempfile.TemporaryDirectory()
        cls.harness = SyncServerHarness(cls)
        cls.harness.setup()
        cls.harness.port_a = cls.harness.servers[0].server_port
        cls.harness.port_b = cls.harness.servers[1].server_port

    @classmethod
    def tearDownClass(cls):
        cls.harness.teardown()
        cls._sync_tmp.cleanup()

    def setUp(self):
        # each test starts from the same seeded state
        a_files = self.harness.files("a")
        (a_files / "movies").mkdir(exist_ok=True)
        (a_files / "movies" / "clip.mp4").write_bytes(b"clip-data")
        (a_files / "notes.txt").write_text("shared note")

    def test_files_sync_both_ways(self):
        self.harness.manager("b").round_peer("node-a")
        self.assertEqual(self.harness.files("b").joinpath("movies/clip.mp4").read_bytes(), b"clip-data")
        self.harness.files("b").joinpath("from-b.bin").write_bytes(b"peer-write")
        self.harness.manager("a").round_peer("node-b")
        self.assertEqual(self.harness.files("a").joinpath("from-b.bin").read_bytes(), b"peer-write")
        # a second round changes nothing
        stamp = self.harness.files("b").joinpath("notes.txt").stat().st_mtime_ns
        self.harness.manager("b").round_peer("node-a")
        self.assertEqual(self.harness.files("b").joinpath("notes.txt").stat().st_mtime_ns, stamp)

    def test_site_assets_sync_both_ways(self):
        # favicon and site files live outside the public tree; they must reach
        # every node so branding and site assets match everywhere
        (self.harness.site("a") / "favicon.png").write_bytes(b"png-data")
        (self.harness.site("a") / "games.json").write_text('{"games": []}')
        self.harness.manager("b").round_peer("node-a")
        self.assertEqual(self.harness.site("b").joinpath("favicon.png").read_bytes(), b"png-data")
        self.assertEqual(self.harness.site("b").joinpath("games.json").read_text(), '{"games": []}')
        self.harness.site("b").joinpath("extra.css").write_text("body{}")
        self.harness.manager("a").round_peer("node-b")
        self.assertEqual(self.harness.site("a").joinpath("extra.css").read_text(), "body{}")
        # site deletes propagate like portal files
        (self.harness.site("a") / "games.json").unlink()
        self.harness.manager("a").round_peer("node-b")
        self.harness.manager("b").round_peer("node-a")
        self.assertFalse(self.harness.site("b").joinpath("games.json").exists())

    def test_deletes_propagate(self):
        # prime both nodes so the deletion is recorded against a known history
        self.harness.manager("a").round_peer("node-b")
        self.harness.files("a").joinpath("notes.txt").unlink()
        self.harness.manager("a").round_peer("node-b")
        self.harness.manager("b").round_peer("node-a")
        self.assertFalse(self.harness.files("b").joinpath("notes.txt").exists())

    def test_unsigned_requests_are_refused(self):
        url = "http://127.0.0.1:%d/_filed/sync/manifest?scope=files" % self.harness.port_a
        with self.assertRaises(Exception) as caught:
            urlopen(Request(url), timeout=5)
        self.assertEqual(caught.exception.code, 400)

    def test_chat_snapshot_merges_and_never_overwrites(self):
        with sqlite3.connect(str(self.harness.chat("a").joinpath("chat.sqlite3"))) as db:
            db.execute("INSERT INTO chat_messages(message_id, body) VALUES(101, 'from A')")
            db.execute("INSERT INTO chat_messages(message_id, body) VALUES(102, 'second')")
            db.commit()
        standby = self.harness.manager("b")
        self.assertFalse(standby.is_writer())
        added = standby.chat_pull("node-a")
        self.assertEqual(added, 2)
        # idempotent re-pull
        self.assertEqual(standby.chat_pull("node-a"), 0)
        # failback: a row written on the standby lands on the primary
        with sqlite3.connect(str(self.harness.chat("b").joinpath("chat.sqlite3"))) as db:
            db.execute("INSERT INTO chat_messages(message_id, body) VALUES(201, 'written on B')")
            db.commit()
        snapshot = Path(self._sync_tmp.name) / "failback.sqlite3"
        self.harness.manager("b")._snapshot(snapshot)
        self.assertEqual(self.harness.manager("a").merge_snapshot(snapshot), 1)
        with sqlite3.connect(str(self.harness.chat("a").joinpath("chat.sqlite3"))) as db:
            bodies = [row[0] for row in db.execute("SELECT body FROM chat_messages ORDER BY message_id")]
        self.assertIn("written on B", bodies)
        self.assertEqual(bodies.count("from A"), 1)
        snapshot.unlink()

    def test_promote_and_demote(self):
        standby = self.harness.manager("b")
        self.assertTrue(self.harness.manager("a").is_writer())
        self.assertFalse(standby.is_writer())
        standby.promote()
        self.assertTrue(standby.is_writer())
        standby.demote()
        self.assertFalse(standby.is_writer())


class ChatProxyTests(unittest.TestCase):
    """A sync standby forwards /chat and /vc traffic to the primary node."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        (base / "public").mkdir()
        (base / "chat").mkdir()
        make_chat_db(base / "chat" / "chat.sqlite3")
        self.saved_sync = server.SYNC
        self.requests = []
        outer = self

        class Primary(BaseHTTPRequestHandler):
            def do_GET(self):
                self.answer(b"")

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                self.answer(self.rfile.read(length))

            def answer(self, body):
                outer.requests.append((self.command, self.path, dict(self.headers), body))
                if self.path.startswith("/fail502"):
                    self.send_response(502)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                payload = b"primary says hi"
                self.send_response(200)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Set-Cookie", "chat_session=rotated; Path=/")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        self.primary = ThreadingHTTPServer(("127.0.0.1", 0), Primary)
        threading.Thread(target=self.primary.serve_forever, daemon=True).start()
        self.addCleanup(self.primary.server_close)
        self.url = "http://127.0.0.1:%d" % self.primary.server_port

    def tearDown(self):
        server.SYNC = self.saved_sync

    def manager(self, role):
        return filed_sync.SyncManager(
            make_manager_config("node-self", role, "node-primary", self.url),
            Path(self.tmp.name) / "public", Path(self.tmp.name) / "chat")

    def stub(self, method, path, body=b""):
        class Stub:
            pass

        stub = Stub()
        stub.command = method
        stub.path = path
        stub.headers = email.message.Message()
        stub.headers["Cookie"] = "chat_session=abc"
        if body:
            stub.headers["Content-Length"] = str(len(body))
            stub.headers["Content-Type"] = "application/x-www-form-urlencoded"
        stub.rfile = io.BytesIO(body)
        stub.status = None
        stub.sent = []
        stub.wfile = io.BytesIO()
        stub.send_response = lambda status: setattr(stub, "status", status)
        stub.send_header = lambda name, value: stub.sent.append((name, value))
        stub.end_headers = lambda: None
        return stub

    def test_path_matching(self):
        self.assertTrue(server._is_chat_proxy_path("/chat"))
        self.assertTrue(server._is_chat_proxy_path("/chat/send"))
        self.assertTrue(server._is_chat_proxy_path("/vc/api/state"))
        self.assertFalse(server._is_chat_proxy_path("/chatfoo"))
        self.assertFalse(server._is_chat_proxy_path("/"))

    def test_standby_forwards_chat_writes_to_primary(self):
        server.SYNC = self.manager("standby")
        stub = self.stub("POST", "/chat/typing?path=chat%2Fchat.txt", b"csrf=x&typing=1")
        self.assertTrue(server.proxy_chat_request(stub))
        self.assertEqual(stub.status, 200)
        self.assertEqual(stub.wfile.getvalue(), b"primary says hi")
        self.assertIn(("Set-Cookie", "chat_session=rotated; Path=/"), stub.sent)
        method, path, headers, body = self.requests[0]
        self.assertEqual((method, path), ("POST", "/chat/typing?path=chat%2Fchat.txt"))
        self.assertEqual(body, b"csrf=x&typing=1")
        self.assertEqual(headers["Cookie"], "chat_session=abc")
        self.assertEqual(headers["Content-Type"], "application/x-www-form-urlencoded")

    def test_standby_forwards_chat_reads_to_primary(self):
        server.SYNC = self.manager("standby")
        stub = self.stub("GET", "/chat/api?cursor=db%3A20321")
        self.assertTrue(server.proxy_chat_request(stub))
        self.assertEqual(self.requests[0][:2], ("GET", "/chat/api?cursor=db%3A20321"))
        self.assertEqual(self.requests[0][2]["Cookie"], "chat_session=abc")

    def test_primary_and_unconfigured_never_proxy(self):
        server.SYNC = None
        self.assertFalse(server.proxy_chat_request(self.stub("GET", "/chat")))
        server.SYNC = self.manager("primary")
        self.assertFalse(server.proxy_chat_request(self.stub("GET", "/chat")))
        self.assertEqual(self.requests, [])

    def test_promoted_standby_serves_chat_itself(self):
        # own chat root: promote() persists role.json and must not leak into
        # the state dir shared by the other tests in this class
        other_chat = Path(self.tmp.name) / "chat2"
        other_chat.mkdir()
        make_chat_db(other_chat / "chat.sqlite3")
        standby = filed_sync.SyncManager(
            make_manager_config("node-self", "standby", "node-primary", self.url),
            Path(self.tmp.name) / "public", other_chat)
        standby.promote()
        server.SYNC = standby
        self.assertFalse(server.proxy_chat_request(self.stub("GET", "/chat")))
        self.assertEqual(self.requests, [])

    def test_unreachable_primary_falls_back_to_local(self):
        dead = filed_sync.SyncManager(
            make_manager_config("node-standby", "standby", "node-primary", "http://127.0.0.1:1"),
            Path(self.tmp.name) / "public", Path(self.tmp.name) / "chat")
        server.SYNC = dead
        self.assertFalse(server.proxy_chat_request(self.stub("GET", "/chat")))
        self.assertEqual(self.requests, [])

    def test_gateway_error_from_primary_falls_back_to_local(self):
        # The tailscale funnel in front of a stopped primary answers 502
        # itself; the proxy must fall back to local chat instead of copying
        # the gateway error into the browser.
        server.SYNC = self.manager("standby")
        stub = self.stub("GET", "/fail502")
        self.assertFalse(server.proxy_chat_request(stub))
        self.assertIsNone(stub.status)
        self.assertEqual(stub.wfile.getvalue(), b"")


class SyncIntegrationTests(unittest.TestCase):
    def test_setup_sync_without_config_leaves_sync_disabled(self):
        with tempfile.TemporaryDirectory() as temp:
            original = server.SYNC_CONFIG_TEXT
            try:
                server.SYNC_CONFIG_TEXT = str(Path(temp) / "absent.json")
                server.setup_sync()
            finally:
                server.SYNC_CONFIG_TEXT = original
        self.assertIsNone(server.SYNC)

    def test_setup_sync_with_config_builds_manager(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / "files"
            chat = Path(temp) / "chat"
            site = Path(temp) / "site"
            root.mkdir()
            chat.mkdir()
            site.mkdir()
            config_path = Path(temp) / "sync.json"
            config_path.write_text(json.dumps({
                "enabled": True,
                "role": "standby",
                "node_id": "compute",
                "shared_secret": SECRET,
                "peers": [{"id": "servernas", "url": "https://servernas.example.invalid"}],
            }), encoding="utf-8")
            original = (server.SYNC_CONFIG_TEXT, server.ROOT, server.CHAT_ROOT, server.SITE_ROOT,
                        server.SYNC, server.SYNC_ERROR)
            try:
                server.SYNC_CONFIG_TEXT = str(config_path)
                server.ROOT = root
                server.CHAT_ROOT = chat
                server.SITE_ROOT = site
                server.SYNC = None
                server.SYNC_ERROR = ""
                server.setup_sync()
                self.assertIsNotNone(server.SYNC)
                self.assertFalse(server.SYNC.is_writer())
                self.assertEqual(server.SYNC.site_root, site)
                self.assertIn(filed_sync.SCOPE_SITE, server.SYNC.scopes)
            finally:
                (server.SYNC_CONFIG_TEXT, server.ROOT, server.CHAT_ROOT, server.SITE_ROOT,
                 server.SYNC, server.SYNC_ERROR) = original

    def test_setup_sync_with_invalid_config_disables_sync(self):
        with tempfile.TemporaryDirectory() as temp:
            config_path = Path(temp) / "sync.json"
            config_path.write_text('{"enabled": false}', encoding="utf-8")
            original = (server.SYNC_CONFIG_TEXT, server.SYNC, server.SYNC_ERROR)
            try:
                server.SYNC_CONFIG_TEXT = str(config_path)
                server.SYNC = None
                server.SYNC_ERROR = ""
                server.setup_sync()
                self.assertIsNone(server.SYNC)
                self.assertTrue(server.SYNC_ERROR)
            finally:
                server.SYNC_CONFIG_TEXT, server.SYNC, server.SYNC_ERROR = original

    def test_chat_write_paths_are_chat_endpoints(self):
        self.assertIn("/chat/send", server.CHAT_WRITE_PATHS)
        for path in server.CHAT_WRITE_PATHS:
            self.assertTrue(path.startswith("/chat/"), path)

    def test_safe_rel_rejects_traversal(self):
        for bad in ("", "/etc/passwd", "a/../b", "a\\b", "a//b", "a/\x00b"):
            with self.subTest(bad=bad):
                with self.assertRaises(filed_sync.SyncConfigError):
                    filed_sync.SyncManager._safe_rel(bad)
        self.assertEqual(filed_sync.SyncManager._safe_rel("a/b c.mp4"), "a/b c.mp4")


if __name__ == "__main__":
    unittest.main()