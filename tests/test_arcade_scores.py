import json
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import urlencode, urlparse

from filed import arcade
from filed.arcade_scores import clean_score_config, format_value
from tests.test_arcade import FakeHandler, FakeHost, write_game


class ScoreHost(FakeHost):
    def __init__(self, root):
        super().__init__(root)
        self.people = {7: "alice", 8: "bob", 9: "cara"}
        self.supers = {7}

    def display_names(self, ids):
        return {i: self.people[i] for i in ids if i in self.people}

    def users(self):
        return sorted(self.people.items())

    def is_superuser(self, uid):
        return uid in self.supers


HIGH = {"title": "High Game", "score": {"order": "high", "read": "1", "over": "false"}}
LOW = {"title": "Low Game", "score": {"order": "low", "unit": "seconds", "boards": [{"id": "easy", "label": "Easy"}, {"id": "hard", "label": "Hard"}]}}


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        write_game(self.root, "high", HIGH)
        write_game(self.root, "low", LOW)
        write_game(self.root, "plain", {"title": "Plain"})
        self.host = ScoreHost(self.root)
        self.manager = arcade.ArcadeManager(self.host, bundled_dir=self.root / "none")
        self.scores = self.manager.scores
        self.high = self.manager.game("high")
        self.low = self.manager.game("low")

    def tearDown(self):
        self.temp.cleanup()

    def post(self, path, payload, as_json=False, uid=7):
        self.host.uid = uid
        body = json.dumps(payload).encode() if as_json else urlencode(payload).encode()
        handler = FakeHandler(path, "POST", {"Content-Length": str(len(body))}, body)
        self.manager.handle(handler, urlparse(path), "POST")
        return handler

    def get(self, path, uid=7):
        self.host.uid = uid
        handler = FakeHandler(path)
        self.manager.handle(handler, urlparse(path), "GET")
        return handler

    def submit(self, uid, game, v, run=1, over=False, board="", page="aa"):
        return self.scores.submit(uid, game, {"v": v, "run": run, "over": over, "board": board, "page": page})


class ConfigTests(unittest.TestCase):
    def test_score_config(self):
        self.assertIsNone(clean_score_config(None))
        self.assertIsNone(clean_score_config("x"))
        cfg = clean_score_config({"order": "LOW", "unit": "seconds", "boards": [{"id": "a b"}, {"id": "ok", "label": "OK"}, "two", {"id": "ok"}]})
        self.assertEqual(cfg["order"], "low")
        self.assertEqual([b["id"] for b in cfg["boards"]], ["ok", "two"])
        single = clean_score_config({})
        self.assertEqual(single["boards"][0]["id"], "main")
        self.assertEqual(single["order"], "high")

    def test_formatting_and_results(self):
        self.assertEqual(format_value({"score": {"unit": "points"}}, 12345), "12,345")
        self.assertEqual(format_value({"score": {"unit": "seconds"}}, 75.5), "1:15.50")
        self.assertEqual(format_value({"score": {"unit": "seconds"}}, 3725.25), "1:02:05.25")


