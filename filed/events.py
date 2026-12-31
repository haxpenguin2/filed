"""Filed events API.

Filed itself stays unchanged when you add an event. An event is a folder in the
events directory (``events/<slug>/event.py``) that subclasses ``Event``. The host
(this module) provides routing, sign-in, CSRF, per-event storage, an optional
timed "session" that locks a player into the file browser, a side panel (HUD),
and an event window (opens/closes time).  See EVENTS.md.

Standard library only. This module never imports ``filed.server``; the server hands
it a small ``host`` adapter instead, which keeps it testable.
"""
import hmac
import html
import importlib.util
import json
import os
import re
import sqlite3
import sys
import threading
import time
import traceback
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, quote, urlencode, urlparse

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
EVENTS_REL = "events"
BUNDLED_EVENTS_DIR = Path(__file__).resolve().parent.parent / "events"


def events_url(slug=None):
    """Events live at their real folder path, so they are part of the normal file/folder system."""
    return "/?" + urlencode({"path": EVENTS_REL + ("/" + slug if slug else "")})


def events_protected(relative_path):
    """True for paths inside events/: event folders hold code, so only superusers and the admin tab may change them."""
    normalized = str(relative_path or "").replace("\\", "/").strip("/")
    return normalized == EVENTS_REL or normalized.startswith(EVENTS_REL + "/")


