"""The browser chess engine (engine.js) must agree with the Python rules engine (chesslib).  Needs node; skipped without it."""
import json
import random
import shutil
import subprocess
import unittest
from pathlib import Path

from filed import chesslib

ROOT = Path(__file__).resolve().parent.parent
PERFT = [
    ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", 3),
    ("r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1", 2),
    ("8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1", 3),
    ("r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1", 3),
    ("rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8", 2),
]


def random_game(rng, plies):
    position = chesslib.Position.from_fen()
    keys = [position.key()]
    steps = []
    for _ in range(plies):
        legal = position.legal_moves()
        if not legal:
            break
        move = rng.choice(legal)
        san = position.san(move, legal)
        position = position.apply(move)
        keys.append(position.key())
        steps.append({"uci": chesslib.Position.uci(move), "san": san, "fen": position.fen(),
                      "outcome": list(chesslib.game_outcome(position, keys))})
        if steps[-1]["outcome"][0]:
            break
    return steps


@unittest.skipUnless(shutil.which("node"), "node is not installed")
class EngineJsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        rng = random.Random(12345)
        cases = {
            "perft": [{"fen": fen, "counts": [chesslib.perft(chesslib.Position.from_fen(fen), d) for d in range(1, depth + 1)]} for fen, depth in PERFT],
            "games": [random_game(rng, 140) for _ in range(25)],
        }
        done = subprocess.run(["node", str(ROOT / "tests" / "chess_engine_check.js")], input=json.dumps(cases), capture_output=True, text=True, timeout=240, cwd=str(ROOT))
        if done.returncode:
            raise AssertionError(done.stderr)
        cls.report = json.loads(done.stdout)

    def test_perft_matches(self):
        for row in self.report["perft"]:
            self.assertEqual(row["got"], row["expected"], row)

    def test_moves_san_fen_and_outcomes_match_python(self):
        self.assertGreater(self.report["games"]["checked"], 1000)
        self.assertEqual(self.report["games"]["mismatches"][:3], [])

    def test_search_finds_tactics(self):
        s = self.report["search"]
        self.assertEqual(s["mateIn1"]["move"], "a1a8")
        self.assertEqual(s["mateIn2"]["move"], "h5f7")
        self.assertEqual(s["winsQueen"]["move"], "d2d5")

    def test_search_never_stalemates_a_won_position(self):
        s = self.report["search"]
        self.assertIsNotNone(s["stalemateTrap"]["move"])
        self.assertGreater(s["stalemateTrap"]["score"], 20000)   # it sees the mate, so it did not stalemate

    def test_search_respects_its_time_budget(self):
        self.assertLess(self.report["search"]["timeBounded"]["ms"], 2500)
        self.assertGreaterEqual(self.report["search"]["timeBounded"]["depth"], 3)


if __name__ == "__main__":
    unittest.main()
