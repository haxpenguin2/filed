"""Arcade scores, overall standings and player-vs-player arcade duels.

Games report scores to the page that frames them (``postMessage``); the page sends them to
``POST /arcade/<game>/score``.  This module stores them, ranks players and coordinates challenges.

Everything lives in the same SQLite database as the rest of Filed (``host.db()``).  Scores come from the
player's browser, so a determined player can fake one.
"""
import hashlib
import html
import json
import math
import re
import time
from contextlib import contextmanager
from urllib.parse import quote, urlencode

MAX_SCORE = 1e9
RATE_WINDOW = 60
RATE_LIMIT = 120
POINTS = (10, 7, 5, 3, 2)   # overall points for 1st..5th on a board, 1 for everybody else who has played
DUEL_TTL = 7 * 24 * 60 * 60
BOARD_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")

esc = html.escape


def _attr(value):
    return html.escape(str(value), quote=True)


def clean_score_config(raw):
    """Validate the ``score`` object of a game.json.  Returns None when the game reports no scores."""
    if not isinstance(raw, dict):
        return None

    def text(key, limit):
        return " ".join(str(raw.get(key) or "").split())[:limit]

    order = "low" if str(raw.get("order", "high")).lower() == "low" else "high"
    unit = "seconds" if str(raw.get("unit", "points")).lower() == "seconds" else "points"
    label = text("label", 40) or ("Time" if unit == "seconds" else "Score")
    boards = []
    seen = set()
    for item in (raw.get("boards") if isinstance(raw.get("boards"), list) else [])[:80]:
        if isinstance(item, str):
            item = {"id": item, "label": item}
        if not isinstance(item, dict):
            continue
        board_id = str(item.get("id") or "").strip().lower()
        if not BOARD_ID_RE.match(board_id) or board_id in seen:
            continue
        seen.add(board_id)
        boards.append({"id": board_id, "label": " ".join(str(item.get("label") or board_id).split())[:60]})
    if not boards:
        boards = [{"id": "main", "label": label}]
    try:
        maximum = float(raw.get("max", MAX_SCORE))
    except (TypeError, ValueError):
        maximum = MAX_SCORE
    if not math.isfinite(maximum) or maximum <= 0:
        maximum = MAX_SCORE
    return {
        "order": order, "unit": unit, "label": label, "boards": boards, "max": min(maximum, MAX_SCORE),
        "read": text("read", 600), "over": text("over", 600), "board": text("board", 600),
    }