class SubmitTests(Base):
    def test_games_without_scoring_have_none(self):
        self.assertIsNone(self.manager.game("plain")["score"])
        with self.assertRaises(ValueError):
            self.scores.submit(7, self.manager.game("plain"), {"v": 5})

    def test_best_rank_and_runs(self):
        first = self.submit(7, self.high, 100)
        self.assertTrue(first["new_best"])
        self.assertEqual(first["rank"], 1)
        self.submit(7, self.high, 150)  # same run improves
        self.assertEqual(self.scores.board_entries(self.high, "main")[0]["plays"], 1)
        self.submit(7, self.high, 40, run=2, over=True)
        entry = self.scores.board_entries(self.high, "main")[0]
        self.assertEqual((entry["best"], entry["plays"]), (150, 2))
        bob = self.submit(8, self.high, 200)
        self.assertEqual(bob["rank"], 1)
        self.assertEqual([e["uid"] for e in self.scores.board_entries(self.high, "main")], [8, 7])

    def test_low_order_needs_final_and_valid_board(self):
        self.assertTrue(self.submit(7, self.low, 30, board="easy").get("ignored"))
        self.assertEqual(self.scores.board_entries(self.low, "easy"), [])
        self.submit(7, self.low, 31.5, board="easy", over=True)
        self.submit(8, self.low, 29.25, board="easy", over=True, page="bb")
        self.assertEqual([e["uid"] for e in self.scores.board_entries(self.low, "easy")], [8, 7])
        with self.assertRaises(ValueError):
            self.submit(7, self.low, 10, board="", over=True)       # multi-board games must name the board
        with self.assertRaises(ValueError):
            self.submit(7, self.low, 10, board="nope", over=True)

    def test_bad_values_and_rate_limit(self):
        for bad in (0, -5, float("nan"), float("inf"), 1e12, "abc", None):
            with self.assertRaises(ValueError, msg=str(bad)):
                self.submit(7, self.high, bad)
        for i in range(120):
            self.scores._rate_ok(7)
        with self.assertRaises(ValueError):
            self.submit(7, self.high, 5)

    def test_remove_scores(self):
        self.submit(7, self.high, 100)
        self.submit(8, self.high, 90)
        self.scores.remove_scores("high", 7)
        self.assertEqual([e["uid"] for e in self.scores.board_entries(self.high, "main")], [8])


class StandingsTests(Base):
    def test_points_records_and_totals(self):
        self.submit(7, self.high, 100)
        self.submit(8, self.high, 50)
        self.submit(8, self.low, 20, board="easy", over=True)
        self.submit(9, self.low, 25, board="easy", over=True)
        self.submit(9, self.low, 40, board="hard", over=True, page="cc")
        data = self.scores.standings()
        points = {p["uid"]: p["points"] for p in data["ranking"]}
        self.assertEqual(points, {7: 10, 8: 7 + 10, 9: 7 + 10 - 7})  # per game: best rank on any board (cara: 2nd easy=7, 1st hard=10 -> 10)
        self.assertEqual(data["ranking"][0]["uid"], 8)
        self.assertEqual(len(data["records"]), 3)
        totals = self.scores.totals()
        self.assertEqual((totals["runs"], totals["players"]), (5, 3))


