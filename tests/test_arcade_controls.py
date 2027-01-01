"""Shared pause overlay and per-game keyboard remapping tests."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from filed import arcade
from filed.arcade_controls import ARCADE_CONTROLS, PAUSE_SHIM
from tests.test_arcade import FakeHost, write_game


ROOT = Path(__file__).resolve().parent.parent


class ArcadeControlsTests(unittest.TestCase):
    def test_every_bundled_game_has_a_control_profile(self):
        game_dirs = {p.name for p in (ROOT / "filed" / "arcade").iterdir() if p.is_dir()}
        self.assertEqual(set(ARCADE_CONTROLS), game_dirs)
        for game_id, controls in ARCADE_CONTROLS.items():
            ids = [item["id"] for item in controls]
            self.assertEqual(len(ids), len(set(ids)), game_id)
            for item in controls:
                self.assertTrue(item.get("code"), (game_id, item))
                self.assertTrue(item.get("label"), (game_id, item))
                self.assertIn("keyCode", item, (game_id, item))
        self.assertEqual(
            {item["id"] for item in ARCADE_CONTROLS["chess"]},
            {"previous-move", "next-move", "first-move", "latest-move"},
        )
        self.assertEqual(
            {item["id"] for item in ARCADE_CONTROLS["sudoku"]},
            {"up", "down", "left", "right", "notes", "hint", "undo", "erase"},
        )
        self.assertEqual({game for game, items in ARCADE_CONTROLS.items() if not items}, {"minesweeper", "drawing-for-nerds", "draw-guess"})

    def test_pause_shim_injects_for_games_with_and_without_gameplay_binds(self):
        for game_id in ("snake", "chess", "sudoku", "minesweeper"):
            with self.subTest(game=game_id):
                with tempfile.TemporaryDirectory() as temp:
                    root = Path(temp)
                    write_game(root, game_id, {"title": game_id.title()})
                    manager = arcade.ArcadeManager(FakeHost(root), bundled_dir=root / "empty")
                    item = manager.game(game_id)
                    token = manager.make_token(7)
                    html = manager._inject_shim((root / "games" / "arcade" / game_id / "index.html").read_bytes(), 7, item, token).decode("utf-8")
                    self.assertIn("filed.arcade.controls.v1:", html)
                    self.assertIn('/arcade/play/%s/%s/__theme.css' % (token, game_id), html)
                    self.assertIn('"id":"%s"' % game_id, html)
                    self.assertIn("PAUSED", html)
                    self.assertIn("Keybinds & settings", html)
                    if game_id == "snake":
                        self.assertIn("Move left", html)
                    elif game_id == "chess":
                        self.assertIn("Review previous move", html)
                        self.assertIn("Online match clocks keep running", html)
                    elif game_id == "sudoku":
                        self.assertIn("Toggle notes mode", html)
                    else:
                        self.assertIn("does not expose remappable keyboard gameplay actions", html)


    def test_pause_menu_uses_filed_theme_variables_and_flat_controls(self):
        for token in (
            "var(--theme-panel-bg", "var(--theme-border", "var(--theme-text",
            "var(--theme-muted", "var(--theme-link", "var(--theme-link-hover", "var(--theme-accent",
        ):
            self.assertIn(token, PAUSE_SHIM)
        for old_palette in ("#101722", "#d75d5d", "#697586", "rgba(255,255,255,.42)"):
            self.assertNotIn(old_palette, PAUSE_SHIM)
        self.assertIn("border-radius:0", PAUSE_SHIM)
        self.assertIn("box-shadow:none", PAUSE_SHIM)

    def test_pause_menu_actions_are_link_styled_and_menu_has_no_symbol(self):
        self.assertIn('makeButton("Menu","",togglePause)', PAUSE_SHIM)
        self.assertNotIn('makeButton("Ⅱ MENU"', PAUSE_SHIM)
        self.assertIn("text-decoration:underline", PAUSE_SHIM)
        self.assertIn("color:var(--theme-link", PAUSE_SHIM)
        self.assertIn("color:var(--theme-link-hover", PAUSE_SHIM)
        self.assertIn("border:0", PAUSE_SHIM)
        self.assertIn("background:none", PAUSE_SHIM)
        self.assertNotIn("background:var(--theme-input-bg", PAUSE_SHIM)

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_injected_pause_script_has_valid_javascript_syntax(self):
        for game_id, controls in ARCADE_CONTROLS.items():
            cfg = {"id": game_id, "title": game_id, "binds": controls}
            script = PAUSE_SHIM.replace("__CFG__", json.dumps(cfg, separators=(",", ":")))
            js = script[script.index("<script>") + len("<script>"):script.rindex("</script>")]
            result = subprocess.run(["node", "--check"], input=js, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, (game_id, result.stderr))


if __name__ == "__main__":
    unittest.main()
