import re
import unittest
from pathlib import Path


ROOT = Path(__file__).parents[1]


class EmojiPickerLayoutTests(unittest.TestCase):
    def setUp(self):
        self.css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.js = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")

    def test_final_grid_rule_beats_older_flex_rules(self):
        # The old flex rules are .chat-page / .chat-document-panel scoped (two classes); the final
        # grid rule must be anchored on #page so it cannot lose on specificity.
        match = re.search(r"html body #page \.chat-emoji-grid \{([^}]*)\}", self.css)
        self.assertIsNotNone(match)
        body = match.group(1)
        self.assertIn("display:grid", body)
        self.assertIn("repeat(auto-fill", body)
        self.assertLess(self.css.rfind(".chat-page .chat-emoji-grid { display: flex"),
                        self.css.rfind("html body #page .chat-emoji-grid {"))

    def test_tiles_are_uniform_and_not_full_width_bars(self):
        self.assertIn("html body #page .chat-emoji-grid .chat-emoji-choice {", self.css)
        self.assertIn("height:40px;", self.css)

    def test_edit_control_is_corner_badge_but_keeps_label(self):
        self.assertIn("html body #page .chat-emoji-grid .chat-emoji-edit {", self.css)
        self.assertIn("position:absolute;", self.css)
        self.assertIn('elem("button", "chat-emoji-edit", "Edit image")', self.js)
        self.assertIn('editEmoji.setAttribute("aria-label"', self.js)

    def test_load_more_and_empty_state_span_the_grid(self):
        self.assertIn(".chat-emoji-more,\nhtml body #page .chat-emoji-grid .chat-emoji-empty { grid-column:1 / -1; }", self.css)
        self.assertIn('elem("div", "chat-emoji-empty"', self.js)


if __name__ == "__main__":
    unittest.main()
