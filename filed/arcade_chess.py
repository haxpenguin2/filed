"""Online chess for the Filed arcade: matches between Filed accounts, judged by the server.

The chess game in ``games/arcade/chess`` runs in the arcade's usual sandbox (no cookies, no Filed API).  Its only way
to reach the server is its own signed play URL, so ``ArcadeManager._play`` hands requests for
``/arcade/play/<token>/<id>/__chess/<action>`` to ``ChessMatches.api`` below, and only for games whose game.json has
``"chess": true``.  The signed token identifies the account; the browser never says who it is.

Every move is checked against the full rules in ``chesslib`` and the clocks run on the server, so a modified client
cannot play an illegal move, move out of turn or stop its clock.

Actions (GET unless noted):  lobby, game?id=N, POST create / join / cancel / move / resign / draw.
"""
import secrets
import threading
import time
from contextlib import contextmanager

from . import chesslib
from .chesslib import Position

OPEN_TTL = 24 * 3600            # an unanswered open game disappears after a day
IDLE_TTL = 14 * 24 * 3600       # a running game nobody has moved in for two weeks is called a draw
MAX_ACTIVE = 10                 # running games per account
MAX_OPEN = 3                    # open (waiting) games per account
RATE_WINDOW, RATE_LIMIT = 60.0, 300
ALLOWED_MINUTES = (0, 1, 2, 3, 5, 10, 15, 30, 60)
ALLOWED_INCREMENTS = (0, 1, 2, 3, 5, 10, 15)


class ChessError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def now_ms():
    return int(time.time() * 1000)