def format_value(game, value):
    if value is None:
        return "-"
    unit = (game.get("score") or {}).get("unit", "points")
    value = float(value)
    if unit == "seconds":
        minutes = int(value // 60)
        seconds = value - minutes * 60
        hours, minutes = divmod(minutes, 60)
        if hours:
            return "%d:%02d:%05.2f" % (hours, minutes, seconds)
        return "%d:%05.2f" % (minutes, seconds)
    if value == int(value):
        return format(int(value), ",")
    return "%.2f" % value


def better(order, a, b):
    """True when score ``a`` beats score ``b`` (b may be None)."""
    if b is None:
        return True
    if a is None:
        return False
    return a > b if order == "high" else a < b


class ArcadeScores:
    """Score storage and rankings.  ``manager`` is the ArcadeManager."""

    def __init__(self, manager):
        self.manager = manager
        self._ready = False
        self._recent = {}

    # ---- plumbing --------------------------------------------------------------------
    @property
    def host(self):
        return self.manager.host

    @contextmanager
    def _conn(self):
        with self.host.db() as db:
            self._ensure(db)
            yield db

    SCORE_COLUMNS = ("run_key", "user_id", "game_id", "board", "score", "final", "created_at", "updated_at")
    DUEL_COLUMNS = ("id", "challenger_id", "opponent_id", "game_id", "board", "status", "challenger_score",
                    "opponent_score", "challenger_final", "opponent_final", "winner_id", "created_at",
                    "updated_at", "expires_at")

    @staticmethod
    def _retire_old_table(db, table, wanted):
        """A table left by an earlier build with a different layout would break every game page.  Keep its data under a
        new name and let the current layout be created fresh."""
        have = [row[1] for row in db.execute("PRAGMA table_info(%s)" % table).fetchall()]
        if have and not all(column in have for column in wanted):
            for index in ("arcade_scores_board", "arcade_scores_user", "arcade_duels_challenger", "arcade_duels_opponent"):
                db.execute("DROP INDEX IF EXISTS %s" % index)
            db.execute("ALTER TABLE %s RENAME TO %s_old_%d" % (table, table, int(time.time())))

    def _ensure(self, db):
        if self._ready:
            return
        self._retire_old_table(db, "arcade_scores", self.SCORE_COLUMNS)
        self._retire_old_table(db, "arcade_duels", self.DUEL_COLUMNS)
        db.execute("CREATE TABLE IF NOT EXISTS arcade_scores (run_key TEXT PRIMARY KEY, user_id INTEGER NOT NULL, "
                   "game_id TEXT NOT NULL, board TEXT NOT NULL DEFAULT 'main', score REAL NOT NULL, "
                   "final INTEGER NOT NULL DEFAULT 0, created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, "
                   "duel_id INTEGER NOT NULL DEFAULT 0)")
        db.execute("CREATE INDEX IF NOT EXISTS arcade_scores_board ON arcade_scores(game_id, board, user_id)")
        db.execute("CREATE INDEX IF NOT EXISTS arcade_scores_user ON arcade_scores(user_id)")
        db.execute("""CREATE TABLE IF NOT EXISTS arcade_duels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            challenger_id INTEGER NOT NULL,
            opponent_id INTEGER NOT NULL,
            game_id TEXT NOT NULL,
            board TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            challenger_score REAL,
            opponent_score REAL,
            challenger_final INTEGER NOT NULL DEFAULT 0,
            opponent_final INTEGER NOT NULL DEFAULT 0,
            winner_id INTEGER,
            created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL,
            expires_at INTEGER NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS arcade_duels_challenger ON arcade_duels(challenger_id, status, updated_at)")
        db.execute("CREATE INDEX IF NOT EXISTS arcade_duels_opponent ON arcade_duels(opponent_id, status, updated_at)")
        # One row per ping: who should hear about which duel change (see notifications()).
        db.execute("""CREATE TABLE IF NOT EXISTS arcade_duel_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            recipient_id INTEGER NOT NULL,
            duel_id INTEGER NOT NULL,
            kind TEXT NOT NULL,
            created_at INTEGER NOT NULL
        )""")
        db.execute("CREATE INDEX IF NOT EXISTS arcade_duel_events_recipient ON arcade_duel_events(recipient_id, event_id)")
        self._ready = True

    def names(self, ids):
        wanted = sorted({int(i) for i in ids if i})
        try:
            found = self.host.display_names(wanted) if wanted else {}
        except Exception:
            found = {}
        return {i: str(found.get(i) or "user %d" % i) for i in wanted}

    def gold_map(self, champion_uid=None):
        """{user_id: 'champion' | 'shiny'} for the golden usernames.  The champion is whoever is first in the overall
        standings; shiny names are handed out by hand and come from the host (optional, so a plain host still works)."""
        gold = {}
        try:
            for uid in (self.host.shiny_ids() if hasattr(self.host, "shiny_ids") else ()):
                gold[int(uid)] = "shiny"
        except Exception:
            pass
        if champion_uid:
            gold[int(champion_uid)] = "champion"
        return gold

    @staticmethod
    def who(uid, text, gold, extra=""):
        """A player's name as HTML: golden for the champion and for shiny accounts."""
        kind = (gold or {}).get(int(uid))
        label = esc(text)
        if kind == "champion":
            return ('<span class="gold-name gold-name-champion"%s data-gold-text="%s">%s</span>'
                    % (extra, _attr(text), label))
        if kind == "shiny":
            return '<span class="gold-name gold-name-shiny"%s data-gold-text="%s">%s</span>' % (extra, _attr(text), label)
        return label

    def scored_games(self):
        return [g for g in self.manager.games() if g.get("score")]

    @staticmethod
    def board_ids(game):
        return [b["id"] for b in game["score"]["boards"]]

    @staticmethod
    def board_label(game, board_id):
        for item in game["score"]["boards"]:
            if item["id"] == board_id:
                return item["label"]
        return board_id

    def normalize_board(self, game, board):
        """The board id to use for ``game`` ('' when unknown)."""
        ids = self.board_ids(game)
        board = str(board or "").strip().lower()
        if not board and len(ids) == 1:
            return ids[0]
        return board if board in ids else ""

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

    # ---- submitting scores -----------------------------------------------------------
    def submit(self, uid, game, data):
        """Record one score report.  Returns a JSON-able dict; raises ValueError for a bad request."""
        cfg = game.get("score")
        if not cfg:
            raise ValueError("This game does not report scores")
        if not isinstance(data, dict):
            raise ValueError("Invalid score")
        board = self.normalize_board(game, data.get("board"))
        if not board:
            raise ValueError("Unknown board")
        try:
            value = float(data.get("v"))
            run = int(data.get("run", 1))
        except (TypeError, ValueError):
            raise ValueError("Invalid score")
        if not math.isfinite(value) or value <= 0 or value > cfg["max"]:
            raise ValueError("Score out of range")
        value = round(value, 3)
        over = bool(data.get("over"))
        order = cfg["order"]
        try:
            duel_id = int(data.get("duel_id") or 0)
        except (TypeError, ValueError):
            raise ValueError("Invalid duel")
        if order == "low" and not over:
            if duel_id:
                self._check_duel_submission(uid, duel_id, game["id"], board)
            return {"ok": True, "ignored": True}  # a running clock is not a result
        if not self._rate_ok(uid):
            raise ValueError("Too many score updates, slow down")
        page = re.sub(r"[^0-9a-f]", "", str(data.get("page") or "")[:32]) or "x"
        run = max(0, min(run, 1000000))
        run_key = hashlib.sha256(("%d|%s|%d|%s|%s" % (uid, page, run, game["id"], board)).encode("utf-8")).hexdigest()[:32]
        now = int(time.time())
        result = {"ok": True}
        with self._conn() as db:
            previous = self._best(db, uid, game["id"], board, order)
            duel_result = None
            if duel_id:
                # Keep in-progress duel scores out of the public game leaderboard.  The
                # result is published for both players only after the match is complete.
                duel_result = self._record_duel_score(db, uid, duel_id, game, board, value, over, now)
            else:
                row = db.execute("SELECT score, final FROM arcade_scores WHERE run_key=?", (run_key,)).fetchone()
                if row is None:
                    db.execute("INSERT INTO arcade_scores(run_key,user_id,game_id,board,score,final,created_at,updated_at) "
                               "VALUES(?,?,?,?,?,?,?,?)", (run_key, uid, game["id"], board, value, 1 if over else 0, now, now))
                else:
                    keep = row["score"] if not better(order, value, row["score"]) else value
                    db.execute("UPDATE arcade_scores SET score=?, final=?, updated_at=? WHERE run_key=?",
                               (keep, 1 if (over or row["final"]) else 0, now, run_key))
            current = self._best(db, uid, game["id"], board, order)
            result["best"] = current
            result["new_best"] = bool(better(order, current, previous) and (previous is None or current != previous))
            result["rank"] = self._rank_of(db, game["id"], board, order, current)
            result["message"] = "%s: %s" % (cfg["label"], format_value(game, value))
            if result["new_best"]:
                result["message"] += " - new personal best, rank %d" % result["rank"]
            if duel_result:
                result["duel"] = duel_result
        if result.get("new_best") or duel_result:
            try:
                self.host.scores_changed()  # the best-player title may just have moved
            except AttributeError:
                pass
        return result

    # ---- duels -----------------------------------------------------------------------
    def _check_duel_submission(self, uid, duel_id, game_id, board):
        """Validate a duel before accepting a participant's score update."""
        with self._conn() as db:
            row = db.execute("SELECT * FROM arcade_duels WHERE id=?", (duel_id,)).fetchone()
            self._validate_duel_row(row, uid, game_id, board)
        return row

    @staticmethod
    def _validate_duel_row(row, uid, game_id=None, board=None):
        if not row:
            raise ValueError("That duel was not found")
        if row["status"] != "accepted" or int(row["expires_at"]) < int(time.time()):
            raise ValueError("That duel is no longer active")
        uid = int(uid)
        if uid not in (int(row["challenger_id"]), int(row["opponent_id"])):
            raise ValueError("You are not a player in that duel")
        if game_id is not None and (row["game_id"] != game_id or row["board"] != board):
            raise ValueError("This game does not match the duel")
        is_challenger = uid == int(row["challenger_id"])
        already_final = row["challenger_final"] if is_challenger else row["opponent_final"]
        if already_final:
            raise ValueError("You have already submitted your duel result")
        return row

    @staticmethod
    def _add_event(db, recipient_id, duel_id, kind, now):
        db.execute("INSERT INTO arcade_duel_events(recipient_id,duel_id,kind,created_at) VALUES(?,?,?,?)",
                   (int(recipient_id), int(duel_id), kind, int(now)))

    def _record_duel_score(self, db, uid, duel_id, game, board, value, over, now):
        row = db.execute("SELECT * FROM arcade_duels WHERE id=?", (duel_id,)).fetchone()
        self._validate_duel_row(row, uid, game["id"], board)
        challenger = int(row["challenger_id"]) == int(uid)
        score_column = "challenger_score" if challenger else "opponent_score"
        final_column = "challenger_final" if challenger else "opponent_final"
        old = row[score_column]
        best = value if old is None or better(game["score"]["order"], value, old) else old
        final = 1 if over else int(row[final_column])
        db.execute("UPDATE arcade_duels SET %s=?, %s=?, updated_at=? WHERE id=?" %
                   (score_column, final_column), (best, final, now, duel_id))
        refreshed = db.execute("SELECT * FROM arcade_duels WHERE id=?", (duel_id,)).fetchone()
        if refreshed["challenger_final"] and refreshed["opponent_final"]:
            a, b = refreshed["challenger_score"], refreshed["opponent_score"]
            if a == b:
                winner = None
            else:
                winner = int(refreshed["challenger_id"] if better(game["score"]["order"], a, b)
                             else refreshed["opponent_id"])
            db.execute("UPDATE arcade_duels SET status='completed', winner_id=?, updated_at=? WHERE id=?",
                       (winner, now, duel_id))
            self._publish_duel_scores(db, duel_id, game, refreshed, now)
            for player in (int(refreshed["challenger_id"]), int(refreshed["opponent_id"])):
                self._add_event(db, player, duel_id, "completed", now)
            status = "completed"
        else:
            winner = None
            status = "accepted"
        return {"id": int(duel_id), "status": status, "your_score": best,
                "your_result_submitted": bool(final), "winner_id": winner}

    @staticmethod
    def _publish_duel_scores(db, duel_id, game, duel, now):
        """Add a settled match to the normal leaderboard exactly once per participant."""
        for user_id, score in ((int(duel["challenger_id"]), duel["challenger_score"]),
                               (int(duel["opponent_id"]), duel["opponent_score"])):
            if score is None:
                continue
            run_key = hashlib.sha256(("duel|%d|%d|%s|%s" %
                                      (int(duel_id), user_id, game["id"], duel["board"])).encode("utf-8")).hexdigest()[:32]
            db.execute("INSERT OR IGNORE INTO arcade_scores(run_key,user_id,game_id,board,score,final,created_at,updated_at) "
                       "VALUES(?,?,?,?,?,1,?,?)",
                       (run_key, user_id, game["id"], duel["board"], float(score), int(duel["created_at"]), int(now)))

    def publish_chess_match(self, db, match_id, white_id, black_id, result, now):
        """Record one finished chess match on the cumulative match-points board (win 3, draw 1, loss nothing).

        Chess settles inside its own transaction, so the caller passes its open connection; every statement joins
        that transaction and commits with it.  A deterministic run key makes each match count exactly once per
        player (INSERT OR IGNORE), and the stored score is the player's running total, so the board's best-per-
        player ranking is the cumulative-points ranking."""
        white_id, black_id = int(white_id), int(black_id)
        if result == "1/2-1/2":
            pairs = ((white_id, 1), (black_id, 1))
        elif result == "1-0":
            pairs = ((white_id, 3),)
        elif result == "0-1":
            pairs = ((black_id, 3),)
        else:
            return
        game = self.manager.game("chess")
        boards = self.board_ids(game) if game and game.get("score") else []
        board = boards[0] if boards else "points"
        self._ensure(db)
        now = int(now)
        for uid, points in pairs:
            total = db.execute("SELECT COALESCE(SUM(score), 0) AS total FROM arcade_scores "
                               "WHERE user_id=? AND game_id=? AND board=?", (uid, "chess", board)).fetchone()["total"]
            run_key = hashlib.sha256(("chess|%d|%d" % (int(match_id), uid)).encode("utf-8")).hexdigest()[:32]
            db.execute("INSERT OR IGNORE INTO arcade_scores(run_key,user_id,game_id,board,score,final,created_at,updated_at) "
                       "VALUES(?,?,?,?,?,1,?,?)",
                       (run_key, uid, "chess", board, float(total) + points, now, now))

    def create_duel(self, challenger_id, opponent_id, game_id, board=""):
        challenger_id, opponent_id = int(challenger_id), int(opponent_id)
        if challenger_id == opponent_id:
            raise ValueError("Choose another player for your challenge")
        game = self.manager.game(str(game_id or ""))
        if not game or not game.get("score") or game.get("chess"):
            raise ValueError("Choose a game with a scoreboard")
        board = self.normalize_board(game, board)
        if not board:
            raise ValueError("Choose a valid game board")
        users_fn = getattr(self.host, "users", None)
        eligible = {int(user_id) for user_id, _ in (users_fn() if callable(users_fn) else [])}
        if opponent_id not in eligible:
            raise ValueError("That player is not available for challenges")
        now = int(time.time())
        with self._conn() as db:
            db.execute("UPDATE arcade_duels SET status='expired', updated_at=? WHERE status IN ('pending','accepted') AND expires_at<?",
                       (now, now))
            pending = db.execute("SELECT COUNT(*) AS n FROM arcade_duels WHERE challenger_id=? AND opponent_id=? "
                                 "AND game_id=? AND board=? AND status='pending'",
                                 (challenger_id, opponent_id, game["id"], board)).fetchone()["n"]
            if pending:
                raise ValueError("You already have a pending challenge for that player and game")
            count = db.execute("SELECT COUNT(*) AS n FROM arcade_duels WHERE challenger_id=? AND status='pending'",
                               (challenger_id,)).fetchone()["n"]
            if count >= 20:
                raise ValueError("You have too many pending challenges")
            cursor = db.execute("INSERT INTO arcade_duels(challenger_id,opponent_id,game_id,board,status,created_at,updated_at,expires_at) "
                                "VALUES(?,?,?,?, 'pending',?,?,?)",
                                (challenger_id, opponent_id, game["id"], board, now, now, now + DUEL_TTL))
            self._add_event(db, opponent_id, cursor.lastrowid, "challenge", now)
            return int(cursor.lastrowid)

    def duel_action(self, duel_id, uid, action):
        try:
            duel_id, uid = int(duel_id), int(uid)
        except (TypeError, ValueError):
            raise ValueError("That duel was not found")
        now = int(time.time())
        expired = False
        with self._conn() as db:
            row = db.execute("SELECT * FROM arcade_duels WHERE id=?", (duel_id,)).fetchone()
            if not row:
                raise ValueError("That duel was not found")
            if int(row["expires_at"]) < now and row["status"] in ("pending", "accepted"):
                db.execute("UPDATE arcade_duels SET status='expired',updated_at=? WHERE id=?", (now, duel_id))
                expired = True
            else:
                if action in ("accept", "decline"):
                    if uid != int(row["opponent_id"]) or row["status"] != "pending":
                        raise ValueError("Only the challenged player can respond to this invitation")
                    status = "accepted" if action == "accept" else "declined"
                elif action == "cancel":
                    if uid != int(row["challenger_id"]) or row["status"] != "pending":
                        raise ValueError("Only the challenger can cancel a pending invitation")
                    status = "cancelled"
                else:
                    raise ValueError("Unknown duel action")
                db.execute("UPDATE arcade_duels SET status=?,updated_at=? WHERE id=?", (status, now, duel_id))
                # Tell the other player: the challenger hears about accept/decline, the opponent about a cancel.
                other = int(row["opponent_id"] if action == "cancel" else row["challenger_id"])
                self._add_event(db, other, duel_id, {"accept": "accepted", "decline": "declined", "cancel": "cancelled"}[action], now)
        if expired:
            raise ValueError("That duel has expired")
        return status

    NOTIFY_KINDS = ("challenge", "accepted", "declined", "cancelled", "completed")

    def notifications(self, uid, after=0, bootstrap=False):
        """Pings for ``uid`` newer than the ``after`` cursor, plus how many challenges are waiting for an answer.

        A browser that has never polled (``bootstrap``) is told about challenges still waiting for it (up to 5) so a
        challenge sent while you were away still pings once, but old accepted/declined/finished news is not replayed."""
        uid, after = int(uid), max(0, int(after))
        now = int(time.time())
        with self._conn() as db:
            db.execute("UPDATE arcade_duels SET status='expired',updated_at=? WHERE status IN ('pending','accepted') AND expires_at<?",
                       (now, now))
            cursor = int(db.execute("SELECT COALESCE(MAX(event_id),0) AS m FROM arcade_duel_events WHERE recipient_id=?",
                                    (uid,)).fetchone()["m"])
            if bootstrap:
                rows = db.execute(
                    "SELECT e.event_id,e.duel_id,e.kind FROM arcade_duel_events e JOIN arcade_duels d ON d.id=e.duel_id "
                    "WHERE e.recipient_id=? AND e.kind='challenge' AND d.status='pending' ORDER BY e.event_id DESC LIMIT 5",
                    (uid,)).fetchall()[::-1]
            else:
                rows = db.execute("SELECT event_id,duel_id,kind FROM arcade_duel_events WHERE recipient_id=? AND event_id>? "
                                  "ORDER BY event_id LIMIT 20", (uid, after)).fetchall()
                if rows:
                    cursor = int(rows[-1]["event_id"])  # a full page leaves the rest for the next poll
            pending = int(db.execute("SELECT COUNT(*) AS n FROM arcade_duels WHERE opponent_id=? AND status='pending'",
                                     (uid,)).fetchone()["n"])
            duels = {}
            for row in rows:
                found = db.execute("SELECT * FROM arcade_duels WHERE id=?", (int(row["duel_id"]),)).fetchone()
                if found:
                    duels[int(row["duel_id"])] = dict(found)
        people = set()
        for duel in duels.values():
            people.update((int(duel["challenger_id"]), int(duel["opponent_id"])))
        names = self.names(people)
        items = []
        for row in rows:
            duel = duels.get(int(row["duel_id"]))
            if not duel:
                continue
            game = self.manager.game(duel["game_id"])
            title = game["title"] if game else duel["game_id"]
            board = self.board_label(game, duel["board"]) if game else duel["board"]
            what = title if not game or len(self.board_ids(game)) < 2 else "%s (%s)" % (title, board)
            mine_is_challenger = uid == int(duel["challenger_id"])
            other = names.get(int(duel["opponent_id"] if mine_is_challenger else duel["challenger_id"]), "A player")
            kind = row["kind"]
            url = "/arcade/duels"
            if kind == "challenge":
                heading, text = "Duel challenge", "%s challenged you to %s" % (other, what)
            elif kind == "accepted":
                heading, text = "Duel accepted", "%s accepted your %s challenge. Play your run!" % (other, what)
                if game:
                    url = self.game_url(game["id"], duel["board"], duel["id"])
            elif kind == "declined":
                heading, text = "Duel declined", "%s declined your %s challenge" % (other, what)
            elif kind == "cancelled":
                heading, text = "Duel cancelled", "%s cancelled their %s challenge" % (other, what)
            else:
                winner = duel.get("winner_id")
                outcome = "It was a tie" if winner is None else ("You won" if int(winner) == uid else "You lost")
                heading, text = "Duel finished", "%s against %s in %s" % (outcome, other, what)
            items.append({"id": int(row["event_id"]), "duel": int(duel["id"]), "kind": kind, "title": heading,
                          "body": text, "url": url})
        return {"ok": True, "user_id": uid, "cursor": cursor, "pending": pending, "notifications": items}

    def get_duel(self, duel_id):
        try:
            duel_id = int(duel_id)
        except (TypeError, ValueError):
            return None
        with self._conn() as db:
            row = db.execute("SELECT * FROM arcade_duels WHERE id=?", (duel_id,)).fetchone()
        return dict(row) if row else None

    def duels_for(self, uid, limit=60):
        uid, now = int(uid), int(time.time())
        with self._conn() as db:
            db.execute("UPDATE arcade_duels SET status='expired',updated_at=? WHERE status IN ('pending','accepted') AND expires_at<?",
                       (now, now))
            rows = db.execute("SELECT * FROM arcade_duels WHERE challenger_id=? OR opponent_id=? "
                              "ORDER BY updated_at DESC,id DESC LIMIT ?", (uid, uid, int(limit))).fetchall()
        return [dict(row) for row in rows]

    def duel_standings(self):
        """Completed-match records, including each player's current consecutive win streak."""
        with self._conn() as db:
            rows = db.execute("SELECT * FROM arcade_duels WHERE status='completed' "
                              "ORDER BY updated_at DESC,id DESC").fetchall()
        players = {}
        for duel in rows:
            winner = duel["winner_id"]
            for user_id, other_id in ((int(duel["challenger_id"]), int(duel["opponent_id"])),
                                      (int(duel["opponent_id"]), int(duel["challenger_id"]))):
                stats = players.setdefault(user_id, {"uid": user_id, "duels": 0, "wins": 0,
                                                      "losses": 0, "ties": 0, "results": []})
                stats["duels"] += 1
                if winner is None:
                    stats["ties"] += 1
                    stats["results"].append("tie")
                elif int(winner) == user_id:
                    stats["wins"] += 1
                    stats["results"].append("win")
                else:
                    stats["losses"] += 1
                    stats["results"].append("loss")
        for stats in players.values():
            streak = 0
            for result in stats["results"]:
                if result != "win":
                    break
                streak += 1
            stats["streak"] = streak
            del stats["results"]
        ranking = sorted(players.values(), key=lambda p: (-p["wins"], -p["streak"], -p["duels"], p["uid"]))
        return {"players": ranking, "duels": len(rows)}

    def _best(self, db, uid, game_id, board, order):
        fn = "MAX" if order == "high" else "MIN"
        row = db.execute("SELECT %s(score) AS best FROM arcade_scores WHERE user_id=? AND game_id=? AND board=?" % fn,
                         (uid, game_id, board)).fetchone()
        return row["best"] if row and row["best"] is not None else None

    def _rank_of(self, db, game_id, board, order, best):
        if best is None:
            return 0
        fn, op = ("MAX", ">") if order == "high" else ("MIN", "<")
        row = db.execute("SELECT COUNT(*) AS n FROM (SELECT user_id, %s(score) AS b FROM arcade_scores WHERE game_id=? AND board=? "
                         "GROUP BY user_id) WHERE b %s ?" % (fn, op), (game_id, board, best)).fetchone()
        return int(row["n"]) + 1

    def remove_scores(self, game_id, user_id, board=""):
        with self._conn() as db:
            if board:
                cursor = db.execute("DELETE FROM arcade_scores WHERE game_id=? AND user_id=? AND board=?", (game_id, user_id, board))
            else:
                cursor = db.execute("DELETE FROM arcade_scores WHERE game_id=? AND user_id=?", (game_id, user_id))
            return cursor.rowcount

    def can_manage_records(self, uid):
        """True only for accounts explicitly configured as Filed superusers/root users."""
        checker = getattr(self.host, "is_superuser", None)
        if not callable(checker):
            return False
        try:
            return bool(checker(int(uid)))
        except (TypeError, ValueError, OSError):
            return False

    @staticmethod
    def record_reset_form(game_id, board, user_id, csrf, return_to):
        """A CSRF-protected form for resetting one player's results on one board."""
        return ('<form method="post" action="/arcade/records/reset" '
                'class="arcade-duel-action-form arcade-record-reset-form" '
                'onsubmit="return confirm(&quot;Reset this player&#39;s record on this board?&quot;);">'
                '<input type="hidden" name="csrf" value="%s">'
                '<input type="hidden" name="game" value="%s">'
                '<input type="hidden" name="board" value="%s">'
                '<input type="hidden" name="user" value="%d">'
                '<input type="hidden" name="return_to" value="%s">'
                '<button type="submit" class="link-button">Reset record</button></form>' %
                (_attr(csrf), _attr(game_id), _attr(board), int(user_id), _attr(return_to)))

    # ---- leaderboards ----------------------------------------------------------------
    def board_entries(self, game, board, limit=None):
        """Best score per player on one board, ranked: [{rank, uid, best, plays, first_at, last_at}]."""
        order = game["score"]["order"]
        fn = "MAX" if order == "high" else "MIN"
        with self._conn() as db:
            rows = db.execute("SELECT user_id, %s(score) AS best, COUNT(*) AS plays, MIN(created_at) AS first_at, "
                              "MAX(updated_at) AS last_at FROM arcade_scores WHERE game_id=? AND board=? GROUP BY user_id"
                              % fn, (game["id"], board)).fetchall()
        entries = [{"uid": int(r["user_id"]), "best": r["best"], "plays": int(r["plays"]),
                    "first_at": int(r["first_at"]), "last_at": int(r["last_at"])} for r in rows]
        sign = -1 if order == "high" else 1
        entries.sort(key=lambda e: (sign * e["best"], e["first_at"], e["uid"]))
        for index, entry in enumerate(entries, 1):
            entry["rank"] = index
        return entries[:limit] if limit else entries

    def standings(self):
        """Everything the scoreboard needs: ranked boards, per-player totals, records."""
        games = {g["id"]: g for g in self.scored_games()}
        boards = {}
        players = {}
        with self._conn() as db:
            rows = db.execute("SELECT game_id, board, user_id, MAX(score) AS hi, MIN(score) AS lo, COUNT(*) AS plays, "
                              "MIN(created_at) AS first_at, MAX(updated_at) AS last_at FROM arcade_scores "
                              "GROUP BY game_id, board, user_id").fetchall()
        for r in rows:
            game = games.get(r["game_id"])
            if not game or r["board"] not in self.board_ids(game):
                continue
            order = game["score"]["order"]
            boards.setdefault((r["game_id"], r["board"]), []).append({
                "uid": int(r["user_id"]), "best": r["hi"] if order == "high" else r["lo"], "plays": int(r["plays"]),
                "first_at": int(r["first_at"]), "last_at": int(r["last_at"])})
        records = []
        for (game_id, board), entries in boards.items():
            order = games[game_id]["score"]["order"]
            sign = -1 if order == "high" else 1
            entries.sort(key=lambda e: (sign * e["best"], e["first_at"], e["uid"]))
            for index, entry in enumerate(entries, 1):
                entry["rank"] = index
                player = players.setdefault(entry["uid"], {"uid": entry["uid"], "game_points": {}, "firsts": 0, "runs": 0,
                                                           "games": set(), "last_at": 0})
                points = POINTS[index - 1] if index <= len(POINTS) else 1
                player["game_points"][game_id] = max(player["game_points"].get(game_id, 0), points)
                player["runs"] += entry["plays"]
                player["games"].add(game_id)
                player["last_at"] = max(player["last_at"], entry["last_at"])
                if index == 1:
                    player["firsts"] += 1
                    records.append({"game": game_id, "board": board, "uid": entry["uid"], "best": entry["best"]})
        for player in players.values():
            player["points"] = sum(player["game_points"].values())
        ranking = sorted(players.values(), key=lambda p: (-p["points"], -p["firsts"], -p["runs"], p["uid"]))
        return {"games": games, "boards": boards, "players": players, "ranking": ranking, "records": records}

    def totals(self):
        with self._conn() as db:
            row = db.execute("SELECT COUNT(*) AS runs, COUNT(DISTINCT user_id) AS players FROM arcade_scores").fetchone()
            per_game = db.execute("SELECT game_id, COUNT(*) AS runs, COUNT(DISTINCT user_id) AS players FROM arcade_scores "
                                  "GROUP BY game_id ORDER BY runs DESC").fetchall()
            daily = db.execute("SELECT created_at FROM arcade_scores WHERE created_at > ?", (int(time.time()) - 30 * 86400,)).fetchall()
        return {"runs": int(row["runs"]), "players": int(row["players"]),
                "per_game": [(r["game_id"], int(r["runs"]), int(r["players"])) for r in per_game],
                "recent": [int(r["created_at"]) for r in daily]}














    # ---- html helpers ----------------------------------------------------------------

    @staticmethod
    def _table(headers, rows, empty="Nothing yet."):
        if not rows:
            return "<p>%s</p>" % esc(empty)
        head = "".join("<th>%s</th>" % esc(h) for h in headers)
        body = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % cell for cell in row) for row in rows)
        return '<table class="file-table filed-storage-table"><thead><tr>%s</tr></thead><tbody>%s</tbody></table>' % (head, body)

    def game_url(self, game_id, board="", duel_id=None):
        return self.manager.game_url(game_id, board, duel_id)

    def _game_link(self, game, board=""):
        return '<a href="%s">%s</a>' % (_attr(self.game_url(game["id"], board)), esc(game["title"]))

    def _board_page_url(self, game_id, board=""):
        query = {"game": game_id}
        if board:
            query["board"] = board
        return "/arcade/scoreboard?" + urlencode(query)

    def challenge_form_html(self, uid, csrf, game=None, board=""):
        """A small challenge form, optionally pinned to the game currently being viewed."""
        users_fn = getattr(self.host, "users", None)
        users = [(int(other), str(name)) for other, name in (users_fn() if callable(users_fn) else [])
                 if int(other) != int(uid)]
        if not users:
            return '<p class="arcade-muted">No players to challenge.</p>'
        user_options = ''.join('<option value="%d">%s</option>' % (other, esc(name)) for other, name in users)
        if game:
            selected_board = self.normalize_board(game, board) or self.board_ids(game)[0]
            hidden_game = '<input type="hidden" name="game" value="%s"><input type="hidden" name="board" value="%s">' % (
                _attr(game["id"]), _attr(selected_board))
            game_picker = ''
        else:
            choices = []
            for item in self.scored_games():
                if item.get("chess"):
                    continue  # chess matches are created and settled in the chess lobby, not through duels
                for item_board in item["score"]["boards"]:
                    value = item["id"] + "|" + item_board["id"]
                    choices.append('<option value="%s">%s — %s</option>' %
                                   (_attr(value), esc(item["title"]), esc(item_board["label"])))
            if not choices:
                return '<p class="arcade-muted">No scored games.</p>'
            hidden_game = ''
            game_picker = '<label>Game and board <select name="game_board" required>%s</select></label>' % ''.join(choices)
        return ('<form method="post" action="/arcade/duels/create" class="arcade-duel-form arcade-challenge-form">'
                '<input type="hidden" name="csrf" value="%s">%s'
                '<label>Challenge <select name="opponent" required>%s</select></label>%s '
                '<button type="submit" class="link-button">Send challenge</button></form>' %
                (_attr(csrf), hidden_game, user_options, game_picker))

    def scoreboard_page_html(self, uid, csrf):
        data = self.standings()
        totals = self.totals()
        duel_data = self.duel_standings()
        names = self.names([p["uid"] for p in data["ranking"]] + [r["uid"] for r in data["records"]])
        duel_names = self.names(p["uid"] for p in duel_data["players"])
        gold = self.gold_map(data["ranking"][0]["uid"] if data["ranking"] else None)
        ranking_rows = []
        for place, player in enumerate(data["ranking"][:30], 1):
            cls = ' class="arcade-me"' if player["uid"] == uid else ""
            ranking_rows.append([
                '<span%s>%d</span>' % (cls, place),
                '<span%s>%s</span>' % (cls, self.who(player["uid"], names[player["uid"]], gold)),
                '<strong>%s</strong>' % player["points"], str(player["firsts"]),
                str(len(player["games"])), str(player["runs"]),
            ])
        leader = data["ranking"][0] if data["ranking"] else None
        if leader:
            leader_html = ('<div class="arcade-leader-card arcade-leader-gold">'
                           '<span class="arcade-eyebrow">&#9819; Best arcade player &#9819;</span>'
                           '<strong>%s</strong><span>%s points · %s board wins</span></div>' %
                           (self.who(leader["uid"], names[leader["uid"]], gold), leader["points"], leader["firsts"]))
        else:
            leader_html = ('<div class="arcade-leader-card arcade-leader-empty"><span class="arcade-eyebrow">Overall champion</span>'
                           '<strong>No champion yet</strong><span>Play a scored game to start the standings.</span></div>')
        can_reset = self.can_manage_records(uid)
        records_rows = []
        for record in data["records"]:
            game = data["games"].get(record["game"])
            if not game:
                continue
            row = [
                self._game_link(game, record["board"]), esc(self.board_label(game, record["board"])),
                self.who(record["uid"], names.get(record["uid"], "Player"), gold), esc(format_value(game, record["best"])),
            ]
            if can_reset:
                row.append(self.record_reset_form(game["id"], record["board"], record["uid"], csrf,
                                                  self.game_url(game["id"], record["board"])))
            records_rows.append(row)
        game_firsts = {}
        for record in data["records"]:
            key = (record["game"], record["uid"])
            game_firsts[key] = game_firsts.get(key, 0) + 1
        champions_rows = []
        for game_id, game in sorted(data["games"].items(), key=lambda pair: pair[1]["title"].casefold()):
            candidates = [player for player in data["ranking"] if game_id in player["game_points"]]
            if not candidates:
                continue
            champion = sorted(candidates, key=lambda player: (
                -player["game_points"][game_id], -game_firsts.get((game_id, player["uid"]), 0),
                -player["runs"], player["uid"]))[0]
            champions_rows.append([
                self._game_link(game), self.who(champion["uid"], names.get(champion["uid"], "Player"), gold),
                str(game_firsts.get((game_id, champion["uid"]), 0)), str(champion["game_points"][game_id]),
            ])
        stats = [("Players", totals["players"]), ("Recorded runs", totals["runs"]),
                 ("Scored games", len(data["games"])), ("Duels settled", duel_data["duels"])]
        stats_html = ''.join('<div class="arcade-stat"><span>%s</span><strong>%s</strong></div>' %
                             (esc(label), format(value, ",")) for label, value in stats)
        duel_rows = [[str(place), self.who(player["uid"], duel_names.get(player["uid"], "Player"), gold), str(player["wins"]),
                      str(player["losses"]), str(player["ties"]), str(player["streak"])]
                     for place, player in enumerate(duel_data["players"][:10], 1)]
        most_played = totals["per_game"][0] if totals["per_game"] else None
        most_played_text = ""
        if most_played:
            game = data["games"].get(most_played[0])
            game_name = game["title"] if game else most_played[0]
            most_played_text = '<p class="arcade-insight">Most played: <strong>%s</strong> · %s runs · %s players</p>' % (
                esc(game_name), format(most_played[1], ","), format(most_played[2], ","))
        return ('<div class="arcade-page arcade-scoreboard-page">'
                '<div class="arcade-page-heading"><div><p class="arcade-eyebrow">FILED ARCADE</p>'
                '<h1>Scoreboard</h1></div>'
                '<nav class="arcade-nav"><a href="/arcade/scoreboard">Scoreboard</a>'
                '<a href="/arcade/duels">Duels</a><a href="%s">All games</a></nav></div>' % "/?path=games%2Farcade"
                + '<div class="arcade-stats">%s</div>' % stats_html
                + most_played_text
                + leader_html
                + '<section class="arcade-section"><h2>Overall standings</h2>'
                  + self._table(["#", "Player", "Points", "1st places", "Games", "Runs"], ranking_rows,
                                "No scores yet.") + '</section>'
                + '<section class="arcade-section"><h2>Challenge a player</h2>'
                  + self.challenge_form_html(uid, csrf) + '</section>'
                + '<section class="arcade-section"><h2>Best players by game</h2>'
                  + self._table(["Game", "Top player", "Board wins", "Game points"], champions_rows,
                                "No game champions yet.") + '</section>'
                + '<section class="arcade-section"><h2>Duel standings</h2>'
                  + self._table(["#", "Player", "Wins", "Losses", "Ties", "Win streak"], duel_rows,
                                "No completed duels yet.") + '</section>'
                + '<section class="arcade-section"><h2>Current records</h2>'
                  + self._table(["Game", "Board", "Record holder", "Best result"] + (["Root actions"] if can_reset else []),
                                records_rows, "No records yet.") + '</section></div>')

    @staticmethod
    def _duel_action_form(duel_id, action, label, csrf):
        return ('<form method="post" action="/arcade/duels/%d/%s" class="arcade-duel-action-form">'
                '<input type="hidden" name="csrf" value="%s"><button type="submit" class="link-button">%s</button></form>' %
                (int(duel_id), _attr(action), _attr(csrf), esc(label)))

    def duels_page_html(self, uid, csrf):
        # Finished and cancelled duels are history; the page only lists duels that still need something from someone.
        duels = [d for d in self.duels_for(uid) if d["status"] not in ("completed", "cancelled")]
        participants = set()
        for duel in duels:
            participants.update((duel["challenger_id"], duel["opponent_id"]))
        names = self.names(participants)
        cards = []
        for duel in duels:
            challenger, opponent = int(duel["challenger_id"]), int(duel["opponent_id"])
            game = self.manager.game(duel["game_id"])
            title = game["title"] if game else duel["game_id"]
            board = self.board_label(game, duel["board"]) if game else duel["board"]
            relation = ("You challenged %s" % names.get(opponent, "a player") if int(uid) == challenger
                        else "%s challenged you" % names.get(challenger, "A player"))
            status = duel["status"].replace("_", " ").title()
            scores = ""
            if duel["status"] == "completed":
                score_a = format_value(game, duel["challenger_score"]) if game and duel["challenger_score"] is not None else "—"
                score_b = format_value(game, duel["opponent_score"]) if game and duel["opponent_score"] is not None else "—"
                scores = "%s: %s &nbsp;·&nbsp; %s: %s" % (
                    esc(names.get(challenger, "Player")), esc(score_a), esc(names.get(opponent, "Player")), esc(score_b))
            elif (int(uid) == challenger and duel["challenger_final"]) or (int(uid) == opponent and duel["opponent_final"]):
                scores = ""
            controls = ""
            if duel["status"] == "pending" and int(uid) == opponent:
                controls = (self._duel_action_form(duel["id"], "accept", "Accept", csrf)
                            + self._duel_action_form(duel["id"], "decline", "Decline", csrf))
            elif duel["status"] == "pending" and int(uid) == challenger:
                controls = self._duel_action_form(duel["id"], "cancel", "Cancel challenge", csrf)
            elif duel["status"] == "accepted" and game:
                my_final = bool(duel["challenger_final"] if int(uid) == challenger else duel["opponent_final"])
                if my_final:
                    controls = '<span class="arcade-duel-result">Result submitted</span>'
                else:
                    url = self.game_url(game["id"], duel["board"], duel["id"])
                    controls = '<a class="arcade-duel-play" href="%s">Play duel</a>' % _attr(url)
            elif duel["status"] == "completed":
                winner = duel["winner_id"]
                result = "It's a tie!" if winner is None else "%s won" % names.get(int(winner), "A player")
                controls = '<span class="arcade-duel-result">%s</span>' % esc(result)
            cards.append('<article class="arcade-duel-card"><div class="arcade-duel-card-top">'
                         '<span class="arcade-duel-status" data-status="%s">%s</span><span>#%d</span></div>'
                         '<h3>%s</h3><p>%s</p>%s'
                         '<p class="arcade-duel-relation">%s</p><div class="arcade-duel-actions">%s</div></article>' %
                         (_attr(duel["status"]), esc(status), int(duel["id"]), esc(title), esc(board),
                          '<p class="arcade-duel-scores">%s</p>' % scores if scores else "", esc(relation), controls))
        listing = ''.join(cards) if cards else (
            '<p class="arcade-muted">No duels yet.</p>')
        return ('<div class="arcade-page arcade-duels-page"><div class="arcade-page-heading"><div>'
                '<p class="arcade-eyebrow">FILED ARCADE</p><h1>Duels</h1></div>'
                '<nav class="arcade-nav"><a href="/arcade/scoreboard">Scoreboard</a>'
                '<a href="/arcade/duels">Duels</a><a href="%s">All games</a></nav></div>' % "/?path=games%2Farcade"
                + '<section class="arcade-section"><h2>Your challenges</h2><div class="arcade-duel-list">%s</div></section>' % listing
                + '<section class="arcade-section"><h2>Start a new duel</h2>'
                + self.challenge_form_html(uid, csrf) + '</section></div>')

    # ---- the in-game relay -----------------------------------------------------------
    def relay_script(self, game, csrf, page, board="", duel_id=None):
        """Page script that forwards scores from the game frame to the server."""
        cfg = {"url": "/arcade/%s/score" % game["id"], "csrf": csrf, "page": page,
               "board": board, "duel": int(duel_id or 0)}
        return ('<script type="text/javascript">(function(){var C=%s,f=document.getElementById("arcade-frame"),'
                's=document.getElementById("arcade-score-status"),pend={},timer=null,out=0;' % json.dumps(cfg).replace("</", "<\\/")
                + r'''
function say(t){if(s){s.textContent=t;}}
function key(d){return (d.board||"")+"|"+d.run;}
function body(d){return JSON.stringify({csrf:C.csrf,page:C.page,run:d.run,board:d.board||C.board||"",v:d.v,over:!!d.over,duel_id:C.duel||0});}
function done(){out--;}
function send(d,beacon){
  if(beacon&&navigator.sendBeacon){try{navigator.sendBeacon(C.url,new Blob([body(d)],{type:"application/json"}));return;}catch(e){}}
  var x=new XMLHttpRequest();out++;x.open("POST",C.url,true);x.setRequestHeader("Content-Type","application/json");
  x.onreadystatechange=function(){if(x.readyState!==4)return;var r=null;try{r=JSON.parse(x.responseText);}catch(e){}
    if(r&&r.ok&&r.message){say(r.message+(r.duel&&r.duel.your_result_submitted?" · Duel result submitted":""));}else if(r&&r.error){say(r.error);}
    done();};
  x.send(body(d));
}
function flush(beacon){if(timer){window.clearTimeout(timer);timer=null;}var k,list=[];for(k in pend){if(pend.hasOwnProperty(k)){list.push(pend[k]);}}pend={};for(var i=0;i<list.length;i++){send(list[i],beacon);}}
window.addEventListener("message",function(e){
  if(!f||e.source!==f.contentWindow){return;}var d=e.data;
  if(!d||d.filed!=="arcade-score"||typeof d.v!=="number"||!isFinite(d.v)){return;}
  if(C.board&&d.board&&d.board!==C.board){return;}
  if(!d.board&&C.board){d.board=C.board;}
  pend[key(d)]=d;
  if(d.over){flush(false);}else if(!timer){timer=window.setTimeout(function(){timer=null;flush(false);},4000);}
});
window.addEventListener("pagehide",function(){flush(true);});
document.addEventListener("visibilitychange",function(){if(document.hidden){flush(true);}});
})();</script>''')

    # ---- game page leaderboard -------------------------------------------------------
    def game_board_html(self, game, uid, board, csrf=""):
        """Leaderboard block shown under a game."""
        ids = self.board_ids(game)
        board = self.normalize_board(game, board) or ids[0]
        entries = self.board_entries(game, board)
        names = self.names(e["uid"] for e in entries)
        ranking = self.standings()["ranking"]
        gold = self.gold_map(ranking[0]["uid"] if ranking else None)
        can_reset = self.can_manage_records(uid)
        rows = []
        for entry in (entries if can_reset else entries[:10]):
            me = ' class="arcade-me"' if entry["uid"] == uid else ""
            row = ["<span%s>%d</span>" % (me, entry["rank"]), "<span%s>%s</span>" % (me, self.who(entry["uid"], names[entry["uid"]], gold)),
                   format_value(game, entry["best"]), str(entry["plays"])]
            if can_reset:
                row.append(self.record_reset_form(game["id"], board, entry["uid"], csrf,
                                                  self.game_url(game["id"], board)))
            rows.append(row)
        mine = next((e for e in entries if e["uid"] == uid), None)
        out = '<div class="arcade-board"><h3>%s</h3>' % esc("Leaderboard")
        if len(ids) > 1:
            links = []
            for b in game["score"]["boards"][:30]:
                label = esc(b["label"])
                links.append("<strong>%s</strong>" % label if b["id"] == board else
                             '<a href="%s">%s</a>' % (_attr(self.game_url(game["id"], b["id"])), label))
            out += '<p class="arcade-boards">%s</p>' % " &middot; ".join(links)
        out += self._table(["#", "Player", game["score"]["label"], "Runs"] + (["Root actions"] if can_reset else []),
                           rows, "No scores yet.")
        if mine and mine["rank"] > 10:
            out += "<p>You: #%d, %s</p>" % (mine["rank"], esc(format_value(game, mine["best"])))
        return out + "</div>"

    # ---- json ------------------------------------------------------------------------
    def scoreboard_json(self):
        data = self.standings()
        names = self.names([p["uid"] for p in data["ranking"]] + [r["uid"] for r in data["records"]])
        totals = self.totals()
        return {
            "ok": True,
            "players": [{"name": names[p["uid"]], "points": p["points"], "firsts": p["firsts"], "runs": p["runs"],
                         "games": len(p["games"])} for p in data["ranking"]],
            "records": [{"game": r["game"], "board": r["board"], "player": names[r["uid"]], "score": r["best"]} for r in data["records"]],
            "totals": {"players": totals["players"], "runs": totals["runs"], "games": len(data["games"]),
                       "boards": len(data["boards"])},
        }

    def board_json(self, game, board):
        board = self.normalize_board(game, board) or self.board_ids(game)[0]
        entries = self.board_entries(game, board, 100)
        names = self.names(e["uid"] for e in entries)
        return {"ok": True, "game": game["id"], "board": board, "order": game["score"]["order"], "unit": game["score"]["unit"],
                "entries": [{"rank": e["rank"], "player": names[e["uid"]], "score": e["best"], "runs": e["plays"]} for e in entries]}
