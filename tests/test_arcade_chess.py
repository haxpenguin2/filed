import json
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import urlparse

from filed import arcade, chesslib
from filed.chesslib import Position, START_FEN
from tests.test_arcade import FakeHandler, FakeHost, write_game
from tests.test_arcade_scores import ScoreHost


class RulesTests(unittest.TestCase):
    def test_perft_matches_known_counts(self):
        cases = [
            (START_FEN, [20, 400, 8902]),
            ("r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", [48, 2039]),  # castling, pins
            ("8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", [14, 191, 2812]),                      # en passant, discovered check
            ("r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1", [6, 264]),       # promotions
        ]
        for fen, counts in cases:
            position = Position.from_fen(fen)
            for depth, expected in enumerate(counts, 1):
                self.assertEqual(chesslib.perft(position, depth), expected, (fen, depth))

    def test_fen_round_trip_and_san(self):
        position = Position.from_fen(START_FEN)
        self.assertEqual(position.fen(), START_FEN)
        san = []
        for text in ("e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "a7a6", "b5c6", "d7c6", "e1g1"):
            move = Position.parse_uci(text)
            san.append(position.san(move))
            position = position.apply(move)
        self.assertEqual(san, ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Bxc6", "dxc6", "O-O"])
        self.assertEqual(position.board[6], "K")
        self.assertEqual(position.board[5], "R")

    def test_san_disambiguation_and_mate(self):
        position = Position.from_fen("4k3/8/8/8/8/8/4K3/R6R w - - 0 1")
        self.assertEqual(position.san(Position.parse_uci("a1d1")), "Rad1")
        mate = Position.from_fen("6k1/5ppp/8/8/8/8/8/R3K3 w Q - 0 1")
        self.assertEqual(mate.san(Position.parse_uci("a1a8")), "Ra8#")

    def test_outcomes(self):
        fools = chesslib.replay(["f2f3", "e7e5", "g2g4", "d8h4"])
        self.assertEqual(chesslib.game_outcome(*fools), ("0-1", "checkmate"))
        stale = Position.from_fen("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
        self.assertEqual(chesslib.game_outcome(stale, [stale.key()]), ("1/2-1/2", "stalemate"))
        bare = Position.from_fen("8/8/4k3/8/8/3K4/8/8 w - - 0 1")
        self.assertEqual(chesslib.game_outcome(bare, [bare.key()])[0], "1/2-1/2")
        shuffle = ["g1f3", "g8f6", "f3g1", "f6g8"] * 2
        position, keys = chesslib.replay(shuffle)
        self.assertEqual(chesslib.game_outcome(position, keys), ("1/2-1/2", "threefold repetition"))
        fifty = Position.from_fen("4k3/8/8/8/8/8/8/R3K3 w - - 100 80")
        self.assertEqual(chesslib.game_outcome(fifty, [fifty.key()]), ("1/2-1/2", "fifty-move rule"))

    def test_castling_rights_and_blocked_castling(self):
        position = Position.from_fen("r3k2r/8/8/8/8/5r2/8/R3K2R w KQkq - 0 1")  # f1 attacked: no kingside castle
        targets = {Position.uci(m) for m in position.legal_moves()}
        self.assertNotIn("e1g1", targets)
        self.assertIn("e1c1", targets)
        moved = position.apply(Position.parse_uci("h1g1"))
        self.assertNotIn("K", moved.castle)


class ChessHost(ScoreHost):
    pass


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        write_game(self.root, "chess", {"title": "Chess", "chess": True})
        write_game(self.root, "other", {"title": "Other"})
        self.host = ChessHost(self.root)
        self.manager = arcade.ArcadeManager(self.host, bundled_dir=self.root / "none")
        self.chess = self.manager.chess

    def tearDown(self):
        self.temp.cleanup()

    def call(self, uid, action, method="GET", body=None, query=None):
        status, payload = self.chess.api(uid, action, method, query or {}, body)
        return status, payload

    def ok(self, *args, **kwargs):
        status, payload = self.call(*args, **kwargs)
        self.assertEqual(status, 200, payload)
        return payload

    def start(self, color="white", minutes=0, increment=0, opponent=None):
        made = self.ok(7, "create", "POST", {"color": color, "minutes": minutes, "increment": increment, "opponent": opponent})
        game_id = made["id"]
        self.ok(8, "join", "POST", {"id": game_id})
        return game_id

    def move(self, uid, game_id, text):
        return self.call(uid, "move", "POST", {"id": game_id, "move": text})

    def test_open_game_join_and_colors(self):
        game_id = self.start("white")
        game = self.ok(7, "game", query={"id": game_id})["game"]
        self.assertEqual((game["status"], game["you"], game["white"]["name"], game["black"]["name"]),
                         ("active", "w", "alice", "bob"))
        self.assertEqual(len(game["legal"]), 20)
        theirs = self.ok(8, "game", query={"id": game_id})["game"]
        self.assertEqual((theirs["you"], theirs["legal"]), ("b", []))
        self.assertEqual(self.ok(9, "game", query={"id": game_id})["game"]["you"], "")  # a spectator

    def test_moves_are_checked_by_the_server(self):
        game_id = self.start("white")
        self.assertEqual(self.move(8, game_id, "e7e5")[0], 409)          # not black's turn
        self.assertEqual(self.move(7, game_id, "e2e5")[0], 400)          # illegal
        self.assertEqual(self.move(7, game_id, "zz")[0], 400)           # nonsense
        self.assertEqual(self.move(9, game_id, "e2e4")[0], 403)          # spectator
        state = self.move(7, game_id, "e2e4")[1]["game"]
        self.assertEqual(state["san"], ["e4"])
        self.assertEqual(state["turn"], "b")
        self.assertEqual(state["legal"], [])                             # white no longer sees moves
        self.assertEqual(len(self.ok(8, "game", query={"id": game_id})["game"]["legal"]), 20)
        self.assertEqual(self.move(7, game_id, "d2d4")[0], 409)          # white moves twice

    def test_checkmate_finishes_game_and_updates_standings(self):
        game_id = self.start("white")
        for who, text in ((7, "f2f3"), (8, "e7e5"), (7, "g2g4"), (8, "d8h4")):
            status, payload = self.move(who, game_id, text)
            self.assertEqual(status, 200, payload)
        game = payload["game"]
        self.assertEqual((game["status"], game["result"], game["reason"]), ("finished", "0-1", "checkmate"))
        self.assertEqual(game["san"][-1], "Qh4#")
        self.assertEqual(self.move(7, game_id, "a2a3")[0], 409)
        lobby = self.ok(8, "lobby")
        self.assertEqual(lobby["record"], {"w": 1, "d": 0, "l": 0})
        self.assertEqual(lobby["standings"][0]["name"], "bob")
        self.assertEqual(lobby["mine"], [])
        self.assertEqual(len(lobby["recent"]), 1)

    def test_castling_through_the_api(self):
        game_id = self.start("white")
        for who, text in ((7, "e2e4"), (8, "e7e5"), (7, "g1f3"), (8, "b8c6"), (7, "f1c4"), (8, "g8f6"), (7, "e1g1")):
            self.assertEqual(self.move(who, game_id, text)[0], 200, text)
        game = self.ok(8, "game", query={"id": game_id})["game"]
        self.assertEqual(game["fen"].split()[0].split("/")[7], "RNBQ1RK1")
        self.assertEqual(game["san"][-1], "O-O")

    def test_resign_abort_and_draw(self):
        first = self.start("black")
        self.assertEqual(self.ok(7, "game", query={"id": first})["game"]["you"], "b")
        aborted = self.call(7, "resign", "POST", {"id": first})[1]["game"]       # before move 2: abort, no result
        self.assertEqual((aborted["status"], aborted["result"]), ("cancelled", ""))
        second = self.start("white")
        self.move(7, second, "e2e4"); self.move(8, second, "e7e5")
        self.assertEqual(self.call(7, "draw", "POST", {"id": second, "do": "accept"})[0], 400)
        self.assertEqual(self.ok(7, "draw", "POST", {"id": second, "do": "offer"})["game"]["draw_offer"], "w")
        self.assertEqual(self.call(7, "draw", "POST", {"id": second, "do": "accept"})[0], 400)   # cannot accept own offer
        drawn = self.ok(8, "draw", "POST", {"id": second, "do": "accept"})["game"]
        self.assertEqual((drawn["result"], drawn["reason"]), ("1/2-1/2", "agreement"))
        third = self.start("white")
        self.move(7, third, "e2e4"); self.move(8, third, "e7e5")
        resigned = self.ok(8, "resign", "POST", {"id": third})["game"]
        self.assertEqual((resigned["result"], resigned["reason"]), ("1-0", "resignation"))

    def test_draw_offers_persist_until_the_other_side_moves(self):
        game_id = self.start("white")
        self.move(7, game_id, "e2e4"); self.move(8, game_id, "e7e5")
        self.ok(7, "draw", "POST", {"id": game_id, "do": "offer"})
        self.assertEqual(self.move(7, game_id, "g1f3")[1]["game"]["draw_offer"], "w")   # your own offer survives your move
        declined = self.move(8, game_id, "b8c6")[1]["game"]                              # replying with a move declines it
        self.assertEqual(declined["draw_offer"], "")
        self.ok(7, "draw", "POST", {"id": game_id, "do": "offer"})
        self.assertEqual(self.ok(7, "draw", "POST", {"id": game_id, "do": "withdraw"})["game"]["draw_offer"], "")
        self.ok(7, "draw", "POST", {"id": game_id, "do": "offer"})
        self.assertEqual(self.ok(8, "draw", "POST", {"id": game_id, "do": "decline"})["game"]["draw_offer"], "")
        self.ok(8, "draw", "POST", {"id": game_id, "do": "offer"})
        crossed = self.ok(7, "draw", "POST", {"id": game_id, "do": "offer"})["game"]    # both want it: that is an agreement
        self.assertEqual((crossed["result"], crossed["reason"]), ("1/2-1/2", "agreement"))

    def test_clock_flags_a_player_on_time(self):
        game_id = self.start("white", minutes=1)
        self.move(7, game_id, "e2e4"); self.move(8, game_id, "e7e5")          # clocks start now
        with self.host.db() as db:
            db.execute("UPDATE arcade_chess_games SET turn_started_ms=turn_started_ms-70000 WHERE id=?", (game_id,))
        game = self.ok(8, "game", query={"id": game_id})["game"]
        self.assertEqual((game["status"], game["result"], game["reason"]), ("finished", "0-1", "time out"))
        self.assertEqual(self.move(7, game_id, "d2d4")[0], 409)

    def test_clock_does_not_run_before_both_sides_moved_and_adds_increment(self):
        game_id = self.start("white", minutes=1, increment=5)
        with self.host.db() as db:
            db.execute("UPDATE arcade_chess_games SET turn_started_ms=turn_started_ms-500000 WHERE id=?", (game_id,))
        self.assertEqual(self.move(7, game_id, "e2e4")[0], 200)                # slow first move costs nothing
        clock = self.move(8, game_id, "e7e5")[1]["game"]["clock"]
        self.assertLessEqual(60000 - clock["white"], 50)                      # white's clock has just started: only a few ms gone
        self.assertEqual(clock["black"], 60000)
        clock = self.move(7, game_id, "g1f3")[1]["game"]["clock"]
        self.assertGreaterEqual(clock["white"], 60000)                         # +5 s increment, minus a few ms
        self.assertEqual(clock["running"], "b")

    def test_private_challenge_and_limits(self):
        made = self.ok(7, "create", "POST", {"color": "random", "minutes": 0, "opponent": 8})
        self.assertEqual(self.call(9, "join", "POST", {"id": made["id"]})[0], 403)
        self.assertEqual([g["id"] for g in self.ok(8, "lobby")["open"]], [made["id"]])
        self.assertEqual(self.ok(9, "lobby")["open"], [])
        self.assertEqual(self.call(7, "join", "POST", {"id": made["id"]})[0], 400)  # own game
        self.assertEqual(self.call(7, "create", "POST", {"opponent": 7})[0], 400)
        self.assertEqual(self.call(7, "create", "POST", {"opponent": 999})[0], 400)
        self.assertEqual(self.call(7, "create", "POST", {"minutes": 7})[0], 400)
        self.assertEqual(self.call(7, "create", "POST", {"color": "green"})[0], 400)
        self.ok(7, "create", "POST", {}); self.ok(7, "create", "POST", {})
        self.assertEqual(self.call(7, "create", "POST", {})[0], 400)               # three waiting games is the cap
        self.assertEqual(self.call(8, "cancel", "POST", {"id": made["id"]})[0], 403)
        self.assertEqual(self.ok(7, "cancel", "POST", {"id": made["id"]})["game"]["status"], "cancelled")
        self.assertEqual(self.call(8, "join", "POST", {"id": made["id"]})[0], 409)

    def test_idle_and_open_games_expire(self):
        game_id = self.start("white")
        old = int(time.time()) - 15 * 24 * 3600
        waiting = self.ok(7, "create", "POST", {})["id"]
        with self.host.db() as db:
            db.execute("UPDATE arcade_chess_games SET updated_at=? WHERE id=?", (old, game_id))
            db.execute("UPDATE arcade_chess_games SET created_at=? WHERE id=?", (old, waiting))
        lobby = self.ok(7, "lobby")
        self.assertEqual(lobby["mine"], [])
        self.assertEqual(self.ok(7, "game", query={"id": game_id})["game"]["reason"], "abandoned")
        self.assertEqual(self.ok(7, "game", query={"id": waiting})["game"]["status"], "cancelled")

    def test_bad_requests(self):
        self.assertEqual(self.call(7, "game", query={"id": "x"})[0], 400)
        self.assertEqual(self.call(7, "game", query={"id": "999"})[0], 404)
        self.assertEqual(self.call(7, "nothing")[0], 404)
        self.assertEqual(self.call(7, "move", "POST", {"id": 999, "move": "e2e4"})[0], 404)
        self.assertEqual(self.call(7, "create", "PUT", {})[0], 405)

    def score_rows(self):
        with self.host.db() as db:
            if not db.execute("SELECT name FROM sqlite_master WHERE name='arcade_scores'").fetchall():
                return []
            rows = db.execute("SELECT user_id, board, score, run_key, final FROM arcade_scores ORDER BY rowid").fetchall()
        return [dict(row) for row in rows]

    def test_resignation_wins_match_points(self):
        game_id = self.start("white")
        self.move(7, game_id, "e2e4"); self.move(8, game_id, "e7e5")
        self.ok(8, "resign", "POST", {"id": game_id})
        rows = self.score_rows()
        self.assertEqual([(row["user_id"], row["board"], row["score"], row["final"]) for row in rows],
                         [(7, "points", 3.0, 1)])                       # the loser gets no row

    def test_agreed_draw_gives_both_players_a_point(self):
        game_id = self.start("white")
        self.move(7, game_id, "e2e4"); self.move(8, game_id, "e7e5")
        self.ok(7, "draw", "POST", {"id": game_id, "do": "offer"})
        self.ok(8, "draw", "POST", {"id": game_id, "do": "accept"})
        rows = self.score_rows()
        self.assertEqual(sorted((row["user_id"], row["score"]) for row in rows), [(7, 1.0), (8, 1.0)])

    def test_time_out_scores_the_winner(self):
        game_id = self.start("white", minutes=1)
        self.move(7, game_id, "e2e4"); self.move(8, game_id, "e7e5")
        with self.host.db() as db:
            db.execute("UPDATE arcade_chess_games SET turn_started_ms=turn_started_ms-70000 WHERE id=?", (game_id,))
        self.ok(8, "game", query={"id": game_id})
        rows = self.score_rows()
        self.assertEqual([(row["user_id"], row["score"]) for row in rows], [(8, 3.0)])   # white flagged: black wins

    def test_points_accumulate_across_matches(self):
        first = self.start("white")
        self.move(7, first, "e2e4"); self.move(8, first, "e7e5")
        self.ok(8, "resign", "POST", {"id": first})
        second = self.start("white")
        self.move(7, second, "e2e4"); self.move(8, second, "e7e5")
        self.ok(8, "resign", "POST", {"id": second})
        rows = [row for row in self.score_rows() if row["user_id"] == 7]
        self.assertEqual([row["score"] for row in rows], [3.0, 6.0])    # one row per match, each the running total

    def test_unfinished_games_never_score(self):
        aborted = self.start("white")
        self.ok(7, "resign", "POST", {"id": aborted})                   # before move 2: abort, not a result
        active = self.start("white")
        self.move(7, active, "e2e4"); self.move(8, active, "e7e5")
        waiting = self.ok(7, "create", "POST", {})
        self.ok(7, "cancel", "POST", {"id": waiting["id"]})
        old = int(time.time()) - 15 * 24 * 3600
        with self.host.db() as db:
            db.execute("UPDATE arcade_chess_games SET updated_at=? WHERE id=?", (old, active))
        self.assertEqual(self.ok(7, "game", query={"id": active})["game"]["reason"], "abandoned")
        self.assertEqual(self.score_rows(), [])

    def test_publish_is_idempotent_per_match(self):
        with self.host.db() as db:
            self.manager.scores.publish_chess_match(db, 42, 7, 8, "1-0", 1000)
            self.manager.scores.publish_chess_match(db, 42, 7, 8, "1-0", 1000)
            db.commit()
        rows = self.score_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["user_id"], rows[0]["score"]), (7, 3.0))
        self.assertEqual(len(rows[0]["run_key"]), 32)


class RouteTests(unittest.TestCase):
    """The page talks to the server only through its signed play address, and only when game.json enables it."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        write_game(self.root, "chess", {"title": "Chess", "chess": True})
        write_game(self.root, "other", {"title": "Other"})
        self.host = ChessHost(self.root)
        self.manager = arcade.ArcadeManager(self.host, bundled_dir=self.root / "none")

    def tearDown(self):
        self.temp.cleanup()

    def request(self, path, method="GET", payload=None):
        body = json.dumps(payload).encode() if payload is not None else b""
        handler = FakeHandler(path, method, {"Content-Length": str(len(body))}, body, logged_in=False)
        self.assertTrue(self.manager.handle(handler, urlparse(path), method))
        return handler

    def test_cookieless_signed_route(self):
        token = self.manager.make_token(7)
        lobby = self.request("/arcade/play/%s/chess/__chess/lobby" % token)
        data, content_type, status, headers = lobby.sent
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["me"]["name"], "alice")
        self.assertIn(("Access-Control-Allow-Origin", "*"), headers)
        created = json.loads(self.request("/arcade/play/%s/chess/__chess/create" % token, "POST", {"color": "white"}).sent[0])
        self.assertTrue(created["ok"])
        other = self.manager.make_token(8)
        joined = json.loads(self.request("/arcade/play/%s/chess/__chess/join" % other, "POST", {"id": created["id"]}).sent[0])
        self.assertEqual(joined["game"]["you"], "b")
        got = json.loads(self.request("/arcade/play/%s/chess/__chess/game?id=%d" % (token, created["id"])).sent[0])
        self.assertEqual(got["game"]["you"], "w")

    def test_token_and_opt_in_are_required(self):
        token = self.manager.make_token(7)
        self.assertEqual(self.request("/arcade/play/%s/other/__chess/lobby" % token).sent[2], 404)       # game did not opt in
        self.assertEqual(self.request("/arcade/play/%s/chess/__chess/lobby" % (token[:-1] + ("1" if token[-1] == "0" else "0"))).sent[2], 404)  # bad signature
        self.assertEqual(self.request("/arcade/play/%s/chess/__chess/lobby" % self.manager.make_token(7, now=0)).sent[2], 404)  # expired
        self.assertEqual(self.request("/arcade/play/%s/chess/__chess/Lobby!" % token).sent[2], 404)

    def test_theme_css_route(self):
        token = self.manager.make_token(7)
        path = "/arcade/play/%s/chess/__theme.css" % token
        self.host.theme_css = lambda uid: ":root{--theme-page-bg:#102030}"
        data, content_type, status, headers = self.request(path).sent
        self.assertEqual(status, 200)
        self.assertIn(b"--theme-page-bg:#102030", data)
        self.assertTrue(content_type.startswith("text/css"))
        self.assertIn(("Cache-Control", "no-store"), headers)
        self.assertEqual(self.request(path, "POST", {}).sent[2], 404)
        del self.host.theme_css                                     # a host without themes gets an empty stylesheet
        data, _, status, _ = self.request(path).sent
        self.assertEqual((status, data.strip()), (200, b""))
        self.assertEqual(self.request(path.replace("/chess/", "/other/")).sent[2], 200)   # any game may ask for the theme

    def test_config_flag(self):
        folder = write_game(self.root, "flag", {"title": "Flag", "chess": "yes"})
        self.assertFalse(arcade.read_game_config(folder)["chess"])
        folder = write_game(self.root, "flag2", {"title": "Flag", "chess": True})
        self.assertTrue(arcade.read_game_config(folder)["chess"])

    def test_bundled_chess_game_is_valid_and_seeded(self):
        root = Path(tempfile.mkdtemp())
        try:
            manager = arcade.ArcadeManager(ChessHost(root))
            manager.seed()
            game = manager.game("chess")
            self.assertIsNotNone(game)
            self.assertTrue(game["chess"])
            self.assertEqual(game["title"], "Chess")
            for name in ("index.html", "chess.js", "chess.css", "engine.js", "analysis.js", "pieces/wK.svg", "pieces/bP.svg", "LICENSE", "thumb.png"):
                self.assertTrue((game["dir"] / name).is_file(), name)
        finally:
            import shutil
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