def seed_events(target, bundled=None):
    """Create the events folder if it is missing and install the bundled events once.

    A marker file remembers what was installed, so an event you delete stays deleted and
    one you edited is never overwritten."""
    import shutil
    target, bundled = Path(target), Path(bundled or BUNDLED_EVENTS_DIR)
    target.mkdir(parents=True, exist_ok=True)
    marker = target / ".seeded"
    try:
        done = set(json.loads(marker.read_text("utf-8")))
    except (OSError, ValueError, TypeError):
        done = set()
    copied = 0
    if bundled.is_dir() and bundled.resolve() != target.resolve():
        for source in sorted(bundled.iterdir()):
            if not source.is_dir() or source.name.startswith(".") or source.name in done:
                continue
            destination = target / source.name
            if not destination.exists():
                shutil.copytree(source, destination, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"), symlinks=False)
                copied += 1
            done.add(source.name)
    try:
        marker.write_text(json.dumps(sorted(done)), "utf-8")
    except OSError:
        pass
    return copied


EVENT_PATH_RE = re.compile(r"^/events(?:/([a-z0-9][a-z0-9-]{0,39}|_state))?(?:/(.*))?$")

# Paths a player may use during a locked session: the file browser and file viewers only.
DEFAULT_ALLOWED_PATHS = (
    "/", "/preview", "/media", "/download", "/html-preview", "/cover", "/preview/emoji",
    "/stream/", "/book/chapter", "/book/resource", "/api/video-progress", "/api/book-progress",
    "/api/storage-usage", "/presence", "/logout", "/assets/", "/favicon.png", "/favicon.ico",
    "/filed-icon", "/health",
)
CHAT_PATHS = ("/chat", "/vc")


class EventError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class SessionConflict(EventError):
    pass


class EventClosed(EventError):
    pass


class Response:
    def __init__(self, body=b"", content_type="text/html; charset=utf-8", status=200, headers=None,
                 redirect=None, file=None, page_title=None):
        self.body, self.content_type, self.status = body, content_type, status
        self.headers, self.redirect, self.file, self.page_title = headers or [], redirect, file, page_title


def html_response(body, title=None, status=200):
    return Response(body, status=status, page_title=title or "")


def json_response(obj, status=200):
    return Response(json.dumps(obj, separators=(",", ":")).encode("utf-8"),
                    "application/json; charset=utf-8", status, [("Cache-Control", "no-store")])


def redirect_to(url):
    return Response(redirect=url)


class Policy:
    """What a player may do while a session is running."""
    def __init__(self, allow_paths=DEFAULT_ALLOWED_PATHS, allow_chat=False, allow_writes=False):
        self.allow_paths = tuple(allow_paths)
        self.allow_chat = allow_chat
        self.allow_writes = allow_writes

    def allows(self, path):
        for item in self.allow_paths + (CHAT_PATHS if self.allow_chat else ()):
            if path == item or (item.endswith("/") and item != "/" and path.startswith(item)):
                return True
        return False


class User:
    def __init__(self, uid, name, display_name=""):
        self.id, self.name, self.display_name = int(uid), str(name), display_name or str(name)


class Session:
    """A timed run for one player. ``data`` is JSON-able and persisted by ``save()``."""
    def __init__(self, manager, row):
        self._manager = manager
        self.id = row["session_id"]
        self.slug, self.user_id = row["slug"], int(row["user_id"])
        self.started_at, self.expires_at = float(row["started_at"]), float(row["expires_at"])
        self.ended_at, self.end_reason = row["ended_at"], row["end_reason"]
        try:
            self.data = json.loads(row["data"] or "{}")
        except ValueError:
            self.data = {}

    def remaining(self, now=None):
        return max(0.0, self.expires_at - (time.time() if now is None else now))

    def save(self):
        self._manager._save_session(self)


class Request:
    def __init__(self, api, handler, method, sub, query, user, is_admin, csrf, session):
        self.api, self.handler, self.method, self.sub = api, handler, method, sub
        self.query, self.user, self.is_admin, self.csrf, self.session = query, user, is_admin, csrf, session
        self.form, self.body = {}, b""

    def get(self, name, default=""):
        for source in (self.form, self.query):
            if source.get(name):
                return source[name][0]
        return default

    def check_csrf(self):
        supplied = self.get("csrf") or self.handler.headers.get("X-CSRF-Token", "")
        if not self.csrf or not hmac.compare_digest(str(supplied), self.csrf):
            raise EventError("Invalid request token", 403)

    def csrf_field(self):
        return '<input type="hidden" name="csrf" value="%s">' % html.escape(self.csrf, quote=True)


class Event:
    """Subclass this in events/<slug>/event.py. Every method is optional."""
    slug = ""            # defaults to the folder name
    title = ""
    description = ""
    public = False       # True: signed-out visitors may open the pages

    def setup(self, api): pass
    def home(self, req): return None
    def handle(self, req): return None
    def session_policy(self, session): return Policy()
    def allow_request(self, api, session, method, path, query): return None   # None = use the policy
    def on_session_start(self, api, session): pass
    def on_file_open(self, api, session, relative_path, kind): pass            # kind: preview | download
    def on_session_end(self, api, session, reason): pass                       # expired | ended | admin
    def hud(self, api, session): return ""


class EventAPI:
    def __init__(self, manager, slug, directory):
        self._m = manager
        self.slug, self.dir = slug, directory
        self.root = manager.host.root
        self._config, self._config_mtime = {}, None

    @property
    def config(self):
        """config.json from the event folder, re-read when it changes."""
        path = self.dir / "config.json"
        try:
            mtime = path.stat().st_mtime_ns
        except OSError:
            return {}
        if mtime != self._config_mtime:
            try:
                self._config = json.loads(path.read_text("utf-8"))
                if not isinstance(self._config, dict):
                    self._config = {}
            except (OSError, ValueError):
                self._config = {}
            self._config_mtime = mtime
        return self._config

    @contextmanager
    def db(self):
        con = sqlite3.connect(str(self._m.data_dir / (self.slug + ".sqlite3")), timeout=20)
        con.row_factory = sqlite3.Row
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    def url(self, sub=""):
        return ("/events/" + self.slug + "/" + sub.lstrip("/")) if sub else events_url(self.slug)

    def now(self): return time.time()
    def display_name(self, uid): return self._m.host.display_names([uid]).get(int(uid), "")
    def display_names(self, uids): return self._m.host.display_names(list(uids))
    def log(self, message): print("Filed event %s: %s" % (self.slug, message), file=sys.stderr, flush=True)

    # ---- event window (opens/closes) -------------------------------------------------
    def window(self):
        return self._m.window(self.slug)

    def set_window(self, opens_at=None, closes_at=None):
        self._m.set_window(self.slug, opens_at, closes_at)

    def state(self):
        """'upcoming', 'open' or 'closed'."""
        opens, closes = self.window()
        now = time.time()
        if opens and now < opens: return "upcoming"
        if closes and now >= closes: return "closed"
        return "open"

    # ---- sessions --------------------------------------------------------------------
    def start_session(self, user, duration, data=None):
        return self._m.start_session(self.slug, user, duration, data or {})

    def end_session(self, session, reason="ended"):
        self._m.end_session(session, reason)

    def active_session(self, user_id):
        s = self._m.active.get(int(user_id))
        return s if s and s.slug == self.slug else None

    def active_count(self):
        return sum(1 for s in list(self._m.active.values()) if s.slug == self.slug)

    def is_admin_name(self, name):
        return self._m.is_admin_name(self.slug, name)


def parse_time(value):
    """Accept epoch seconds or an ISO-8601 string (naive = server local time)."""
    if value in (None, "", 0):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    return dt.timestamp()


class EventManager:
    def __init__(self, events_dir, data_dir, host):
        self.events_dir, self.data_dir, self.host = Path(events_dir), Path(data_dir), host
        self.events, self.apis, self.errors = {}, {}, {}
        self.active = {}                 # user_id -> Session
        self.lock = threading.RLock()
        self.stop_flag = threading.Event()
        self.thread = None
        self.env_admins = {n.strip().casefold() for n in os.environ.get("FILED_EVENT_ADMINS", "").split(",") if n.strip()}
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    # ---- storage ---------------------------------------------------------------------
    def _con(self):
        con = sqlite3.connect(str(self.data_dir / "events.sqlite3"), timeout=20)
        con.row_factory = sqlite3.Row
        return con

    def _init_db(self):
        con = self._con()
        try:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS event_sessions(
                    session_id INTEGER PRIMARY KEY AUTOINCREMENT, slug TEXT NOT NULL, user_id INTEGER NOT NULL,
                    started_at REAL NOT NULL, expires_at REAL NOT NULL, ended_at REAL, end_reason TEXT,
                    data TEXT NOT NULL DEFAULT '{}');
                CREATE INDEX IF NOT EXISTS event_sessions_open ON event_sessions(ended_at, user_id);
                CREATE TABLE IF NOT EXISTS event_window(
                    slug TEXT PRIMARY KEY, opens_at REAL, closes_at REAL, overridden INTEGER NOT NULL DEFAULT 0);
            """)
            con.commit()
        finally:
            con.close()

    # ---- loading ---------------------------------------------------------------------
    def load(self):
        if not self.events_dir.is_dir():
            return
        for directory in sorted(self.events_dir.iterdir()):
            if not directory.is_dir() or directory.name.startswith(("_", ".")) or not (directory / "event.py").is_file():
                continue
            slug = directory.name
            try:
                if not SLUG_RE.match(slug):
                    raise ValueError("folder name must be lowercase letters, digits and dashes")
                spec = importlib.util.spec_from_file_location(
                    "filed_event_" + slug.replace("-", "_"), directory / "event.py",
                    submodule_search_locations=[str(directory)])
                module = importlib.util.module_from_spec(spec)
                sys.modules[spec.name] = module
                spec.loader.exec_module(module)
                found = getattr(module, "EVENT", None)
                if found is None:
                    subs = [v for v in vars(module).values() if isinstance(v, type) and issubclass(v, Event)
                            and v is not Event and v.__module__ == module.__name__]
                    if len(subs) != 1:
                        raise ValueError("define exactly one Event subclass (or set EVENT)")
                    found = subs[0]
                event = found() if isinstance(found, type) else found
                event.slug = slug
                event.title = event.title or slug
                api = EventAPI(self, slug, directory)
                self.events[slug], self.apis[slug] = event, api
                event.setup(api)
            except Exception as exc:
                self.errors[slug] = "%s: %s" % (type(exc).__name__, exc)
                self.events.pop(slug, None)
                traceback.print_exc()
                print("Filed event %s failed to load: %s" % (slug, exc), file=sys.stderr, flush=True)
        self._restore_sessions()

    def start(self):
        self.reap()
        self.thread = threading.Thread(target=self._reaper, name="filed-events", daemon=True)
        self.thread.start()

    def stop(self):
        self.stop_flag.set()

    def _reaper(self):
        while not self.stop_flag.wait(1.0):
            try:
                self.reap()
            except Exception:
                traceback.print_exc()

    # ---- event window ----------------------------------------------------------------
    def window(self, slug):
        con = self._con()
        try:
            row = con.execute("SELECT opens_at,closes_at,overridden FROM event_window WHERE slug=?", (slug,)).fetchone()
        finally:
            con.close()
        if row and row["overridden"]:
            return row["opens_at"], row["closes_at"]
        cfg = self.apis[slug].config if slug in self.apis else {}
        try:
            return parse_time(cfg.get("opens_at")), parse_time(cfg.get("closes_at"))
        except (ValueError, TypeError):
            return None, None

    def set_window(self, slug, opens_at, closes_at):
        con = self._con()
        try:
            con.execute("INSERT INTO event_window(slug,opens_at,closes_at,overridden) VALUES(?,?,?,1) "
                        "ON CONFLICT(slug) DO UPDATE SET opens_at=excluded.opens_at, closes_at=excluded.closes_at, overridden=1",
                        (slug, opens_at, closes_at))
            con.commit()
        finally:
            con.close()
        self.reap()   # a new, earlier end time takes effect straight away

    def clear_window_override(self, slug):
        con = self._con()
        try:
            con.execute("DELETE FROM event_window WHERE slug=?", (slug,))
            con.commit()
        finally:
            con.close()

    def is_admin_name(self, slug, name):
        names = set(self.env_admins)
        cfg = self.apis[slug].config if slug in self.apis else {}
        names |= {str(n).casefold() for n in cfg.get("admins", []) if n}
        return str(name).casefold() in names

    # ---- sessions --------------------------------------------------------------------
    def _restore_sessions(self):
        con = self._con()
        try:
            rows = con.execute("SELECT * FROM event_sessions WHERE ended_at IS NULL").fetchall()
        finally:
            con.close()
        with self.lock:
            for row in rows:
                if row["slug"] in self.events:
                    self.active[int(row["user_id"])] = Session(self, row)

    def _save_session(self, session):
        con = self._con()
        try:
            con.execute("UPDATE event_sessions SET data=? WHERE session_id=?",
                        (json.dumps(session.data, separators=(",", ":")), session.id))
            con.commit()
        finally:
            con.close()

    def start_session(self, slug, user, duration, data):
        api = self.apis[slug]
        now = time.time()
        opens, closes = self.window(slug)
        if (opens and now < opens) or (closes and now >= closes):
            raise EventClosed("This event is not open right now.", 403)
        expires = now + float(duration)
        if closes:
            expires = min(expires, closes)
        with self.lock:
            if user.id in self.active:
                raise SessionConflict("You already have an event running.", 409)
            con = self._con()
            try:
                cur = con.execute("INSERT INTO event_sessions(slug,user_id,started_at,expires_at,data) VALUES(?,?,?,?,?)",
                                  (slug, user.id, now, expires, json.dumps(data, separators=(",", ":"))))
                con.commit()
                row = con.execute("SELECT * FROM event_sessions WHERE session_id=?", (cur.lastrowid,)).fetchone()
            finally:
                con.close()
            session = Session(self, row)
            self.active[user.id] = session
        try:
            self.events[slug].on_session_start(api, session)
        except Exception:
            self.end_session(session, "error")
            raise
        return session

    def end_session(self, session, reason="ended"):
        with self.lock:
            if session.ended_at is not None:
                return
            session.ended_at, session.end_reason = time.time(), reason
            if self.active.get(session.user_id) is session:
                del self.active[session.user_id]
            con = self._con()
            try:
                con.execute("UPDATE event_sessions SET ended_at=?, end_reason=?, data=? WHERE session_id=?",
                            (session.ended_at, reason, json.dumps(session.data, separators=(",", ":")), session.id))
                con.commit()
            finally:
                con.close()
        event = self.events.get(session.slug)
        if event:
            try:
                event.on_session_end(self.apis[session.slug], session, reason)
            except Exception:
                traceback.print_exc()

    def reap(self):
        now = time.time()
        for session in list(self.active.values()):
            closes = self.window(session.slug)[1] if session.slug in self.apis else None
            if session.expires_at <= now:
                self.end_session(session, "expired")
            elif closes and closes <= now:
                self.end_session(session, "expired")
            elif closes and closes < session.expires_at:
                session.expires_at = closes          # end time moved earlier while running
                con = self._con()
                try:
                    con.execute("UPDATE event_sessions SET expires_at=? WHERE session_id=?", (closes, session.id))
                    con.commit()
                finally:
                    con.close()

    # ---- links from files and chat ---------------------------------------------------
    def link_for_path(self, relative):
        """'events/<slug>' typed in a file or chat message links to the event page."""
        parts = str(relative).strip("/").split("/")
        if parts and parts[0] == "events" and len(parts) <= 2:
            if len(parts) == 1:
                return events_url()
            if parts[1] in self.events:
                return events_url(parts[1])
        return None

    def show_path(self, handler, parts):
        """Render the events index (['events']) or one event's home (['events', slug]) for /?path=events/..."""
        session_info = self.host.session_for(handler)
        if len(parts) == 2 and parts[1] not in self.events:
            return False
        class _Match:
            def __init__(self, name): self.name = name
            def group(self, index): return self.name if index == 1 else ""
        try:
            return self._dispatch(handler, urlparse(handler.path), "GET", _Match(parts[1] if len(parts) == 2 else None), session_info)
        except EventError as exc:
            self._send(handler, html_response('<p class="error">%s</p><p><a href="%s">Back to events</a></p>'
                                              % (html.escape(str(exc)), events_url()), "Event", exc.status), None)
        except Exception:
            traceback.print_exc()
            self._send(handler, html_response('<p class="error">That event hit an error.</p>', "Event", 500), None)
        return True

    # ---- the side panel --------------------------------------------------------------
    def hud_markup(self, uid):
        session = self.active.get(int(uid or 0))
        if not session or session.slug not in self.events:
            return ""
        event, api = self.events[session.slug], self.apis[session.slug]
        try:
            inner = event.hud(api, session) or ""
        except Exception:
            traceback.print_exc()
            inner = ""
        return ('<div id="filed-event-hud" data-slug="%s" data-title="%s" data-remaining="%.2f" data-home="%s">'
                '<div class="feh-body">%s</div></div><script type="text/javascript" src="/assets/events-hud.js"></script>'
                % (html.escape(session.slug), html.escape(event.title, quote=True), session.remaining(),
                   html.escape(api.url(), quote=True), inner))

    def is_locked(self, uid):
        return int(uid or 0) in self.active

    # ---- request handling ------------------------------------------------------------
    def handle(self, handler, parsed, method):
        """Return True when the request was answered here."""
        path = parsed.path
        match = EVENT_PATH_RE.match(path) if (path == "/events" or path.startswith("/events/")) else None
        session_info = self.host.session_for(handler)
        uid = session_info["uid"] if session_info else None
        if self.active and uid:
            session = self.active.get(int(uid))
            if session and session.expires_at <= time.time():
                self.end_session(session, "expired")
                session = None
            if session and self._gate(handler, parsed, method, session, match, uid):
                return True
        if not match:
            return False
        try:
            return self._dispatch(handler, parsed, method, match, session_info)
        except EventError as exc:
            self._send(handler, html_response('<p class="error">%s</p><p><a href="%s">Back to events</a></p>'
                                              % (html.escape(str(exc)), events_url()), "Event", exc.status), None)
        except Exception:
            traceback.print_exc()
            self._send(handler, html_response('<p class="error">That event hit an error.</p>', "Event", 500), None)
        return True

    def _deny(self, handler, message):
        wants_html = "text/html" in handler.headers.get("Accept", "") and not handler.headers.get("X-Requested-With")
        if wants_html:
            handler.respond_page("Event in progress", '<p class="error">%s</p><p><a href="/">Back to the files</a></p>'
                                 % html.escape(message), 403)
        else:
            handler.send_bytes(json.dumps({"ok": False, "error": message}).encode(), "application/json; charset=utf-8", 403)
        return True

    def _gate(self, handler, parsed, method, session, match, uid):
        event, api = self.events[session.slug], self.apis[session.slug]
        path, query = parsed.path, parse_qs(parsed.query, keep_blank_values=True)
        if match and (match.group(1) in (session.slug, "_state")):
            return False
        if path == "/" and (query.get("path") or [""])[0].strip("/") in (EVENTS_REL, EVENTS_REL + "/" + session.slug):
            return False
        policy = event.session_policy(session)
        verdict = None
        try:
            verdict = event.allow_request(api, session, method, path, query)
        except Exception:
            traceback.print_exc()
        if verdict is None:
            verdict = policy.allows(path) and (method == "GET" or policy.allow_writes or path == "/logout")
            if verdict and path == "/" and "chat" in query and not policy.allow_chat:
                verdict = False
        if not verdict:
            return self._deny(handler, "This is blocked while %s is running. Only the file browser is available." % event.title)
        if method == "GET" and handler.command == "GET" and path in ("/preview", "/download"):
            relative = self.host.resolve_file((query.get("path") or [""])[0], uid)
            if relative:
                if self.host.is_chat_file(relative) and not policy.allow_chat:
                    return self._deny(handler, "Chat is turned off while %s is running." % event.title)
                try:
                    event.on_file_open(api, session, relative, path[1:])
                except Exception:
                    traceback.print_exc()
        return False

    def _dispatch(self, handler, parsed, method, match, session_info):
        name, sub = match.group(1), (match.group(2) or "").strip("/")
        query = parse_qs(parsed.query, keep_blank_values=True)
        user = None
        if session_info:
            uid = int(session_info["uid"])
            user = User(uid, session_info["name"], self.host.display_names([uid]).get(uid, ""))
        if name == "_state":
            return self._send(handler, self._state(user), None) or True
        if name is None:
            if not user:
                return self._login(handler)
            return self._send(handler, html_response(self._index_html(user), "Events"), None) or True
        event, api = self.events.get(name), self.apis.get(name)
        if event is None:
            raise EventError("Event not found", 404)
        if not user and not event.public:
            return self._login(handler)
        if sub.startswith("assets/"):
            return self._static(handler, api, sub[7:])
        token = handler.authenticated() if user else ""
        is_admin = bool(user and self.is_admin_name(name, user.name)) or bool(handler.admin_authenticated())
        session = self.active.get(user.id) if user else None
        req = Request(api, handler, method, sub, query, user, is_admin, self.host.csrf(handler) if token else "",
                      session if session and session.slug == name else None)
        if method == "POST":
            body = handler.read_body(256 * 1024)
            req.body = body
            if "json" in handler.headers.get("Content-Type", ""):
                try:
                    payload = json.loads(body.decode("utf-8"))
                    req.form = {k: [str(v)] for k, v in payload.items()} if isinstance(payload, dict) else {}
                except ValueError:
                    pass
            else:
                req.form = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
        result = event.home(req) if (method == "GET" and not sub) else event.handle(req)
        if result is None:
            raise EventError("Page not found", 404)
        self._send(handler, result, event)
        return True

    def _login(self, handler):
        handler.redirect("/chat?" + urlencode({"next": handler.path}))
        return True

    def _static(self, handler, api, rel):
        parts = [p for p in rel.split("/") if p]
        if not parts or any(p in (".", "..") or p.startswith(".") for p in parts) or "\\" in rel:
            raise EventError("Not found", 404)
        target = api.dir / "static"
        for part in parts:
            target = target / part
        try:
            target.resolve(strict=True).relative_to((api.dir / "static").resolve())
        except (OSError, ValueError):
            raise EventError("Not found", 404)
        if target.is_symlink() or not target.is_file():
            raise EventError("Not found", 404)
        handler.send_file(target, inline=True)
        return True

    def _send(self, handler, result, event):
        if isinstance(result, (dict, list)):
            result = json_response(result)
        elif isinstance(result, str):
            result = html_response(result, event.title if event else "Events")
        if result.redirect:
            handler.redirect(result.redirect, result.headers or None)
        elif result.file is not None:
            handler.send_file(Path(result.file), inline=True)
        elif result.content_type.startswith("text/html") and result.page_title is not None:
            body = result.body if isinstance(result.body, str) else result.body.decode("utf-8")
            if '<div class="file-browser-top">' not in body:
                crumb = '<a href="/">Files</a> / <a href="%s">events</a>' % html.escape(events_url(), quote=True)
                if event:
                    crumb += ' / <a href="%s">%s</a>' % (html.escape(events_url(event.slug), quote=True), html.escape(event.title))
                body = self.host.top_bar(crumb) + body
            handler.respond_page(result.page_title or (event.title if event else "Events"), body, result.status, result.headers or None)
        else:
            data = result.body if isinstance(result.body, bytes) else str(result.body).encode("utf-8")
            handler.send_bytes(data, result.content_type, result.status, result.headers or None)

    def _index_html(self, user):
        items = []
        for slug, event in self.events.items():
            state = self.apis[slug].state()
            label = {"upcoming": "starts soon", "closed": "ended", "open": "open"}[state]
            items.append('<li><a href="%s"><strong>%s</strong></a> <span class="small">(%s)</span><br>'
                         '<span class="small">%s</span></li>' % (html.escape(events_url(slug), quote=True), html.escape(event.title), label,
                                                                 html.escape(event.description)))
        for slug, err in self.errors.items():
            items.append('<li class="error">%s failed to load: %s</li>' % (html.escape(slug), html.escape(err)))
        return "<h2>Events</h2><ul>%s</ul>" % ("".join(items) or "<li>No events installed.</li>")

    def _state(self, user):
        session = self.active.get(user.id) if user else None
        if not session or session.slug not in self.events:
            return json_response({"active": False})
        event, api = self.events[session.slug], self.apis[session.slug]
        try:
            inner = event.hud(api, session) or ""
        except Exception:
            traceback.print_exc()
            inner = ""
        return json_response({"active": True, "slug": session.slug, "remaining": round(session.remaining(), 2), "html": inner})
