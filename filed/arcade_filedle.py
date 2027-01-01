"""Filedle: the Filed wordle.  Each day's word is a 5-letter word someone texted in the Filed chat.

The word for a day is picked once — the first time anyone opens the game that day — from the 5-letter
words in the public chat transcript that were sent before that day began (Mountain Time).  Only real
dictionary words (``arcade_filedle_words.txt``, from Open English WordNet) qualify, and guesses must be
real dictionary words too.  When the chat has no real word for the day, the pick falls back to a random
dictionary word and the game says so.  The pick is truly random (``secrets``) and stored, so everybody
gets the same word and nobody can steer it.  Words that were already a daily word in an earlier day are
never picked again.

Every guess is judged by the server, like chess: the word never reaches the browser until the game is
over, and a finished game cannot be replayed.  The game also keeps an archive of every daily word, who
texted it, and how everybody did that day — today's word stays secret (hidden from the archive and the
day log) until the day itself ends, so browsing can never leak it.

Actions (GET unless noted):  today, stats, archive, day?id=DATE, POST guess.
"""
import re
import secrets
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    _TZ = ZoneInfo("America/Denver")
except Exception:  # no tz database: fall back to the server's own clock
    _TZ = None

from .chat_store import read_chat_log

MAX_ATTRIBUTION = 24          # how many "who texted it" names the game shows before "+N more"
MAX_GUESSES = 6
RATE_WINDOW, RATE_LIMIT = 60.0, 300
WORD_RE = re.compile(r"[A-Za-z]+")
DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
COLORS = ("gray", "yellow", "green")
WORDS_PATH = Path(__file__).with_name("arcade_filedle_words.txt")
BOT_OPENERS = ("slate", "trace", "crane", "adieu", "audio")   # classic wordle openers, first one in the dictionary wins


def load_words():
    """The dictionary: 5-letter a-z words Filedle accepts as guesses and picks the daily word from."""
    words = set()
    for line in WORDS_PATH.read_text(encoding="utf-8").splitlines():
        word = line.strip()
        if len(word) == 5 and word.isascii() and word.isalpha() and word.islower():
            words.add(word)
    if not words:
        raise OSError("Filedle word list is empty or unreadable: %s" % WORDS_PATH)
    return frozenset(words)


WORDS = load_words()


def bot_game(word):
    """Deterministically play the day's word the way the Filedle bot does.

    Opens with a classic starter, then from the words still consistent with every
    piece of feedback so far picks the one whose letters are most common among the
    survivors (ties broken alphabetically).  Returns the guess list (at most
    MAX_GUESSES words); the bot solved the day when ``word`` is in it."""
    if not word or word not in WORDS:
        return []
    opener = next((w for w in BOT_OPENERS if w in WORDS), None) or sorted(WORDS)[0]
    guesses = [opener]
    if opener == word:
        return guesses
    seen = [(opener, guess_colors(word, opener))]
    tried = {opener}
    pool = WORDS
    for _ in range(MAX_GUESSES - 1):
        consistent = []
        for cand in pool:
            if cand in tried:
                continue
            if all(guess_colors(cand, g) == colors for g, colors in seen):
                consistent.append(cand)
        if not consistent:
            break
        counts = {}
        for cand in consistent:
            for letter in set(cand):
                counts[letter] = counts.get(letter, 0) + 1
        best = min(consistent, key=lambda cand: (-sum(counts[l] for l in set(cand)), cand))
        guesses.append(best)
        tried.add(best)
        if best == word:
            return guesses
        seen.append((best, guess_colors(word, best)))
        pool = consistent
    return guesses


class FiledleError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def now():
    return datetime.now(_TZ) if _TZ else datetime.now()


def today_key():
    return now().strftime("%Y-%m-%d")


def midnight_ts(day_key):
    """Epoch seconds of 00:00 on ``day_key`` in the game's timezone (Mountain Time)."""
    parts = [int(x) for x in day_key.split("-")]
    if _TZ:
        return int(datetime(parts[0], parts[1], parts[2], tzinfo=_TZ).timestamp())
    return int(datetime(*parts).timestamp())


def chat_tokens(text):
    """The 5-letter words in one chat message, lowercased, in order of appearance."""
    words = []
    for match in WORD_RE.finditer(text or ""):
        if len(match.group(0)) == 5:
            words.append(match.group(0).lower())
    return words


def guess_colors(answer, guess):
    """Wordle feedback per letter: green = right place, yellow = in the word, gray = not (left)."""
    result = ["gray"] * len(answer)
    remaining = {}
    for i, letter in enumerate(answer):
        if guess[i] == letter:
            result[i] = "green"
        else:
            remaining[letter] = remaining.get(letter, 0) + 1
    for i, letter in enumerate(guess):
        if result[i] != "green" and remaining.get(letter):
            result[i] = "yellow"
            remaining[letter] -= 1
    return result