class ChessMatches:
    """``manager`` is the ArcadeManager (it supplies ``host.db()``, ``host.display_names`` and ``host.users``)."""

    def __init__(self, manager):
        self.manager = manager
        self.host = manager.host
        self._ready = False
        self._lock = threading.RLock()
        self._recent = {}

    # ---- storage ---------------------------------------------------------------------
    @contextmanager
    def _db(self):
        with self.host.db() as db:
            if not self._ready:
                db.execute("""CREATE TABLE IF NOT EXISTS arcade_chess_games (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    creator_id INTEGER NOT NULL,
                    invited_id INTEGER NOT NULL DEFAULT 0,
                    creator_color TEXT NOT NULL DEFAULT 'random',
                    white_id INTEGER NOT NULL DEFAULT 0,
                    black_id INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL,
                    moves TEXT NOT NULL DEFAULT '',
                    sans TEXT NOT NULL DEFAULT '',
                    result TEXT NOT NULL DEFAULT '',
                    reason TEXT NOT NULL DEFAULT '',
                    base_ms INTEGER NOT NULL DEFAULT 0,
                    inc_ms INTEGER NOT NULL DEFAULT 0,
                    white_ms INTEGER NOT NULL DEFAULT 0,
                    black_ms INTEGER NOT NULL DEFAULT 0,
                    turn_started_ms INTEGER NOT NULL DEFAULT 0,
                    draw_offer TEXT NOT NULL DEFAULT '',
                    created_at INTEGER NOT NULL,
                    updated_at INTEGER NOT NULL)""")
                db.execute("CREATE INDEX IF NOT EXISTS arcade_chess_status ON arcade_chess_games(status, updated_at)")
                db.execute("CREATE INDEX IF NOT EXISTS arcade_chess_white ON arcade_chess_games(white_id, status)")
                db.execute("CREATE INDEX IF NOT EXISTS arcade_chess_black ON arcade_chess_games(black_id, status)")
                self._ready = True
            yield db

    def _rate_ok(self, uid):
        now = time.time()
        recent = [t for t in self._recent.get(uid, []) if now - t < RATE_WINDOW]
        if len(recent) >= RATE_LIMIT:
            self._recent[uid] = recent
            return False
        recent.append(now)
        self._recent[uid] = recent
        if len(self._recent) > 500:
            self._recent = {k: v for k, v in self._recent.items() if v and now - v[-1] < RATE_WINDOW}
        return True

    def names(self, ids):
        wanted = sorted({int(i) for i in ids if i})
        try:
            found = self.host.display_names(wanted) if wanted else {}
        except Exception:
            found = {}
        return {i: str(found.get(i) or "user %d" % i) for i in wanted}

    # ---- entry point -----------------------------------------------------------------
    def api(self, uid, action, method, query, body):
        """Returns (http status, JSON-able dict).  ``query`` is {name: value}, ``body`` the decoded JSON of a POST."""
        uid = int(uid)
        try:
            if not self._rate_ok(uid):
                raise ChessError("Too many requests. Slow down.", 429)
            if method == "GET":
                if action == "lobby":
                    return 200, self.lobby(uid)
                if action == "game":
                    return 200, {"ok": True, "game": self.state(uid, self._int(query.get("id")))}
                raise ChessError("Not found", 404)
            if method == "POST":
                body = body if isinstance(body, dict) else {}
                if action == "create":
                    return 200, self.create(uid, body)
                game_id = self._int(body.get("id"))
                with self._lock:
                    self._touch(game_id)  # commits a fallen flag or expiry first, so the action below sees the final state
                    if action == "join":
                        self.join(uid, game_id)
                    elif action == "cancel":
                        self.cancel(uid, game_id)
                    elif action == "move":
                        self.move(uid, game_id, body.get("move"))
                    elif action == "resign":
                        self.resign(uid, game_id)
                    elif action == "draw":
                        self.draw(uid, game_id, str(body.get("do") or ""))
                    else:
                        raise ChessError("Not found", 404)
                return 200, {"ok": True, "game": self.state(uid, game_id)}
            raise ChessError("Method not allowed", 405)
        except ChessError as exc:
            return exc.status, {"ok": False, "error": str(exc)}

    @staticmethod
    def _int(value):
        try:
            return int(value)
        except (TypeError, ValueError):
            raise ChessError("Bad game id")

    # ---- reading ---------------------------------------------------------------------
    def _row(self, db, game_id):
        row = db.execute("SELECT * FROM arcade_chess_games WHERE id=?", (game_id,)).fetchone()
        if not row:
            raise ChessError("That game was not found.", 404)
        return row

    @staticmethod
    def _color_of(row, uid):
        if int(row["white_id"]) == uid:
            return "w"
        if int(row["black_id"]) == uid:
            return "b"
        return ""

    @staticmethod
    def _clock_after(row, now):
        """(white_ms, black_ms, running colour) as of ``now``.  The clocks start once both sides have moved."""
        white, black = int(row["white_ms"]), int(row["black_ms"])
        ply = len(row["moves"].split())
        if row["status"] != "active" or not int(row["base_ms"]) or ply < 2:
            return white, black, ""
        turn = "w" if ply % 2 == 0 else "b"
        spent = max(0, now - int(row["turn_started_ms"]))
        if turn == "w":
            white -= spent
        else:
            black -= spent
        return white, black, turn

    def _touch(self, game_id):
        with self._db() as db:
            row = db.execute("SELECT * FROM arcade_chess_games WHERE id=?", (game_id,)).fetchone()
            if row:
                self._settle(db, row)

    def _settle(self, db, row):
        """Apply timeouts and idle expiry to one row; returns the (possibly updated) row."""
        if row["status"] == "active":
            now = now_ms()
            white, black, running = self._clock_after(row, now)
            stamp = int(now / 1000)
            if running and (white if running == "w" else black) <= 0:
                loser = running
                other = "b" if loser == "w" else "w"
                try:
                    position, _ = chesslib.replay(row["moves"].split())
                except ValueError:
                    position = None
                if position is not None and chesslib.only_king(position, other):
                    result, reason = "1/2-1/2", "timeout vs insufficient material"
                else:
                    result, reason = ("0-1" if loser == "w" else "1-0"), "time out"
                db.execute("UPDATE arcade_chess_games SET status='finished',result=?,reason=?,draw_offer='',"
                           "white_ms=?,black_ms=?,updated_at=? WHERE id=?",
                           (result, reason, max(0, white), max(0, black), stamp, row["id"]))
                self.manager.scores.publish_chess_match(db, row["id"], row["white_id"], row["black_id"], result, stamp)
                return self._row(db, row["id"])
            if stamp - int(row["updated_at"]) > IDLE_TTL:
                db.execute("UPDATE arcade_chess_games SET status='finished',result='1/2-1/2',reason='abandoned',"
                           "draw_offer='',updated_at=? WHERE id=?", (stamp, row["id"]))
                return self._row(db, row["id"])
        elif row["status"] == "open" and int(time.time()) - int(row["created_at"]) > OPEN_TTL:
            db.execute("UPDATE arcade_chess_games SET status='cancelled',reason='expired',updated_at=? WHERE id=?",
                       (int(time.time()), row["id"]))
            return self._row(db, row["id"])
        return row

    def _public(self, row, uid, names, with_moves=False):
        ply = len(row["moves"].split())
        you = self._color_of(row, uid)
        data = {
            "id": int(row["id"]), "status": row["status"], "ply": ply,
            "white": {"id": int(row["white_id"]), "name": names.get(int(row["white_id"]), "")} if row["white_id"] else None,
            "black": {"id": int(row["black_id"]), "name": names.get(int(row["black_id"]), "")} if row["black_id"] else None,
            "creator": {"id": int(row["creator_id"]), "name": names.get(int(row["creator_id"]), "")},
            "invited": int(row["invited_id"]) or None,
            "me": uid, "you": you, "turn": "w" if ply % 2 == 0 else "b", "result": row["result"], "reason": row["reason"],
            "base_ms": int(row["base_ms"]), "inc_ms": int(row["inc_ms"]), "color": row["creator_color"],
            "created": int(row["created_at"]), "updated": int(row["updated_at"]),
        }
        return data

    def state(self, uid, game_id):
        with self._lock:
            with self._db() as db:
                row = self._settle(db, self._row(db, game_id))
            names = self.names([row["white_id"], row["black_id"], row["creator_id"]])
            data = self._public(row, uid, names)
            moves = row["moves"].split()
            position, _keys = chesslib.replay(moves)
            now = now_ms()
            white, black, running = self._clock_after(row, now)
            data.update({
                "fen": position.fen(), "moves": moves, "san": row["sans"].split(),
                "check": position.in_check() if row["status"] in ("active", "finished") else False,
                "draw_offer": row["draw_offer"],
                "clock": {"white": max(0, white), "black": max(0, black), "running": running, "now": now,
                          "timed": bool(int(row["base_ms"]))},
                "legal": [],
            })
            if row["status"] == "active" and data["you"] and data["you"] == data["turn"]:
                data["legal"] = [Position.uci(m) for m in position.legal_moves()]
            return data

    def lobby(self, uid):
        stamp = int(time.time())
        with self._lock, self._db() as db:
            db.execute("UPDATE arcade_chess_games SET status='cancelled',reason='expired',updated_at=? "
                       "WHERE status='open' AND created_at<?", (stamp, stamp - OPEN_TTL))
            mine_rows = db.execute(
                "SELECT * FROM arcade_chess_games WHERE status IN ('open','active') AND "
                "(creator_id=? OR white_id=? OR black_id=?) ORDER BY updated_at DESC", (uid, uid, uid)).fetchall()
            mine_rows = [self._settle(db, r) for r in mine_rows]
            mine_rows = [r for r in mine_rows if r["status"] in ("open", "active")]
            open_rows = db.execute(
                "SELECT * FROM arcade_chess_games WHERE status='open' AND creator_id!=? AND (invited_id=0 OR invited_id=?) "
                "ORDER BY created_at DESC LIMIT 30", (uid, uid)).fetchall()
            live_rows = db.execute(
                "SELECT * FROM arcade_chess_games WHERE status='active' AND white_id!=? AND black_id!=? "
                "ORDER BY updated_at DESC LIMIT 8", (uid, uid)).fetchall()
            done_rows = db.execute(
                "SELECT * FROM arcade_chess_games WHERE status='finished' AND (white_id=? OR black_id=?) "
                "ORDER BY updated_at DESC LIMIT 10", (uid, uid)).fetchall()
            tally = {}
            for row in db.execute("SELECT white_id,black_id,result FROM arcade_chess_games WHERE status='finished' "
                                  "AND result!='' ORDER BY id DESC LIMIT 5000"):
                for who, mark in ((int(row["white_id"]), "1-0"), (int(row["black_id"]), "0-1")):
                    entry = tally.setdefault(who, {"w": 0, "d": 0, "l": 0})
                    if row["result"] == "1/2-1/2":
                        entry["d"] += 1
                    elif row["result"] == mark:
                        entry["w"] += 1
                    else:
                        entry["l"] += 1
        all_rows = mine_rows + list(open_rows) + list(live_rows) + list(done_rows)
        ids = set()
        for row in all_rows:
            ids.update((row["white_id"], row["black_id"], row["creator_id"]))
        ids.update(tally.keys())
        ids.add(uid)
        try:
            players = [(int(i), str(n)) for i, n in self.host.users() if int(i) != uid]
        except Exception:
            players = []
        names = self.names(ids)
        for pid, pname in players:
            names.setdefault(pid, pname)

        def pack(rows):
            return [self._public(r, uid, names) for r in rows]
        standings = sorted(({"id": who, "name": names.get(who, "user %d" % who), **t} for who, t in tally.items()),
                           key=lambda e: (-e["w"], e["l"], -e["d"], e["name"].casefold()))[:10]
        return {
            "ok": True, "me": {"id": uid, "name": names.get(uid, "you")},
            "players": [{"id": i, "name": n} for i, n in sorted(players, key=lambda p: p[1].casefold())],
            "mine": pack(mine_rows), "open": pack(open_rows), "live": pack(live_rows), "recent": pack(done_rows),
            "record": tally.get(uid, {"w": 0, "d": 0, "l": 0}), "standings": standings,
            "time_controls": {"minutes": list(ALLOWED_MINUTES), "increments": list(ALLOWED_INCREMENTS)},
        }

    # ---- changing games --------------------------------------------------------------
    def create(self, uid, body):
        color = str(body.get("color") or "random")
        if color not in ("white", "black", "random"):
            raise ChessError("Choose white, black or random.")
        try:
            minutes, increment = int(body.get("minutes", 0) or 0), int(body.get("increment", 0) or 0)
        except (TypeError, ValueError):
            raise ChessError("Bad time control.")
        if minutes not in ALLOWED_MINUTES or increment not in ALLOWED_INCREMENTS:
            raise ChessError("That time control is not available.")
        if not minutes:
            increment = 0
        invited = 0
        if body.get("opponent") not in (None, "", 0, "0"):
            invited = self._int(body.get("opponent"))
            if invited == uid or invited not in {int(i) for i, _ in self.host.users()}:
                raise ChessError("That player cannot be challenged.")
        stamp = int(time.time())
        with self._lock, self._db() as db:
            open_count = db.execute("SELECT COUNT(*) AS n FROM arcade_chess_games WHERE creator_id=? AND status='open' "
                                    "AND created_at>=?", (uid, stamp - OPEN_TTL)).fetchone()["n"]
            if open_count >= MAX_OPEN:
                raise ChessError("You already have %d games waiting for an opponent. Cancel one first." % MAX_OPEN)
            if self._active_count(db, uid) >= MAX_ACTIVE:
                raise ChessError("You have too many games running.")
            base = minutes * 60000
            cursor = db.execute(
                "INSERT INTO arcade_chess_games(creator_id,invited_id,creator_color,status,base_ms,inc_ms,white_ms,black_ms,"
                "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (uid, invited, color, "open", base, increment * 1000, base, base, stamp, stamp))
            return {"ok": True, "id": int(cursor.lastrowid)}

    @staticmethod
    def _active_count(db, uid):
        return db.execute("SELECT COUNT(*) AS n FROM arcade_chess_games WHERE status='active' AND (white_id=? OR black_id=?)",
                          (uid, uid)).fetchone()["n"]

    def join(self, uid, game_id):
        with self._db() as db:
            row = self._settle(db, self._row(db, game_id))
            if row["status"] != "open":
                raise ChessError("That game is no longer open.", 409)
            if int(row["creator_id"]) == uid:
                raise ChessError("You cannot join your own game.")
            if int(row["invited_id"]) and int(row["invited_id"]) != uid:
                raise ChessError("That game is a private challenge for someone else.", 403)
            if self._active_count(db, uid) >= MAX_ACTIVE:
                raise ChessError("You have too many games running.")
            creator = int(row["creator_id"])
            color = row["creator_color"]
            if color == "random":
                color = secrets.choice(("white", "black"))
            white, black = (creator, uid) if color == "white" else (uid, creator)
            stamp = now_ms()
            changed = db.execute(
                "UPDATE arcade_chess_games SET status='active',white_id=?,black_id=?,turn_started_ms=?,updated_at=? "
                "WHERE id=? AND status='open'", (white, black, stamp, int(stamp / 1000), game_id)).rowcount
            if not changed:
                raise ChessError("That game is no longer open.", 409)

    def cancel(self, uid, game_id):
        with self._db() as db:
            row = self._row(db, game_id)
            if int(row["creator_id"]) != uid or row["status"] != "open":
                raise ChessError("Only the creator can cancel a game that is still waiting.", 403)
            db.execute("UPDATE arcade_chess_games SET status='cancelled',reason='cancelled',updated_at=? WHERE id=?",
                       (int(time.time()), game_id))

    def _player_row(self, db, uid, game_id):
        row = self._settle(db, self._row(db, game_id))
        color = self._color_of(row, uid)
        if not color:
            raise ChessError("You are not playing in that game.", 403)
        if row["status"] != "active":
            raise ChessError("That game is over." if row["status"] == "finished" else "That game has not started.", 409)
        return row, color

    def move(self, uid, game_id, text):
        with self._db() as db:
            row, color = self._player_row(db, uid, game_id)
            moves = row["moves"].split()
            ply = len(moves)
            if ("w" if ply % 2 == 0 else "b") != color:
                raise ChessError("It is not your turn.", 409)
            try:
                move = Position.parse_uci(text)
            except ValueError:
                raise ChessError("That is not a move.")
            position, keys = chesslib.replay(moves)
            legal = position.legal_moves()
            if move not in legal:
                raise ChessError("That move is not legal.")
            san = position.san(move, legal)
            after = position.apply(move)
            keys.append(after.key())
            now = now_ms()
            white, black = int(row["white_ms"]), int(row["black_ms"])
            if int(row["base_ms"]) and ply >= 2:
                spent = max(0, now - int(row["turn_started_ms"]))
                mine = (white if color == "w" else black) - spent
                if mine <= 0:  # the flag fell before this move arrived
                    self._settle(db, row)
                    raise ChessError("Your time ran out.", 409)
                mine += int(row["inc_ms"])
                white, black = (mine, black) if color == "w" else (white, mine)
            offer = row["draw_offer"] if row["draw_offer"] == color else ""  # moving declines the other side's offer
            result, reason = chesslib.game_outcome(after, keys)
            status = "finished" if result else "active"
            db.execute(
                "UPDATE arcade_chess_games SET moves=?,sans=?,white_ms=?,black_ms=?,turn_started_ms=?,draw_offer=?,"
                "status=?,result=?,reason=?,updated_at=? WHERE id=?",
                (" ".join(moves + [Position.uci(move)]), (row["sans"] + " " + san).strip(), white, black, now,
                 "" if result else offer, status, result, reason, int(now / 1000), game_id))
            if status == "finished":
                self.manager.scores.publish_chess_match(db, game_id, row["white_id"], row["black_id"],
                                                        result, int(now / 1000))

    def resign(self, uid, game_id):
        with self._db() as db:
            row, color = self._player_row(db, uid, game_id)
            stamp = int(time.time())
            if len(row["moves"].split()) < 2:  # nothing has really happened yet: just abort
                db.execute("UPDATE arcade_chess_games SET status='cancelled',reason='aborted',draw_offer='',updated_at=? WHERE id=?",
                           (stamp, game_id))
                return
            result = "0-1" if color == "w" else "1-0"
            db.execute("UPDATE arcade_chess_games SET status='finished',result=?,reason='resignation',draw_offer='',updated_at=? "
                       "WHERE id=?", (result, stamp, game_id))
            self.manager.scores.publish_chess_match(db, game_id, row["white_id"], row["black_id"], result, stamp)

    def draw(self, uid, game_id, do):
        with self._db() as db:
            row, color = self._player_row(db, uid, game_id)
            other = "b" if color == "w" else "w"
            stamp = int(time.time())
            if do == "offer":
                if len(row["moves"].split()) < 2:
                    raise ChessError("Make a move each before offering a draw.")
                if row["draw_offer"] == other:
                    do = "accept"
                else:
                    db.execute("UPDATE arcade_chess_games SET draw_offer=?,updated_at=? WHERE id=?", (color, stamp, game_id))
                    return
            if do == "accept":
                if row["draw_offer"] != other:
                    raise ChessError("There is no draw offer to accept.")
                db.execute("UPDATE arcade_chess_games SET status='finished',result='1/2-1/2',reason='agreement',draw_offer='',"
                           "updated_at=? WHERE id=?", (stamp, game_id))
                self.manager.scores.publish_chess_match(db, game_id, row["white_id"], row["black_id"], "1/2-1/2", stamp)
            elif do in ("decline", "withdraw"):
                if row["draw_offer"] in (other if do == "decline" else color,):
                    db.execute("UPDATE arcade_chess_games SET draw_offer='',updated_at=? WHERE id=?", (stamp, game_id))
            else:
                raise ChessError("Unknown draw action.")