class HttpTests(Base):
    def test_score_post_requires_csrf_and_records(self):
        payload = {"csrf": "csrf-token", "page": "ab12", "run": 1, "v": 321, "over": True}
        handler = self.post("/arcade/high/score", payload, as_json=True)
        result = json.loads(handler.sent[0])
        self.assertTrue(result["ok"])
        self.assertEqual(result["rank"], 1)
        bad = self.post("/arcade/high/score", dict(payload, csrf="nope"), as_json=True)
        self.assertEqual(bad.sent[2], 400)
        unknown = self.post("/arcade/plain/score", payload, as_json=True)
        self.assertEqual(unknown.sent[2], 400)

    def test_game_page_has_leaderboard_and_relay(self):
        page = self.get("/arcade/high").redirected
        self.assertIn("path=games%2Farcade%2Fhigh", page)
        body = self.manager._game_page(handler := FakeHandler("/"), "high", 7) and handler.page[1]
        self.assertIn("Leaderboard", body)
        self.assertIn("arcade-score-status", body)
        self.assertIn("/arcade/high/score", body)
        plain = FakeHandler("/")
        self.manager._game_page(plain, "plain", 7)
        self.assertNotIn("arcade-score-status", plain.page[1])

    def test_root_can_reset_one_players_record_on_one_board(self):
        self.submit(7, self.low, 22, run=1, board="easy", over=True, page="a1")
        self.submit(7, self.low, 20, run=2, board="easy", over=True, page="a2")
        self.submit(7, self.low, 34, run=3, board="hard", over=True, page="a3")
        self.submit(7, self.high, 111, run=4, over=True, page="a4")
        self.submit(8, self.low, 30, run=5, board="easy", over=True, page="b1")

        return_to = self.manager.game_url("low", "easy")
        response = self.post("/arcade/records/reset", {
            "csrf": "csrf-token", "game": "low", "board": "easy", "user": "7", "return_to": return_to,
        }, uid=7)

        self.assertEqual(response.redirected, return_to)
        self.assertEqual([e["uid"] for e in self.scores.board_entries(self.low, "easy")], [8])
        self.assertEqual([e["uid"] for e in self.scores.board_entries(self.low, "hard")], [7])
        self.assertEqual([e["uid"] for e in self.scores.board_entries(self.high, "main")], [7])

    def test_record_reset_is_root_only_and_csrf_protected(self):
        self.submit(7, self.high, 100, over=True)
        payload = {"csrf": "csrf-token", "game": "high", "board": "main", "user": "7"}

        denied = self.post("/arcade/records/reset", payload, uid=8)
        self.assertEqual(denied.status, 403)
        self.assertEqual([e["uid"] for e in self.scores.board_entries(self.high, "main")], [7])

        bad_csrf = self.post("/arcade/records/reset", dict(payload, csrf="wrong"), uid=7)
        self.assertEqual(bad_csrf.status, 400)
        self.assertEqual([e["uid"] for e in self.scores.board_entries(self.high, "main")], [7])

    def test_root_game_page_shows_reset_controls_for_every_entry_only_to_root(self):
        for other_uid in range(7, 20):
            self.submit(other_uid, self.high, 100 + other_uid, over=True, page="p%02d" % other_uid)

        root_page = FakeHandler("/")
        self.manager._game_page(root_page, "high", 7)
        root_html = root_page.page[1]
        self.assertEqual(root_html.count("Reset record"), 13)
        self.assertIn('name="user" value="19"', root_html)

        regular_page = FakeHandler("/")
        self.manager._game_page(regular_page, "high", 8)
        self.assertNotIn("Reset record", regular_page.page[1])

    def test_reserved_folder_names_are_skipped(self):
        write_game(self.root, "api", {"title": "Nope"})
        self.assertIsNone(self.manager.game("api"))
        self.assertIn("api", self.manager.errors())
        write_game(self.root, "scoreboard", {"title": "Nope"})
        write_game(self.root, "duels", {"title": "Nope"})
        self.assertIsNone(self.manager.game("scoreboard"))
        self.assertIsNone(self.manager.game("duels"))