class Filedle:
    """``manager`` is the ArcadeManager (it supplies ``host.db()``, ``host.display_names`` and ``host.chat_log``)."""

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
                db.execute("""CREATE TABLE IF NOT EXISTS filedle_days (
                    day TEXT PRIMARY KEY,
                    word TEXT NOT NULL DEFAULT '',
                    attribution TEXT NOT NULL DEFAULT '',
                    source TEXT NOT NULL DEFAULT 'chat',
                    picked_at INTEGER NOT NULL)""")
                cols = {row[1] for row in db.execute("PRAGMA table_info(filedle_days)")}
                if "source" not in cols:                       # table predates the source column
                    db.execute("ALTER TABLE filedle_days ADD COLUMN source TEXT NOT NULL DEFAULT 'chat'")
                if "bot_guesses" not in cols:                  # table predates the bot column
                    db.execute("ALTER TABLE filedle_days ADD COLUMN bot_guesses TEXT NOT NULL DEFAULT ''")
                db.execute("""CREATE TABLE IF NOT EXISTS filedle_guesses (
                    day TEXT NOT NULL,
                    user_id INTEGER NOT NULL,
                    n INTEGER NOT NULL,
                    word TEXT NOT NULL,
                    PRIMARY KEY (day, user_id, n))""")
                db.execute("CREATE INDEX IF NOT EXISTS filedle_guesses_day ON filedle_guesses(day, user_id)")
                self._ready = True
            yield db

    def _rate_ok(self, uid):
        now_s = time.time()
        recent = [t for t in self._recent.get(uid, []) if now_s - t < RATE_WINDOW]
        if len(recent) >= RATE_LIMIT:
            self._recent[uid] = recent
            return False
        recent.append(now_s)
        self._recent[uid] = recent
        if len(self._recent) > 500:
            self._recent = {k: v for k, v in self._recent.items() if v and now_s - v[-1] < RATE_WINDOW}
        return True

    def names(self, ids):
        wanted = sorted({int(i) for i in ids if i})
        try:
            found = self.host.display_names(wanted) if wanted else {}
        except Exception:
            found = {}
        return {i: str(found.get(i) or "user %d" % i) for i in wanted}

    # ---- the daily word ---------------------------------------------------------------
    def _scan(self):
        """[(timestamp, sender name, text)] for the whole public chat transcript, oldest first."""
        path = getattr(self.host, "chat_log", None)
        try:
            target = Path(path() if callable(path) else (path or ""))
        except Exception:
            return []
        try:
            records = read_chat_log(target)
        except OSError:
            return []
        out = []
        for record in records:
            try:
                out.append((int(record.get("timestamp") or 0), str(record.get("name") or ""), str(record.get("text") or "")))
            except (TypeError, ValueError):
                continue
        return out

    def ensure_day(self, db, day):
        """The day's row, picking the word the first time this day is seen.

        The word is a real dictionary word: a 5-letter word someone texted in chat before the day
        began, or — when the chat has no real word for the day — a random one from the dictionary
        (source "fallback").  Rest days get an empty word."""
        row = db.execute("SELECT * FROM filedle_days WHERE day=?", (day,)).fetchone()
        if row and str(row["word"] or "") and str(row["word"]) not in WORDS:
            # picked by a build without the dictionary check: throw the day away and pick again
            db.execute("DELETE FROM filedle_guesses WHERE day=?", (day,))
            db.execute("DELETE FROM filedle_days WHERE day=?", (day,))
            row = None
        if row:
            return row
        cutoff = midnight_ts(day)
        candidates = set()
        said = {}
        for stamp, name, text in self._scan():
            words = chat_tokens(text)
            if not words:
                continue
            for word in words:
                names = said.setdefault(word, [])
                if name and name not in names:
                    names.append(name)
                if stamp < cutoff and word in WORDS:
                    candidates.add(word)
        used = {str(r["word"]) for r in db.execute("SELECT word FROM filedle_days WHERE word != ''")}
        pool = sorted(candidates - used)
        if pool:
            word, source = secrets.choice(pool), "chat"
        else:
            spare = sorted(WORDS - used)                       # nobody texted a real word: fall back
            if spare:
                word, source = secrets.choice(spare), "fallback"
            else:
                word, source = "", "rest"
        db.execute("INSERT OR IGNORE INTO filedle_days(day, word, attribution, source, picked_at, bot_guesses) VALUES(?,?,?,?,?,?)",
                   (day, word, "\x1f".join(said.get(word, [])), source, int(time.time()),
                    "\x1f".join(bot_game(word))))
        row = db.execute("SELECT * FROM filedle_days WHERE day=?", (day,)).fetchone()
        return row

    def bot_for(self, db, row):
        """The bot's play of the day: {"guesses": [...], "solved": bool, "n": int}.

        Rows picked before the bot existed get their game computed on first use and stored."""
        word = str(row["word"] or "")
        if not word:
            return {"guesses": [], "solved": False, "n": 0}
        try:
            raw = str(row["bot_guesses"] or "")
        except IndexError:
            raw = ""
        if not raw:
            guesses = bot_game(word)
            db.execute("UPDATE filedle_days SET bot_guesses=? WHERE day=?", ("\x1f".join(guesses), str(row["day"])))
        else:
            guesses = raw.split("\x1f")
        solved = word in guesses
        return {"guesses": guesses, "solved": solved,
                "n": guesses.index(word) + 1 if solved else 0}

    @staticmethod
    def attribution_of(row):
        raw = str(row["attribution"] or "")
        if not raw:
            return []
        parts = raw.split("\x1f")
        if len(parts) > MAX_ATTRIBUTION:
            return parts[:MAX_ATTRIBUTION] + ["+%d more" % (len(parts) - MAX_ATTRIBUTION)]
        return parts

    # ---- entry point -----------------------------------------------------------------
    def api(self, uid, action, method, query, body):
        """Returns (http status, JSON-able dict).  ``query`` is {name: value}, ``body`` the decoded JSON of a POST."""
        uid = int(uid)
        try:
            if not self._rate_ok(uid):
                raise FiledleError("Too many requests. Slow down.", 429)
            if method == "GET":
                if action == "today":
                    return 200, self.today(uid)
                if action == "stats":
                    return 200, self.stats(uid)
                if action == "archive":
                    return 200, self.archive(uid)
                if action == "day":
                    return 200, self.day(uid, str(query.get("id") or ""))
                raise FiledleError("Not found", 404)
            if method == "POST":
                if action == "guess":
                    body = body if isinstance(body, dict) else {}
                    return 200, self.guess(uid, str(body.get("word") or ""))
                raise FiledleError("Not found", 404)
            raise FiledleError("Method not allowed", 405)
        except FiledleError as exc:
            return exc.status, {"ok": False, "error": str(exc)}

    # ---- reading ---------------------------------------------------------------------
    def _state(self, db, uid, day_row):
        """My guesses for the day plus the finished/playing status, with the word only once it is over."""
        word = str(day_row["word"] or "")
        mine = db.execute("SELECT n, word FROM filedle_guesses WHERE day=? AND user_id=? ORDER BY n",
                          (day_row["day"], uid)).fetchall()
        guesses = [{"n": int(r["n"]), "word": str(r["word"]), "colors": guess_colors(word, str(r["word"]))}
                   for r in mine if word]
        solved = any(str(r["word"]) == word for r in mine) if word else False
        if not word:
            status = "rest"
        elif solved:
            status = "won"
        elif len(mine) >= MAX_GUESSES:
            status = "lost"
        else:
            status = "playing"
        data = {"ok": True, "day": day_row["day"], "status": status,
                "source": str(day_row["source"] or "chat"),
                "attribution": self.attribution_of(day_row),
                "guesses": guesses, "me": {"guesses": len(mine), "solved": solved}}
        if status in ("won", "lost"):
            data["word"] = word
            data["bot"] = self.bot_for(db, day_row)
        return data

    def today(self, uid):
        day = today_key()
        with self._lock, self._db() as db:
            row = self.ensure_day(db, day)
            return self._state(db, uid, row)

    def stats(self, uid):
        with self._db() as db:
            rows = db.execute(
                "SELECT g.day AS day, g.word AS word, d.word AS answer FROM filedle_guesses g "
                "JOIN filedle_days d ON d.day = g.day WHERE g.user_id=? ORDER BY g.day", (uid,)).fetchall()
        per_day = {}
        for row in rows:
            entry = per_day.setdefault(row["day"], {"count": 0, "solved": False})
            entry["count"] += 1
            if row["word"] == str(row["answer"] or ""):
                entry["solved"] = True
        played = len(per_day)
        wins = sum(1 for e in per_day.values() if e["solved"])
        distribution = {}
        for entry in per_day.values():
            if entry["solved"]:
                key = min(entry["count"], MAX_GUESSES)
                distribution[str(key)] = distribution.get(str(key), 0) + 1
        solved_days = {d for d, e in per_day.items() if e["solved"]}

        def shift(day_key, days):
            return (datetime.strptime(day_key, "%Y-%m-%d") + timedelta(days=days)).strftime("%Y-%m-%d")

        streak = 0                                    # consecutive solved days ending today or yesterday
        anchor = today_key()
        if anchor not in solved_days:
            anchor = shift(anchor, -1)
        while anchor in solved_days:
            streak += 1
            anchor = shift(anchor, -1)
        max_streak = run = 0                          # walk every calendar day from the first played one
        day = min(per_day) if per_day else None
        last = today_key()
        while day is not None and day <= last:
            if day in solved_days:
                run += 1
                max_streak = max(max_streak, run)
            else:
                run = 0                               # any unsolved or unplayed day breaks the run
            day = shift(day, 1)
        return {"ok": True, "played": played, "wins": wins,
                "win_pct": round(100.0 * wins / played) if played else 0,
                "streak": streak, "max_streak": max_streak, "distribution": distribution}

    def archive(self, uid):
        with self._db() as db:
            rows = db.execute(
                "SELECT d.day AS day, d.word AS word, d.attribution AS attribution, "
                "COUNT(DISTINCT g.user_id) AS players, "
                "COUNT(DISTINCT CASE WHEN LOWER(g.word) = d.word THEN g.user_id END) AS wins "
                "FROM filedle_days d LEFT JOIN filedle_guesses g ON g.day = d.day "
                "WHERE d.word != '' AND d.day < ? GROUP BY d.day, d.word, d.attribution "
                "ORDER BY d.day DESC LIMIT 400", (today_key(),)).fetchall()
            mine = {r["day"] for r in db.execute(
                "SELECT DISTINCT g.day AS day FROM filedle_guesses g JOIN filedle_days d ON d.day = g.day "
                "WHERE g.user_id=? AND LOWER(g.word) = d.word", (uid,)).fetchall()}
        return {"ok": True, "days": [{"day": str(r["day"]), "word": str(r["word"]),
                                      "attribution": self.attribution_of(r),
                                      "players": int(r["players"]), "wins": int(r["wins"]),
                                      "solved": str(r["day"]) in mine} for r in rows]}

    def day(self, uid, day_key):
        if not DAY_RE.match(day_key):
            raise FiledleError("Bad day")
        with self._db() as db:
            row = db.execute("SELECT * FROM filedle_days WHERE day=?", (day_key,)).fetchone()
            if row is None:
                raise FiledleError("That day was not found.", 404)
            rows = db.execute(
                "SELECT user_id, COUNT(*) AS n, MAX(CASE WHEN LOWER(word) = ? THEN 1 ELSE 0 END) AS solved "
                "FROM filedle_guesses WHERE day=? GROUP BY user_id", (str(row["word"] or ""), day_key)).fetchall()
        names = self.names([r["user_id"] for r in rows])
        results = sorted(({"name": names.get(int(r["user_id"]), ""), "guesses": int(r["n"]),
                           "solved": bool(int(r["solved"]))} for r in rows),
                         key=lambda e: (-int(e["solved"]), e["guesses"], e["name"].casefold()))
        word = str(row["word"] or "")
        return {"ok": True, "day": day_key, "word": word if day_key != today_key() else "",   # today stays secret until the day ends
                "attribution": self.attribution_of(row), "results": results}

    # ---- guessing --------------------------------------------------------------------
    def guess(self, uid, text):
        word = text.strip().lower()
        if not re.fullmatch(r"[a-z]{5}", word):
            raise FiledleError("Guesses are 5 letters.")
        if word not in WORDS:                                   # checked before anything is consumed
            raise FiledleError("Not a word.")
        with self._lock, self._db() as db:
            day = today_key()
            day_row = self.ensure_day(db, day)
            answer = str(day_row["word"] or "")
            if not answer:
                raise FiledleError("No word today — nobody texted a new one.", 409)
            mine = db.execute("SELECT n, word FROM filedle_guesses WHERE day=? AND user_id=? ORDER BY n",
                              (day, uid)).fetchall()
            if any(str(r["word"]) == answer for r in mine):
                raise FiledleError("You already won today's game.", 409)
            if len(mine) >= MAX_GUESSES:
                raise FiledleError("You already played today's game.", 409)
            n = len(mine) + 1
            db.execute("INSERT INTO filedle_guesses(day, user_id, n, word) VALUES(?,?,?,?)", (day, uid, n, word))
            solved = word == answer
            data = {"ok": True, "n": n, "colors": guess_colors(answer, word),
                    "status": "won" if solved else ("lost" if n >= MAX_GUESSES else "playing"),
                    "source": str(day_row["source"] or "chat"),
                    "attribution": self.attribution_of(day_row)}
            if solved or n >= MAX_GUESSES:
                data["word"] = answer
                data["bot"] = self.bot_for(db, day_row)
            return data