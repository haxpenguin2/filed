import json
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit

from filed import events as fe

REPO = Path(__file__).resolve().parent.parent


class Host:
    def __init__(self, root):
        self.root = Path(root)
        self.chat_files = set()

    def session_for(self, handler): return handler.session
    def csrf(self, handler): return "tok"
    def display_names(self, ids): return {int(i): "user%d" % int(i) for i in ids}
    def resolve_file(self, rel, uid): return rel if (self.root / rel).is_file() else None
    def is_chat_file(self, rel): return rel in self.chat_files
    def top_bar(self, html): return '<div class="file-browser-top">%s</div>' % html


class Handler:
    def __init__(self, session, path="/", method="GET", accept="text/html", form=""):
        self.session, self.path, self.command = session, path, method
        self.headers = {"Accept": accept, "Content-Type": "application/x-www-form-urlencoded"}
        self.form, self.out = form.encode(), None

    def authenticated(self): return "t" if self.session else None
    def admin_authenticated(self): return None
    def read_body(self, limit=0): return self.form
    def redirect(self, url, headers=None): self.out = ("redirect", url)
    def respond_page(self, title, body, status=200, headers=None): self.out = ("page", status, body)
    def send_bytes(self, data, ctype="", status=200, headers=None): self.out = ("bytes", status, data)
    def send_file(self, path, inline=False): self.out = ("file", str(path))


def user(uid=1, name="alice"):
    return {"uid": uid, "name": name}


class EventsApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        (base / "root" / "a").mkdir(parents=True)
        (base / "root" / "a" / "cat.png").write_text("x")
        (base / "root" / "dog.png").write_text("x")
        ev = base / "events"
        (ev / "file-hunt").mkdir(parents=True)
        for name in ("event.py", "config.json", "files.txt"):
            (ev / "file-hunt" / name).write_text((REPO / "events" / "file-hunt" / name).read_text())
        (ev / "file-hunt" / "files.txt").write_text("cat.png\nDOG.PNG | 3\nmissing.txt\n")
        (ev / "file-hunt" / "config.json").write_text(json.dumps({"duration_seconds": 60, "admins": ["boss"]}))
        (ev / "_template").mkdir()
        (ev / "_template" / "event.py").write_text("raise RuntimeError('must not load')")
        self.host = Host(base / "root")
        self.m = fe.EventManager(ev, base / "data", self.host)
        import sys
        sys.path.insert(0, str(REPO))
        self.m.load()
        self.m.start()
        self.addCleanup(self.m.stop)

    def req(self, session, path, method="GET", form="", accept="text/html"):
        h = Handler(session, path, method, accept, form)
        done = self.m.handle(h, urlsplit(path), method)
        return done, h.out

    def start(self, who=user()):
        return self.req(who, "/events/file-hunt/start", "POST", "csrf=tok")

    def test_template_ignored_and_event_loaded(self):
        self.assertEqual(list(self.m.events), ["file-hunt"])
        self.assertEqual(self.m.errors, {})

    def test_login_required(self):
        _, out = self.req(None, "/events/file-hunt")
        self.assertEqual(out[0], "redirect")

    def test_start_requires_csrf_and_one_play(self):
        _, out = self.req(user(), "/events/file-hunt/start", "POST", "csrf=bad")
        self.assertEqual(out[1], 403)
        _, out = self.start()
        self.assertEqual(out, ("redirect", "/"))
        self.m.end_session(self.m.active[1], "ended")
        _, out = self.start()
        self.assertEqual(out[1], 409)          # one attempt only

    def test_lockdown_and_finding(self):
        self.start()
        self.assertTrue(self.m.is_locked(1))
        for path in ("/chat", "/chat/api", "/vc", "/account", "/hyperlinks/suggest", "/admin"):
            done, out = self.req(user(), path)
            self.assertTrue(done, path)
            self.assertEqual(out[1], 403, path)
        done, out = self.req(user(), "/upload", "POST")
        self.assertEqual(out[1], 403)
        done, out = self.req(user(), "/?path=a")
        self.assertFalse(done)                  # browsing continues normally
        done, out = self.req(user(), "/?chat=chat/chat.txt")
        self.assertTrue(done)
        self.req(user(), "/preview?path=a/cat.png")
        self.req(user(), "/preview?path=a/cat.png")   # twice counts once
        self.req(user(), "/media?path=dog.png")       # embedded media does not count
        s = self.m.active[1]
        self.assertEqual(list(s.data["found"]), ["cat.png"])
        self.req(user(), "/download?path=dog.png")
        self.assertEqual(len(s.data["found"]), 2)
        self.assertIn("2 / 3 found", self.m.hud_markup(1))

    def test_chat_file_blocked_and_other_users_unaffected(self):
        self.start()
        self.host.chat_files.add("a/cat.png")
        done, out = self.req(user(), "/preview?path=a/cat.png")
        self.assertTrue(done)
        self.assertEqual(self.m.active[1].data["found"], {})
        done, _ = self.req(user(2, "bob"), "/chat")
        self.assertFalse(done)

    def test_expiry_scores_and_unlocks(self):
        self.start()
        self.req(user(), "/preview?path=dog.png")
        s = self.m.active[1]
        s.expires_at = time.time() - 1
        self.req(user(), "/preview?path=a/cat.png")   # too late; reaps first
        self.assertFalse(self.m.is_locked(1))
        api = self.m.apis["file-hunt"]
        with api.db() as db:
            row = db.execute("SELECT * FROM runs WHERE user_id=1").fetchone()
        self.assertEqual((row["finished"], row["score"], row["found"]), (1, 3, 1))
        done, out = self.req(user(), "/events/file-hunt")
        self.assertIn("alice", out[2]) if False else self.assertIn("user1", out[2])
        self.assertIn("Your score: 3", out[2])

    def test_state_endpoint(self):
        self.start()
        _, out = self.req(user(), "/events/_state", accept="application/json")
        data = json.loads(out[2])
        self.assertTrue(data["active"])
        self.assertLessEqual(data["remaining"], 60)

    def test_window_closes_and_cuts_off_running(self):
        api = self.m.apis["file-hunt"]
        api.set_window(None, time.time() - 5)
        _, out = self.start()
        self.assertEqual(out[1], 403)           # closed
        api.set_window(None, None)
        self.start()
        api.set_window(None, time.time() + 1000)
        self.assertLessEqual(self.m.active[1].expires_at, time.time() + 61)
        api.set_window(None, time.time() - 1)    # admin moves the end time to now
        self.assertFalse(self.m.is_locked(1))

    def test_window_from_config_and_admin_only_actions(self):
        (self.m.events_dir / "file-hunt" / "config.json").write_text(json.dumps({"closes_at": "2000-01-01T00:00:00+00:00", "admins": ["boss"]}))
        self.assertEqual(self.m.apis["file-hunt"].state(), "closed")
        _, out = self.req(user(), "/events/file-hunt/admin/window", "POST", "csrf=tok&closes_at=2099-01-01T00:00")
        self.assertEqual(out[1], 403)
        _, out = self.req(user(9, "boss"), "/events/file-hunt/admin/window", "POST",
                          "csrf=tok&closes_at=2099-01-01T00:00&tz_offset=0")
        self.assertEqual(out[0], "redirect")
        self.assertEqual(self.m.apis["file-hunt"].state(), "open")   # override beats config

    def test_admin_reset_allows_replay(self):
        self.start()
        self.m.end_session(self.m.active[1], "ended")
        self.req(user(9, "boss"), "/events/file-hunt/admin/reset", "POST", "csrf=tok&user_id=1")
        _, out = self.start()
        self.assertEqual(out, ("redirect", "/"))

    def test_links_from_text(self):
        self.assertEqual(self.m.link_for_path("events/file-hunt"), "/?path=events%2Ffile-hunt")
        self.assertIsNone(self.m.link_for_path("events/nope"))
        self.assertIsNone(self.m.link_for_path("docs/events/file-hunt"))

    def test_sessions_survive_restart(self):
        self.start()
        m2 = fe.EventManager(self.m.events_dir, self.m.data_dir, self.host)
        m2.load()
        self.assertIn(1, m2.active)

    def test_static_path_traversal(self):
        (self.m.events_dir / "file-hunt" / "static").mkdir()
        (self.m.events_dir / "file-hunt" / "secret.txt").write_text("s")
        _, out = self.req(user(), "/events/file-hunt/assets/../secret.txt")
        self.assertEqual(out[1], 404)


class ServerHooksTests(unittest.TestCase):
    def test_server_wiring(self):
        from filed import server
        self.assertEqual(server.chat_safe_next("/events/file-hunt"), "/events/file-hunt")
        self.assertEqual(server.chat_safe_next("//evil.com"), "/preview?path=chat/chat.txt")


if __name__ == "__main__":
    unittest.main()


class EventsFolderTests(unittest.TestCase):
    def test_events_folder_is_created_seeded_once_and_protected(self):
        import tempfile, shutil
        from pathlib import Path
        from filed import events as filed_events
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "files" / "events"
            self.assertFalse(target.exists())
            copied = filed_events.seed_events(target)
            self.assertTrue(target.is_dir())
            self.assertGreaterEqual(copied, 1)
            self.assertTrue((target / "file-hunt" / "event.py").is_file())
            shutil.rmtree(target / "file-hunt")
            self.assertEqual(filed_events.seed_events(target), 0)  # a deleted event stays deleted
            self.assertFalse((target / "file-hunt").exists())
        self.assertTrue(filed_events.events_protected("events/file-hunt/event.py"))
        self.assertFalse(filed_events.events_protected("eventsx/a"))
        self.assertEqual(filed_events.events_url("file-hunt"), "/?path=events%2Ffile-hunt")
