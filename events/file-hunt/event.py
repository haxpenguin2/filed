"""File Hunt: find as many files from a handpicked list as you can in a few minutes.

Edit files.txt (the list) and config.json (time, end date, admins) in this folder.
"""
import html
import os
import sqlite3
import threading
import time
from datetime import datetime

from filed.events import Event, EventClosed, EventError, SessionConflict, Policy, redirect_to, html_response

LOCK = threading.Lock()


def parse_targets(text):
    """One entry per line: 'name.ext', 'folder/name.ext', optional '| points'. '#' starts a comment."""
    out, seen = [], set()
    for raw in str(text or "").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        name, _, pts = line.partition("|")
        name = name.strip().strip("/")
        try:
            points = max(1, int(pts.strip())) if pts.strip() else 1
        except ValueError:
            points = 1
        if name and name.casefold() not in seen:
            seen.add(name.casefold())
            out.append({"name": name, "points": points})
    return out


def matches(target, relative):
    t, r = target.casefold(), relative.casefold()
    return r == t or r.endswith("/" + t)


def clock(seconds):
    seconds = max(0, int(seconds))
    return "%d:%02d" % (seconds // 60, seconds % 60)


def e(value):
    return html.escape(str(value), quote=True)


class FileHunt(Event):
    title = "File Hunt"
    description = "Find as many files from the list as you can before time runs out. One attempt."

    def setup(self, api):
        with api.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs(
                    user_id INTEGER PRIMARY KEY, username TEXT NOT NULL, started_at REAL NOT NULL, ended_at REAL,
                    score INTEGER NOT NULL DEFAULT 0, found INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL DEFAULT 0,
                    last_find_offset REAL, finished INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS finds(
                    user_id INTEGER NOT NULL, target TEXT NOT NULL, path TEXT NOT NULL, found_at REAL NOT NULL,
                    points INTEGER NOT NULL, PRIMARY KEY(user_id, target));
            """)

    # ---- config ----------------------------------------------------------------------
    def duration(self, api):
        try:
            return max(10, int(api.config.get("duration_seconds", 300)))
        except (TypeError, ValueError):
            return 300

    def targets(self, api):
        try:
            return parse_targets((api.dir / "files.txt").read_text("utf-8"))
        except OSError:
            return []

    # ---- session hooks ---------------------------------------------------------------
    def session_policy(self, session):
        return Policy(allow_chat=False, allow_writes=False)

    def on_file_open(self, api, session, relative_path, kind):
        if time.time() >= session.expires_at:
            return
        with LOCK:
            found = session.data.setdefault("found", {})
            changed = False
            for t in session.data.get("targets", []):
                if t["name"] not in found and matches(t["name"], relative_path):
                    found[t["name"]] = {"path": relative_path, "at": time.time()}
                    changed = True
                    with api.db() as db:
                        db.execute("INSERT OR IGNORE INTO finds VALUES(?,?,?,?,?)",
                                   (session.user_id, t["name"], relative_path, time.time(), t["points"]))
            if changed:
                session.save()
                self._sync_run(api, session)

    def _sync_run(self, api, session, finished=False):
        found = session.data.get("found", {})
        points = {t["name"]: t["points"] for t in session.data.get("targets", [])}
        score = sum(points.get(n, 0) for n in found)
        last = max((f["at"] for f in found.values()), default=None)
        with api.db() as db:
            db.execute("UPDATE runs SET score=?, found=?, last_find_offset=?, finished=?, ended_at=? WHERE user_id=?",
                       (score, len(found), (last - session.started_at) if last else None, 1 if finished else 0,
                        time.time() if finished else None, session.user_id))

    def on_session_end(self, api, session, reason):
        with LOCK:
            self._sync_run(api, session, finished=True)

    def hud(self, api, session):
        found = session.data.get("found", {})
        targets = session.data.get("targets", [])
        points = sum(t["points"] for t in targets if t["name"] in found)
        rows = []
        for t in targets:
            done = t["name"] in found
            extra = " <small>(%d pts)</small>" % t["points"] if t["points"] > 1 else ""
            rows.append('<li style="list-style:none;margin:3px 0;%s">%s %s%s</li>' % (
                "opacity:.5;text-decoration:line-through" if done else "", "&#9745;" if done else "&#9744;", e(t["name"]), extra))
        return ('<div style="margin-bottom:8px"><strong>%d / %d found</strong> &middot; %d pts</div>'
                '<div class="small" style="margin-bottom:8px">Open a file to claim it. Folders only &mdash; no chat.</div>'
                '<ul style="margin:0;padding:0">%s</ul>' % (len(found), len(targets), points, "".join(rows)))

    # ---- pages -----------------------------------------------------------------------
    def home(self, req):
        api = req.api
        return html_response(self.render_home(req), self.title)

    def handle(self, req):
        api, sub = req.api, req.sub
        if req.method != "POST":
            if sub == "admin/check" and req.is_admin:
                return html_response(self.render_check(api), self.title)
            return None
        req.check_csrf()
        if sub == "start":
            return self.start(req)
        if not req.is_admin:
            raise EventError("Admins only", 403)
        if sub == "admin/window":
            return self.set_window(req)
        if sub == "admin/reset":
            return self.reset(req)
        return None

    def start(self, req):
        api, user = req.api, req.user
        targets = self.targets(api)
        if not targets:
            raise EventError("The file list is empty. Add filenames to files.txt.", 500)
        if api.state() != "open":
            raise EventClosed("This event is not open right now.", 403)
        try:
            with api.db() as db:
                db.execute("INSERT INTO runs(user_id,username,started_at,total) VALUES(?,?,?,?)",
                           (user.id, user.name, time.time(), len(targets)))
        except sqlite3.IntegrityError:
            raise EventError("You have already played. Everyone gets one attempt.", 409)
        try:
            api.start_session(user, self.duration(api), {"targets": targets, "found": {}})
        except Exception:
            with api.db() as db:
                db.execute("DELETE FROM runs WHERE user_id=?", (user.id,))
            raise
        with api.db() as db:
            db.execute("UPDATE runs SET started_at=? WHERE user_id=?", (time.time(), user.id))
        return redirect_to("/")

    def set_window(self, req):
        def read(name):
            value = req.get(name).strip()
            if not value:
                return None
            offset = int(req.get("tz_offset", "0") or 0)       # minutes, from the browser
            local = datetime.strptime(value, "%Y-%m-%dT%H:%M")
            return (local - datetime(1970, 1, 1)).total_seconds() + offset * 60
        try:
            opens, closes = read("opens_at"), read("closes_at")
        except ValueError:
            raise EventError("That date and time was not understood.")
        if opens and closes and closes <= opens:
            raise EventError("The end time must be after the start time.")
        req.api.set_window(opens, closes)
        return redirect_to(req.api.url())

    def reset(self, req):
        api = req.api
        try:
            uid = int(req.get("user_id"))
        except ValueError:
            raise EventError("Bad player")
        session = api.active_session(uid)
        if session:
            api.end_session(session, "admin")
        with api.db() as db:
            db.execute("DELETE FROM runs WHERE user_id=?", (uid,))
            db.execute("DELETE FROM finds WHERE user_id=?", (uid,))
        return redirect_to(api.url())

    # ---- rendering -------------------------------------------------------------------
    def leaderboard(self, api):
        with api.db() as db:
            rows = db.execute("SELECT * FROM runs WHERE finished=1 ORDER BY score DESC, found DESC, "
                              "(last_find_offset IS NULL), last_find_offset ASC, started_at ASC LIMIT 200").fetchall()
        names = api.display_names([r["user_id"] for r in rows])
        return rows, names

    def render_home(self, req):
        api, user = req.api, req.user
        targets = self.targets(api)
        minutes = self.duration(api) / 60.0
        state = api.state()
        opens, closes = api.window()
        with api.db() as db:
            mine = db.execute("SELECT * FROM runs WHERE user_id=?", (user.id,)).fetchone()
            playing = db.execute("SELECT COUNT(*) FROM runs WHERE finished=0").fetchone()[0]
        out = ['<h2>%s</h2><p>%s</p>' % (e(self.title), e(api.config.get("description", self.description)))]
        out.append('<ul><li>%d files are on the list. You get <strong>%s minutes</strong> and <strong>one attempt</strong>.</li>'
                   '<li>Find a file in the file browser and <strong>open it</strong> to claim it.</li>'
                   '<li>No chat, voice or uploads while you play. Only the file browser.</li>'
                   '<li>Ties go to whoever found their last file sooner.</li></ul>'
                   % (len(targets), ("%g" % round(minutes, 1))))
        if closes:
            out.append('<p class="small">%s <span data-epoch="%d"></span></p>' % (
                "Ends" if state != "closed" else "Ended", closes))
        if opens and state == "upcoming":
            out.append('<p class="good">Opens <span data-epoch="%d"></span></p>' % opens)
        if mine and mine["finished"]:
            out.append('<p class="good"><strong>Your score: %d</strong> &middot; %d of %d files</p>' % (mine["score"], mine["found"], mine["total"]))
        elif mine:
            out.append('<p><a class="button" href="/">Back to the hunt</a></p>')
        elif state == "open" and targets:
            out.append('<form method="post" action="%s">%s<input class="button" type="submit" value="Start (timer begins immediately)"></form>'
                       % (e(api.url("start")), req.csrf_field()))
        elif state == "closed":
            out.append('<p class="error">This event has ended.</p>')
        if playing:
            out.append('<p class="small">%d playing right now</p>' % playing)
        rows, names = self.leaderboard(api)
        out.append("<h3>Leaderboard</h3>")
        if not rows:
            out.append('<p class="small">No finished runs yet.</p>')
        else:
            out.append('<table><tr><th>#</th><th>Player</th><th>Score</th><th>Found</th><th>Last find at</th>%s</tr>' % ("<th></th>" if req.is_admin else ""))
            for i, r in enumerate(rows, 1):
                style = ' style="font-weight:bold"' if r["user_id"] == user.id else ""
                reset = ""
                if req.is_admin:
                    reset = ('<td><form method="post" action="%s">%s<input type="hidden" name="user_id" value="%d">'
                             '<input class="button" type="submit" value="Reset"></form></td>' % (e(api.url("admin/reset")), req.csrf_field(), r["user_id"]))
                out.append('<tr%s><td>%d</td><td>%s</td><td>%d</td><td>%d/%d</td><td>%s</td>%s</tr>' % (
                    style, i, e(names.get(r["user_id"]) or r["username"]), r["score"], r["found"], r["total"],
                    clock(r["last_find_offset"]) if r["last_find_offset"] is not None else "-", reset))
            out.append("</table>")
        if req.is_admin:
            out.append(self.render_admin(req, opens, closes))
        out.append('<script type="text/javascript">(function(){var n=document.querySelectorAll("[data-epoch]");'
                   'for(var i=0;i<n.length;i++){n[i].textContent=new Date(n[i].getAttribute("data-epoch")*1000).toLocaleString();}'
                   'var o=document.getElementById("tz");if(o){o.value=new Date().getTimezoneOffset();}'
                   'var z=document.querySelectorAll(".tzf");for(i=0;i<z.length;i++){z[i].value=new Date().getTimezoneOffset();}}());</script>')
        return "".join(out)

    def render_admin(self, req, opens, closes):
        api = req.api

        def local(ts):
            return "" if not ts else datetime.fromtimestamp(ts).strftime("%Y-%m-%dT%H:%M")
        return ('<h3>Admin</h3><form method="post" action="%s">%s<input class="tzf" type="hidden" name="tz_offset" value="0">'
                '<p>Opens <input type="datetime-local" name="opens_at"> &nbsp; Ends <input type="datetime-local" name="closes_at"> '
                '<input class="button" type="submit" value="Save window"></p>'
                '<p class="small">Times are in your browser\'s time zone. Leave a box empty for no limit. An earlier end time cuts off '
                'running players immediately. Currently: opens %s, ends %s (server time).</p></form>'
                '<p><a href="%s">Check files.txt against the file tree</a></p>' % (
                    e(api.url("admin/window")), req.csrf_field(), local(opens) or "any time", local(closes) or "never", e(api.url("admin/check"))))

    def render_check(self, api):
        index, count = {}, 0
        for base, dirs, files in os.walk(str(api.root)):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            for f in files:
                if f.startswith("."):
                    continue
                count += 1
                rel = os.path.relpath(os.path.join(base, f), str(api.root)).replace(os.sep, "/")
                index.setdefault(f.casefold(), []).append(rel)
            if count > 500000:
                break
        rows, missing = [], 0
        flat = [r for group in index.values() for r in group]
        for t in self.targets(api):
            hits = [r for r in flat if matches(t["name"], r)] if "/" in t["name"] else index.get(t["name"].casefold(), [])
            if not hits:
                missing += 1
            rows.append('<tr><td>%s</td><td>%d</td><td class="small">%s</td></tr>' % (
                e(t["name"]), len(hits), e(", ".join(hits[:3]) + (" ..." if len(hits) > 3 else "")) if hits else '<span class="error">NOT FOUND</span>'))
        return ('<h2>files.txt check</h2><p>%d entries, <strong>%d not found</strong>. Matches > 1 means any copy counts.</p>'
                '<table><tr><th>Entry</th><th>Matches</th><th>Where</th></tr>%s</table><p><a href="%s">Back</a></p>'
                % (len(rows), missing, "".join(rows), e(api.url())))
