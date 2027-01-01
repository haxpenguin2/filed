import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.parse import urlparse

from filed import arcade, arcade_filedle as filedle_mod
from tests.test_arcade import FakeHandler, write_game
from tests.test_arcade_scores import ScoreHost


class FiledleHost(ScoreHost):
    def __init__(self, root):
        super().__init__(root)
        self.transcript = Path(root) / "chat.txt"
        self._next = 1

    def chat_log(self):
        return self.transcript

    def say(self, name, text, stamp=1000):
        with self.transcript.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"id": stamp + self._next, "timestamp": stamp, "name": name, "text": text}) + "\n")
        self._next += 1


def build(host_root, day="2026-12-31", cutoff=4102444800):
    """A Filedle wired to a temp manager, with the clock frozen on ``day``.  Returns (host, manager, clock, stop)."""
    host = FiledleHost(host_root)
    manager = arcade.ArcadeManager(host, bundled_dir=Path(host_root) / "none")
    clock = {"day": day, "cutoff": cutoff}
    patcher_day = mock.patch.object(filedle_mod, "today_key", lambda: clock["day"])
    patcher_cut = mock.patch.object(filedle_mod, "midnight_ts", lambda d: clock["cutoff"])
    patcher_day.start()
    patcher_cut.start()
    return host, manager, clock, lambda: (patcher_day.stop(), patcher_cut.stop())


class HelperTests(unittest.TestCase):
    def test_chat_tokens_only_five_letter_words(self):
        self.assertEqual(filedle_mod.chat_tokens("Hello there, HELLO! a bb cd"), ["hello", "there", "hello"])
        self.assertEqual(filedle_mod.chat_tokens("brave"), ["brave"])
        self.assertEqual(filedle_mod.chat_tokens(""), [])
        self.assertEqual(filedle_mod.chat_tokens(None), [])

    def test_guess_colors(self):
        self.assertEqual(filedle_mod.guess_colors("speak", "spake"), ["green", "green", "yellow", "yellow", "yellow"])
        self.assertEqual(filedle_mod.guess_colors("apple", "pappa"), ["yellow", "yellow", "green", "gray", "gray"])
        self.assertEqual(filedle_mod.guess_colors("abcde", "abcde"), ["green"] * 5)


class GameTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.host, self.manager, self.clock, self.stop = build(self.root)
        self.game = self.manager.filedle

    def tearDown(self):
        self.stop()
        self.temp.cleanup()

    def call(self, uid, action, method="GET", body=None, query=None):
        return self.game.api(uid, action, method, query or {}, body)

    def ok(self, *args, **kwargs):
        status, payload = self.call(*args, **kwargs)
        self.assertEqual(status, 200, payload)
        return payload

    def answer(self):
        with self.game._db() as db:
            return str(self.game.ensure_day(db, self.clock["day"])["word"])

    def test_word_is_picked_from_the_chat_and_shared(self):
        self.host.say("alice", "hello there friend")
        self.host.say("bob", "hello again")
        self.host.say("cara", "brave new world")
        first = self.ok(7, "today")
        self.assertEqual(first["status"], "playing")
        self.assertNotIn("word", first)                       # the word never reaches the browser mid-game
        second = self.ok(8, "today")
        self.assertEqual((second["day"], second["attribution"]), (first["day"], first["attribution"]))
        self.host.say("dan", "hello")                         # later messages cannot change today's word
        self.assertEqual(self.ok(7, "today")["attribution"], first["attribution"])

    def test_fallback_word_when_chat_has_no_real_words(self):
        self.host.say("alice", "xyzzy qwrkz")                     # five-letter words that aren't real ones don't count
        day = self.ok(7, "today")
        self.assertEqual((day["status"], day["source"], day["attribution"]), ("playing", "fallback", []))
        with self.game._db() as db:
            word = str(self.game.ensure_day(db, self.clock["day"])["word"])
        self.assertIn(word, filedle_mod.WORDS)
        self.assertEqual(self.call(7, "guess", "POST", {"word": "crane" if word != "crane" else "pound"})[0], 200)

    def test_rest_day_when_the_dictionary_is_exhausted(self):
        self.host.say("alice", "apple")
        self.assertEqual(self.ok(7, "today")["status"], "playing")
        with mock.patch.object(filedle_mod, "WORDS", frozenset({"apple"})):
            self.clock["day"] = "2027-01-01"
            rest = self.ok(7, "today")
        self.assertEqual(rest["status"], "rest")
        self.assertEqual(self.call(7, "guess", "POST", {"word": "apple"})[0], 409)

    def test_a_word_is_never_a_daily_word_twice(self):
        self.host.say("alice", "apple")
        self.assertEqual(self.ok(7, "today")["attribution"], ["alice"])
        self.clock["day"] = "2027-01-01"                      # tomorrow brings no new real words
        tomorrow = self.ok(7, "today")
        self.assertEqual(tomorrow["source"], "fallback")       # so the dictionary lends one instead
        with self.game._db() as db:
            self.assertNotEqual(str(self.game.ensure_day(db, "2027-01-01")["word"]), "apple")

    def test_guessing_flow(self):
        self.host.say("alice", "brave heart speaks softly around gentle words here")
        answer = self.answer()
        wrong = "crane" if answer != "crane" else "pound"
        self.assertEqual(self.call(7, "guess", "POST", {"word": "zz"})[0], 400)
        self.assertEqual(self.call(7, "guess", "POST", {"word": "hel1o"})[0], 400)
        self.assertEqual(self.call(7, "guess", "POST", {"word": "heaven"})[0], 400)
        first = self.ok(7, "guess", "POST", {"word": wrong})
        self.assertEqual((first["n"], first["status"]), (1, "playing"))
        self.assertEqual(len(first["colors"]), 5)
        again = self.ok(7, "today")
        self.assertEqual(again["guesses"], [{"n": 1, "word": wrong, "colors": first["colors"]}])
        winning = self.ok(7, "guess", "POST", {"word": answer})
        self.assertEqual((winning["status"], winning["word"]), ("won", answer))
        self.assertEqual(self.call(7, "guess", "POST", {"word": answer})[0], 409)   # one win per day
        after = self.ok(7, "today")
        self.assertEqual((after["status"], after["word"]), ("won", answer))

    def test_six_guesses_then_lost(self):
        self.host.say("alice", "brave heart")
        answer = self.answer()
        words = [w for w in ("crane", "pound", "slung", "mirth", "fuzzy", "stern", "blitz") if w != answer][:6]
        statuses = [self.call(7, "guess", "POST", {"word": w})[0] for w in words]
        self.assertEqual(statuses, [200] * 6)
        lost = self.ok(7, "today")
        self.assertEqual((lost["status"], len(lost["guesses"])), ("lost", 6))
        self.assertIn("word", lost)
        self.assertEqual(self.call(7, "guess", "POST", {"word": "hello"})[0], 409)

    def test_stats(self):
        self.host.say("alice", "brave heart")
        answer = self.answer()
        self.ok(7, "guess", "POST", {"word": "crane" if answer != "crane" else "pound"})
        self.ok(7, "guess", "POST", {"word": answer})
        stats = self.ok(7, "stats")
        self.assertEqual((stats["played"], stats["wins"], stats["win_pct"]), (1, 1, 100))
        self.assertEqual(stats["distribution"], {"2": 1})
        self.assertEqual(stats["streak"], 1)
        empty = self.ok(8, "stats")
        self.assertEqual((empty["played"], empty["wins"], empty["win_pct"]), (0, 0, 0))

    def test_archive_and_day_results(self):
        self.host.say("alice", "brave heart")
        self.host.say("bob", "salty dogs run")
        answer = self.answer()
        wrong = "crane" if answer != "crane" else "pound"
        self.ok(7, "guess", "POST", {"word": wrong})
        self.ok(7, "guess", "POST", {"word": answer})
        self.ok(8, "guess", "POST", {"word": answer})
        self.assertEqual(self.ok(7, "archive")["days"], [])      # today's word stays out of the archive until the day ends
        with self.game._db() as db:
            db.execute("INSERT INTO filedle_days(day, word, attribution, source, picked_at) VALUES(?,?,?,?,?)",
                       ("2026-12-30", "brave", "alice", "chat", 1))
            db.execute("INSERT INTO filedle_guesses(day, user_id, n, word) VALUES(?,?,?,?)",
                       ("2026-12-30", 7, 1, "brave"))
        archive = self.ok(7, "archive")
        self.assertEqual(len(archive["days"]), 1)
        day = archive["days"][0]
        self.assertEqual((day["day"], day["word"], day["solved"]), ("2026-12-30", "brave", True))
        self.assertFalse(self.ok(9, "archive")["days"][0]["solved"])
        log = self.ok(9, "day", query={"id": "2026-12-31"})
        self.assertEqual([r["name"] for r in log["results"]], ["bob", "alice"])   # solved first, fewer guesses first
        self.assertEqual([r["guesses"] for r in log["results"]], [1, 2])
        self.assertEqual(log["word"], "")                         # today's word is masked until the day ends
        yesterday = self.ok(9, "day", query={"id": "2026-12-30"})
        self.assertEqual(yesterday["word"], "brave")
        self.assertEqual(self.call(9, "day", query={"id": "nope"})[0], 400)
        self.assertEqual(self.call(9, "day", query={"id": "2020-01-01"})[0], 404)

    def test_not_a_word_guess_is_rejected_and_free(self):
        self.host.say("alice", "brave heart")
        self.answer()
        status, payload = self.call(7, "guess", "POST", {"word": "qwert"})
        self.assertEqual((status, payload.get("error")), (400, "Not a word."))
        again = self.ok(7, "today")
        self.assertEqual((again["guesses"], again["me"]["guesses"]), ([], 0))

    def test_a_stored_word_outside_the_dictionary_is_repicked(self):
        with self.game._db() as db:
            db.execute("INSERT INTO filedle_days(day, word, attribution, source, picked_at) VALUES(?,?,?,?,?)",
                       ("2026-12-31", "zorgx", "alice", "chat", 1))
            db.execute("INSERT INTO filedle_guesses(day, user_id, n, word) VALUES(?,?,?,?)",
                       ("2026-12-31", 7, 1, "crane"))
        self.host.say("alice", "brave heart")
        day = self.ok(7, "today")
        self.assertEqual((day["source"], day["attribution"], day["guesses"]), ("chat", ["alice"], []))

    def test_bad_actions_and_methods(self):
        self.assertEqual(self.call(7, "nothing")[0], 404)
        self.assertEqual(self.call(7, "guess")[0], 404)
        self.assertEqual(self.call(7, "today", "PUT")[0], 405)


class BotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.host, self.manager, self.clock, self.stop = build(self.root)
        self.game = self.manager.filedle

    def tearDown(self):
        self.stop()
        self.temp.cleanup()

    def ok(self, uid, action, method="GET", body=None, query=None):
        status, payload = self.game.api(uid, action, method, query or {}, body)
        self.assertEqual(status, 200, payload)
        return payload

    def test_bot_game_is_deterministic_and_valid(self):
        first = filedle_mod.bot_game("brave")
        self.assertEqual(first, filedle_mod.bot_game("brave"))
        self.assertLessEqual(len(first), 6)
        for word in first:
            self.assertIn(word, filedle_mod.WORDS)
        self.assertEqual(filedle_mod.bot_game(""), [])
        self.assertEqual(filedle_mod.bot_game("qwert"), [])          # not a dictionary word: no game

    def test_bot_usually_solves(self):
        import random
        sample = random.Random(7).sample(sorted(filedle_mod.WORDS), 60)
        solved = sum(1 for word in sample if word in filedle_mod.bot_game(word))
        self.assertGreaterEqual(solved, 54)

    def test_bot_is_hidden_while_playing_and_shown_at_game_over(self):
        self.host.say("alice", "brave heart")
        with self.game._db() as db:
            answer = str(self.game.ensure_day(db, self.clock["day"])["word"])
        wrong = "crane" if answer != "crane" else "pound"
        playing = self.ok(7, "guess", "POST", {"word": wrong})
        self.assertNotIn("bot", playing)
        won = self.ok(7, "guess", "POST", {"word": answer})
        bot = won["bot"]
        self.assertTrue(bot["solved"])
        self.assertIn(answer, bot["guesses"])
        self.assertEqual(bot["n"], bot["guesses"].index(answer) + 1)
        self.assertNotIn("bot", self.ok(8, "today"))                 # someone else is still playing

    def test_bot_is_backfilled_for_rows_picked_before_the_bot(self):
        with self.game._db() as db:
            db.execute("INSERT INTO filedle_days(day, word, attribution, source, picked_at) VALUES(?,?,?,?,?)",
                       ("2026-12-31", "brave", "alice", "chat", 1))
        won = self.ok(7, "guess", "POST", {"word": "brave"})
        self.assertEqual(won["status"], "won")
        self.assertTrue(won["bot"]["solved"])
        with self.game._db() as db:
            raw = str(db.execute("SELECT bot_guesses FROM filedle_days WHERE day='2026-12-31'").fetchone()[0])
        self.assertIn("brave", raw.split("\x1f"))


class RouteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        write_game(self.root, "filedle", {"title": "Filedle", "filedle": True})
        write_game(self.root, "other", {"title": "Other"})
        self.host = FiledleHost(self.root)
        self.manager = arcade.ArcadeManager(self.host, bundled_dir=self.root / "none")
        self.day_patcher = mock.patch.object(filedle_mod, "today_key", lambda: "2026-12-31")
        self.cut_patcher = mock.patch.object(filedle_mod, "midnight_ts", lambda d: 4102444800)
        self.day_patcher.start()
        self.cut_patcher.start()
        self.host.say("alice", "brave heart")

    def tearDown(self):
        self.day_patcher.stop()
        self.cut_patcher.stop()
        self.temp.cleanup()

    def request(self, path, method="GET", payload=None):
        body = json.dumps(payload).encode() if payload is not None else b""
        handler = FakeHandler(path, method, {"Content-Length": str(len(body))}, body, logged_in=False)
        self.assertTrue(self.manager.handle(handler, urlparse(path), method))
        return handler

    def test_cookieless_signed_route(self):
        token = self.manager.make_token(7)
        today = json.loads(self.request("/arcade/play/%s/filedle/__filedle/today" % token).sent[0])
        self.assertTrue(today["ok"])
        self.assertEqual(today["status"], "playing")
        guessed = json.loads(self.request("/arcade/play/%s/filedle/__filedle/guess" % token, "POST", {"word": "crane"}).sent[0])
        self.assertEqual((guessed["ok"], guessed["n"]), (True, 1))
        archive = json.loads(self.request("/arcade/play/%s/filedle/__filedle/archive" % token).sent[0])
        self.assertEqual(archive["days"], [])                     # today's word is not in the archive yet

    def test_opt_in_and_signature_are_required(self):
        token = self.manager.make_token(7)
        self.assertEqual(self.request("/arcade/play/%s/other/__filedle/today" % token).sent[2], 404)      # game did not opt in
        bad = token[:-1] + ("1" if token[-1] == "0" else "0")
        self.assertEqual(self.request("/arcade/play/%s/filedle/__filedle/today" % bad).sent[2], 404)       # bad signature
        self.assertEqual(self.request("/arcade/play/%s/filedle/__filedle/Today!" % token).sent[2], 404)
        self.assertEqual(self.request("/arcade/play/%s/filedle/__filedle/nope" % token).sent[2], 404)

    def test_config_flag(self):
        folder = write_game(self.root, "flag", {"title": "Flag", "filedle": "yes"})
        self.assertFalse(arcade.read_game_config(folder)["filedle"])
        folder = write_game(self.root, "flag2", {"title": "Flag", "filedle": True})
        self.assertTrue(arcade.read_game_config(folder)["filedle"])

    def test_bundled_filedle_game_is_seeded(self):
        root = Path(tempfile.mkdtemp())
        try:
            manager = arcade.ArcadeManager(FiledleHost(root))
            manager.seed()
            game = manager.game("filedle")
            self.assertIsNotNone(game)
            self.assertTrue(game["filedle"])
            for name in ("index.html", "filedle.js", "filedle.css", "game.json"):
                self.assertTrue((game["dir"] / name).is_file(), name)
        finally:
            import shutil
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()