class BundledScoreTests(unittest.TestCase):
    def test_bundled_games_report_scores_and_terminalformer2_is_included(self):
        for game_id in ("2048", "blocks", "snake", "minesweeper", "breakout", "invaders", "hextris", "road-hopper", "dino", "sudoku", "terminalformer2"):
            config = arcade.read_game_config(arcade.BUNDLED_DIR / game_id)
            self.assertIsNotNone(config["score"], game_id)
        tf2 = arcade.read_game_config(arcade.BUNDLED_DIR / "terminalformer2")
        self.assertEqual(tf2["score"]["order"], "low")
        self.assertEqual(len(tf2["score"]["boards"]), 18)
        self.assertEqual(arcade.read_game_config(arcade.BUNDLED_DIR / "minesweeper")["score"]["order"], "low")
        sudoku = arcade.read_game_config(arcade.BUNDLED_DIR / "sudoku")
        self.assertEqual((sudoku["score"]["order"], sudoku["score"]["unit"]), ("low", "seconds"))
        self.assertEqual(len(sudoku["score"]["boards"]), 4)

    def test_older_installs_gain_scoring(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            host = ScoreHost(root)
            manager = arcade.ArcadeManager(host)
            manager.seed()
            installed = root / "games" / "arcade" / "minesweeper"
            # simulate an install from before scoring: strip the score and the hook
            config = json.loads((installed / "game.json").read_text("utf-8"))
            config.pop("score")
            (installed / "game.json").write_text(json.dumps(config), "utf-8")
            js = installed / "js" / "MineSweeper.js"
            js.write_text("\n".join(l for l in js.read_text("utf-8").split("\n") if "Filed scoreboard" not in l), "utf-8")
            self.assertNotIn("Filed scoreboard", js.read_text("utf-8"))
            manager.seed()
            self.assertIn("Filed scoreboard", js.read_text("utf-8"))
            self.assertEqual(manager.game("minesweeper")["score"]["order"], "low")


if __name__ == "__main__":
    unittest.main()


class RealHostTests(unittest.TestCase):
    """The ArcadeHost helpers the scoreboard relies on, against a real chat database."""

    def test_users_names_and_superuser(self):
        from unittest import mock
        from filed import server
        with tempfile.TemporaryDirectory() as temp:
            db_path = Path(temp) / "chat.sqlite3"
            import sqlite3
            with sqlite3.connect(str(db_path)) as db:
                db.executescript("""
                    CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT UNIQUE, approved INTEGER NOT NULL DEFAULT 1);
                    CREATE TABLE chat_bans(user_id INTEGER PRIMARY KEY, banned_at INTEGER NOT NULL);
                    INSERT INTO chat_users VALUES(1,'alice',1);
                    INSERT INTO chat_users VALUES(2,'bob',1);
                    INSERT INTO chat_users VALUES(3,'pending',0);
                    INSERT INTO chat_users VALUES(4,'banned',1);
                    INSERT INTO chat_bans VALUES(4,1);
                """)
            with mock.patch.object(server, "CHAT_DB_PATH", db_path):
                host = server.ArcadeHost()
                self.assertEqual([u for u, _ in host.users()], [1, 2])
                self.assertEqual(host.display_names([1, 2, 99]), {1: "alice", 2: "bob"})
                self.assertIsInstance(host.is_superuser(1), bool)


class DedicatedPagesTests(Base):
    def test_scoreboard_and_duel_pages_render(self):
        self.submit(7, self.high, 150, over=True)
        board = self.get("/arcade/scoreboard")
        self.assertEqual(board.status, 200)
        self.assertIn("Overall standings", board.page[1])
        self.assertIn("alice", board.page[1])
        self.assertIn("Recorded runs", board.page[1])
        self.assertIn("Challenge a player", board.page[1])
        self.assertIn("Best players by game", board.page[1])
        self.assertIn("Duel standings", board.page[1])
        self.assertIn("Reset record", board.page[1])  # configured root account gets per-record controls
        duel_page = self.get("/arcade/duels")
        self.assertEqual(duel_page.status, 200)
        self.assertIn("Your challenges", duel_page.page[1])
        page = self.get("/arcade").redirected
        self.assertEqual(page, "/?path=games%2Farcade")
        handler = FakeHandler("/")
        self.manager._game_page(handler, "high", 7)
        for text in ("/arcade/scoreboard", "/arcade/duels", "Challenge a player"):
            self.assertIn(text, handler.page[1])
        api = json.loads(self.get("/arcade/api/scores?game=high").sent[0])
        self.assertTrue(api["ok"])

    def test_challenge_accept_score_settlement_and_permissions(self):
        duel_id = self.scores.create_duel(7, 8, "high", "main")
        self.assertEqual(self.scores.get_duel(duel_id)["status"], "pending")
        with self.assertRaises(ValueError):
            self.scores.duel_action(duel_id, 7, "accept")
        self.assertEqual(self.scores.duel_action(duel_id, 8, "accept"), "accepted")
        with self.assertRaises(ValueError):
            self.scores.submit(9, self.high, {"v": 80, "over": True, "duel_id": duel_id})
        self.scores.submit(7, self.high, {"v": 100, "over": False, "duel_id": duel_id, "page": "aa"})
        first = self.scores.submit(7, self.high, {"v": 180, "over": True, "duel_id": duel_id, "page": "aa"})
        self.assertEqual(first["duel"]["status"], "accepted")
        self.assertTrue(first["duel"]["your_result_submitted"])
        second = self.scores.submit(8, self.high, {"v": 150, "over": True, "duel_id": duel_id, "page": "bb"})
        self.assertEqual(second["duel"]["status"], "completed")
        duel = self.scores.get_duel(duel_id)
        self.assertEqual(duel["status"], "completed")
        self.assertEqual(duel["winner_id"], 7)
        with self.assertRaises(ValueError):
            self.scores.submit(8, self.high, {"v": 999, "over": True, "duel_id": duel_id, "page": "cc"})

    def test_duels_page_hides_completed_and_cancelled_duels(self):
        finished = self.scores.create_duel(7, 8, "high", "main")
        self.scores.duel_action(finished, 8, "accept")
        self.scores.submit(7, self.high, {"v": 20, "over": True, "duel_id": finished, "page": "aa"})
        self.scores.submit(8, self.high, {"v": 10, "over": True, "duel_id": finished, "page": "bb"})
        dropped = self.scores.create_duel(7, 9, "high", "main")
        self.scores.duel_action(dropped, 7, "cancel")
        live = self.scores.create_duel(7, 8, "low", "easy")
        for uid in (7, 8):
            page = self.get("/arcade/duels", uid=uid).page[1]
            self.assertNotIn(">Completed<", page)
            self.assertNotIn(">Cancelled<", page)
            self.assertNotIn("#%d<" % finished, page)
            self.assertNotIn("#%d<" % dropped, page)
            self.assertIn("#%d<" % live, page)

    def test_duel_scores_stay_hidden_until_both_players_finish(self):
        duel_id = self.scores.create_duel(7, 8, "high", "main")
        self.scores.duel_action(duel_id, 8, "accept")
        self.scores.submit(7, self.high, {"v": 1842, "over": True, "duel_id": duel_id, "page": "aa"})
        waiting = self.get("/arcade/duels", uid=7).page[1]
        self.assertIn("Result submitted", waiting)
        self.assertNotIn("Play duel", waiting)
        self.assertNotIn("1,842", waiting)
        self.assertEqual(self.scores.board_entries(self.high, "main"), [])
        submitted_page = FakeHandler("/")
        self.manager._game_page(submitted_page, "high", 7, board="main", duel_id=duel_id)
        self.assertIn("Result submitted. Waiting for the other player", submitted_page.page[1])
        self.assertNotIn('id="arcade-frame"', submitted_page.page[1])
        self.scores.submit(8, self.high, {"v": 1700, "over": True, "duel_id": duel_id, "page": "bb"})
        finished = self.get("/arcade/duels", uid=7).page[1]
        self.assertNotIn("1,842", finished)          # finished duels no longer appear on the Duels page...
        self.assertNotIn("1,700", finished)
        public = self.scores.board_entries(self.high, "main")
        self.assertEqual({entry["uid"]: entry["best"] for entry in public}, {7: 1842, 8: 1700})

    def test_duel_pings_cover_challenge_accept_and_result(self):
        duel_id = self.scores.create_duel(7, 8, "high", "main")
        ping = self.scores.notifications(8, 0)
        self.assertEqual([item["kind"] for item in ping["notifications"]], ["challenge"])
        self.assertEqual(ping["pending"], 1)
        self.assertEqual(self.scores.notifications(7, 0)["notifications"], [])      # the challenger is not pinged
        cursor = ping["cursor"]
        self.assertEqual(self.scores.notifications(8, cursor)["notifications"], [])  # nothing is replayed
        self.scores.duel_action(duel_id, 8, "accept")
        accepted = self.scores.notifications(7, 0)
        self.assertEqual([item["kind"] for item in accepted["notifications"]], ["accepted"])
        self.assertIn("duel=%d" % duel_id, accepted["notifications"][0]["url"])
        self.assertEqual(self.scores.notifications(8, cursor)["pending"], 0)
        self.scores.submit(7, self.high, {"v": 20, "over": True, "duel_id": duel_id, "page": "aa"})
        self.scores.submit(8, self.high, {"v": 10, "over": True, "duel_id": duel_id, "page": "bb"})
        winner = [i for i in self.scores.notifications(7, accepted["cursor"])["notifications"] if i["kind"] == "completed"]
        loser = [i for i in self.scores.notifications(8, cursor)["notifications"] if i["kind"] == "completed"]
        self.assertIn("You won", winner[0]["body"])
        self.assertIn("You lost", loser[0]["body"])

    def test_declined_duel_pings_the_challenger_and_bootstrap_only_lists_waiting_challenges(self):
        first = self.scores.create_duel(7, 8, "high", "main")
        self.scores.duel_action(first, 8, "decline")
        self.assertEqual([i["kind"] for i in self.scores.notifications(7, 0)["notifications"]], ["declined"])
        second = self.scores.create_duel(8, 7, "low", "easy")
        fresh = self.scores.notifications(7, 0, bootstrap=True)       # a browser that never polled before
        self.assertEqual([(i["kind"], i["duel"]) for i in fresh["notifications"]], [("challenge", second)])

    def test_ping_endpoint_requires_a_session_and_returns_json(self):
        self.scores.create_duel(7, 8, "high", "main")
        data = json.loads(self.get("/arcade/api/notifications?after=0", uid=8).sent[0])
        self.assertTrue(data["ok"])
        self.assertEqual(data["pending"], 1)
        self.assertIn("challenged you", data["notifications"][0]["body"])

    def test_old_duel_schema_is_retired_before_new_queries(self):
        with self.host.db() as db:
            db.execute("CREATE TABLE arcade_duels (id INTEGER PRIMARY KEY, player_a INTEGER, player_b INTEGER)")
        self.assertEqual(self.scores.duels_for(7), [])
        with self.host.db() as db:
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("arcade_duels", tables)
        self.assertTrue(any(name.startswith("arcade_duels_old_") for name in tables))

    def test_low_score_duel_uses_lowest_result_as_winner(self):
        duel_id = self.scores.create_duel(7, 8, "low", "easy")
        self.scores.duel_action(duel_id, 8, "accept")
        self.scores.submit(7, self.low, {"v": 42.5, "over": True, "board": "easy", "duel_id": duel_id, "page": "aa"})
        self.scores.submit(8, self.low, {"v": 38.25, "over": True, "board": "easy", "duel_id": duel_id, "page": "bb"})
        self.assertEqual(self.scores.get_duel(duel_id)["winner_id"], 8)

    def test_create_challenge_http_form_and_game_link(self):
        payload = {"csrf": "csrf-token", "opponent": "8", "game": "high", "board": "main"}
        response = self.post("/arcade/duels/create", payload)
        self.assertEqual(response.redirected, "/arcade/duels")
        duel = self.scores.duels_for(7)[0]
        self.assertEqual(duel["opponent_id"], 8)
        self.scores.duel_action(duel["id"], 8, "accept")
        link = self.manager.game_url("high", "main", duel["id"])
        self.assertIn("duel=%d" % duel["id"], link)
        handler = FakeHandler(link)
        self.manager._game_page(handler, "high", 7, board="main", duel_id=duel["id"])
        self.assertIn("Duel vs bob", handler.page[1])
        self.assertIn('"duel": %d' % duel["id"], handler.page[1])

    def test_expired_duel_action_commits_expired_status(self):
        duel_id = self.scores.create_duel(7, 8, "high", "main")
        with self.host.db() as db:
            db.execute("UPDATE arcade_duels SET expires_at=? WHERE id=?", (int(time.time()) - 1, duel_id))
        with self.assertRaisesRegex(ValueError, "expired"):
            self.scores.duel_action(duel_id, 8, "accept")
        self.assertEqual(self.scores.get_duel(duel_id)["status"], "expired")

    def test_duel_creation_rejects_self_and_unscored_game(self):
        with self.assertRaises(ValueError):
            self.scores.create_duel(7, 7, "high", "main")
        with self.assertRaises(ValueError):
            self.scores.create_duel(7, 8, "plain", "main")
