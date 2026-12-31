import unittest
from pathlib import Path
from unittest import mock

from filed import server


class VoiceRosterPresentationTests(unittest.TestCase):
    def test_members_get_display_name_color_and_roles(self):
        info = {
            1: {"display_name": "Ally", "name_color": "#aabbcc", "name_color_override": False,
                "is_root": False, "roles": [{"name": "Mod", "color": "#112233", "image_url": ""}]},
            2: {"display_name": "", "name_color": "#ff0000", "name_color_override": False,
                "is_root": True, "roles": []},
        }
        people = [{"user_id": 1, "username": "alice"}, {"user_id": 2, "username": "root"},
                  {"user_id": 3, "username": "carol"}]
        with mock.patch.object(server, "chat_role_presentation", return_value=info):
            server.voice_decorate_people(people)
        self.assertEqual(people[0]["display_name"], "Ally")
        self.assertEqual(people[0]["name_color"], "#aabbcc")
        self.assertEqual(people[0]["roles"][0]["name"], "Mod")
        # Root keeps the special root styling unless it chose its own color.
        self.assertTrue(people[1]["is_root"])
        self.assertEqual(people[1]["name_color"], "")
        self.assertEqual(people[2]["display_name"], "carol")
        self.assertEqual(people[2]["roles"], [])

    def test_lookup_failure_does_not_break_voice(self):
        import sqlite3
        people = [{"user_id": 1, "username": "alice"}]
        with mock.patch.object(server, "chat_role_presentation", side_effect=sqlite3.Error("db")):
            server.voice_decorate_people(people)
        self.assertEqual(people[0]["display_name"], "alice")

    def test_client_renders_names_colors_and_roles(self):
        script = (Path(__file__).parents[1] / "filed" / "assets" / "voice.js").read_text(encoding="utf-8")
        self.assertIn("person.display_name || person.username", script)
        self.assertIn("name.style.color = person.name_color;", script)
        self.assertIn("renderRoleBadges(person.roles)", script)
        self.assertIn("chat-root-name", script)


if __name__ == "__main__":
    unittest.main()
