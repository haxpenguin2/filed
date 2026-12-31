import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from filed import server
from tests.test_arcade_scores import Base

ROOT = Path(__file__).parents[1]

SCHEMA = """
CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL COLLATE NOCASE UNIQUE);
CREATE TABLE chat_roles(role_id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_color TEXT NOT NULL,
    allow_avatar INTEGER NOT NULL, can_moderate INTEGER NOT NULL, created_at INTEGER NOT NULL,
    role_image_storage_name TEXT NOT NULL DEFAULT '', role_image_mime TEXT NOT NULL DEFAULT '');
CREATE TABLE chat_user_roles(user_id INTEGER NOT NULL, role_id INTEGER NOT NULL, assigned_at INTEGER NOT NULL,
    PRIMARY KEY(user_id, role_id));
CREATE TABLE chat_user_profiles(user_id INTEGER PRIMARY KEY, avatar_storage_name TEXT NOT NULL DEFAULT '',
    avatar_mime TEXT NOT NULL DEFAULT '', updated_at INTEGER NOT NULL DEFAULT 0,
    aboutme_path TEXT NOT NULL DEFAULT '', name_color_override TEXT NOT NULL DEFAULT '',
    theme_colors TEXT NOT NULL DEFAULT '', display_name TEXT NOT NULL DEFAULT '',
    display_name_enabled INTEGER NOT NULL DEFAULT 0);
INSERT INTO chat_users VALUES(1,'alice');
INSERT INTO chat_users VALUES(2,'bob');
INSERT INTO chat_users VALUES(3,'carol');
INSERT INTO chat_roles VALUES(1,'Mod','#ff0000',0,1,1,'','');
INSERT INTO chat_user_roles VALUES(2,1,1);
"""


class FakeArcade:
    def __init__(self, uid):
        self.uid = uid
        self.scores = self

    def standings(self):
        return {"ranking": [{"uid": self.uid}] if self.uid else []}


class GoldenNameServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "chat.sqlite3"
        with closing(sqlite3.connect(self.db_path)) as connection:
            with connection as db:
                db.executescript(SCHEMA)
        self.arcade = FakeArcade(2)
        self.patches = [
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
            mock.patch.object(server, "ARCADE", self.arcade),
            mock.patch.dict(server._SHINY_READY, {"done": False}),
            mock.patch.dict(server._CHAMPION_CACHE, {"at": 0.0, "uid": 0}),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def test_arcade_number_one_gets_gold_name_and_virtual_role(self):
        info = server.chat_role_presentation([1, 2, 3])
        self.assertEqual(info[2]["gold"], "champion")
        names = [role["name"] for role in info[2]["roles"]]
        self.assertEqual(names[0], "Best Arcade Player")
        self.assertIn("Mod", names)
        self.assertTrue(info[2]["roles"][0]["champion"])
        for plain in (1, 3):
            self.assertEqual(info[plain]["gold"], "")
            self.assertFalse(any(role.get("champion") for role in info[plain]["roles"]))

    def test_nobody_is_champion_before_any_score(self):
        self.arcade.uid = 0
        info = server.chat_role_presentation([1, 2, 3])
        self.assertTrue(all(item["gold"] == "" for item in info.values()))

    def test_title_moves_when_first_place_changes(self):
        self.assertEqual(server.chat_role_presentation([2, 3])[2]["gold"], "champion")
        self.arcade.uid = 3
        server.forget_arcade_champion()
        info = server.chat_role_presentation([2, 3])
        self.assertEqual(info[2]["gold"], "")
        self.assertEqual(info[3]["gold"], "champion")
        self.assertEqual(info[3]["roles"][0]["name"], "Best Arcade Player")

    def test_champion_title_is_never_stored_as_a_real_role(self):
        server.chat_role_presentation([2])
        with closing(sqlite3.connect(self.db_path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM chat_roles").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM chat_user_roles").fetchone()[0], 1)

    def test_shiny_can_be_given_and_taken_back(self):
        self.assertEqual(server.chat_role_presentation([3])[3]["gold"], "")
        self.assertEqual(server.chat_shiny_set(3, True, "alice"), "carol")
        info = server.chat_role_presentation([3])[3]
        self.assertEqual(info["gold"], "shiny")
        self.assertFalse(any(role.get("champion") for role in info["roles"]))
        server.chat_shiny_set(3, False)
        self.assertEqual(server.chat_role_presentation([3])[3]["gold"], "")

    def test_champion_look_wins_over_shiny(self):
        server.chat_shiny_set(2, True, "alice")
        self.assertEqual(server.chat_role_presentation([2])[2]["gold"], "champion")

    def test_shiny_survives_a_restart_and_rejects_unknown_accounts(self):
        server.chat_shiny_set(1, True)
        server._SHINY_READY["done"] = False
        self.assertEqual(server.chat_shiny_ids(), {1})
        with self.assertRaises(ValueError):
            server.chat_shiny_set(99, True)

    def test_grant_by_username_is_case_insensitive(self):
        message = server.shiny_apply({"username": ["CaRoL"], "on": ["1"]}, "alice")
        self.assertIn("carol", message)
        self.assertEqual(server.chat_shiny_ids(), {3})
        message = server.shiny_apply({"user_id": ["3"], "on": ["0"]}, "alice")
        self.assertIn("plain", message)
        self.assertEqual(server.chat_shiny_ids(), set())
        with self.assertRaises(ValueError):
            server.shiny_apply({"username": ["nobody"], "on": ["1"]}, "alice")
        with self.assertRaises(ValueError):
            server.shiny_apply({}, "alice")

    def test_manager_page_lists_accounts_and_escapes_the_csrf_token(self):
        server.chat_shiny_set(3, True, "alice")
        body = server.shiny_manager_body('t"<x>', "/chat/shiny", "<nav></nav>")
        for name in ("alice", "bob", "carol"):
            self.assertIn(name, body)
        self.assertIn("Remove shiny", body)
        self.assertIn("Make shiny", body)
        self.assertIn("Best Arcade Player (earned)", body)
        self.assertIn('action="/chat/shiny/set"', body)
        self.assertNotIn('t"<x>', body)

    def test_gold_is_in_every_payload_the_client_draws_names_from(self):
        source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertEqual(source.count('"gold": str(presentation.get("gold", "") or "")'), 2)  # profile + messages
        self.assertIn('"gold": str(profile.get("gold", "") or "")', source)  # online list
        self.assertIn('person["gold"] = str(info.get("gold", "") or "")', source)  # voice roster

    def test_only_superusers_and_the_admin_tab_reach_the_grant_routes(self):
        source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        for route in ('if parsed.path == "/chat/shiny":', 'if path == "/chat/shiny/set":'):
            start = source.index(route)
            self.assertIn("chat_user_is_superuser(session", source[start:start + 220])
        self.assertIn('parsed.path == "/admin/shiny/set"', source)
        self.assertIn("compare_digest", source[source.index("def chat_admin_shiny_save"):][:700])
        self.assertIn("chat_csrf_ok", source[source.index("def chat_superuser_shiny_save"):][:500])


class GoldenNameArcadePageTests(Base):
    def setUp(self):
        super().setUp()
        self.host.shiny_ids = lambda: [8]

    def test_who_is_golden_for_champion_and_shiny_only(self):
        gold = self.scores.gold_map(7)
        self.assertIn("gold-name-champion", self.scores.who(7, "alice", gold))
        self.assertIn("gold-name-shiny", self.scores.who(8, "bob", gold))
        self.assertEqual(self.scores.who(9, "cara", gold), "cara")
        self.assertEqual(self.scores.who(7, "<b>", gold).count("<b>"), 0)

    def test_scoreboard_crowns_the_leader_and_marks_shiny_players(self):
        self.scores.submit(7, self.high, {"v": 900, "run": 1, "page": "a", "over": True})
        self.scores.submit(8, self.high, {"v": 100, "run": 1, "page": "b", "over": True})
        html = self.scores.scoreboard_page_html(9, "csrf")
        self.assertIn("arcade-leader-gold", html)
        self.assertIn('gold-name gold-name-champion', html)
        self.assertIn('gold-name gold-name-shiny', html)

    def test_plain_host_without_shiny_support_still_renders(self):
        del self.host.shiny_ids
        self.scores.submit(7, self.high, {"v": 5, "run": 1, "page": "a", "over": True})
        self.assertIn("gold-name-champion", self.scores.scoreboard_page_html(7, "csrf"))

    def test_saving_a_new_best_tells_the_host_to_refresh_the_title(self):
        calls = []
        self.host.scores_changed = lambda: calls.append(1)
        self.scores.submit(7, self.high, {"v": 5, "run": 1, "page": "a", "over": True})
        self.assertEqual(calls, [1])


class GoldenNameAssetTests(unittest.TestCase):
    def test_chat_draws_gold_for_messages_online_list_and_profiles(self):
        js = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn("goldKind(message)", js)
        self.assertIn("goldKind(onlineUsers[i])", js)
        self.assertIn("goldKind(profile)", js)
        self.assertIn("roleData.champion", js)
        self.assertIn("chat-role-champion", js)

    def test_voice_roster_draws_gold(self):
        js = (ROOT / "filed" / "assets" / "voice.js").read_text(encoding="utf-8")
        self.assertIn('person.gold === "champion"', js)
        self.assertIn("chat-role-champion", js)

    def test_css_has_both_looks_and_respects_reduced_motion(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        for needle in (".gold-name-champion", ".gold-name-shiny", ".chat-role-badge.chat-role-champion",
                       "html body #page .chat-document-panel .chat-gold-name", ".arcade-leader-gold",
                       "filed-root-name-shimmer"):
            self.assertIn(needle, css)
        tail = css[css.index("Filed 1.2.208: golden usernames"):]
        self.assertIn("prefers-reduced-motion:reduce", tail)
        self.assertEqual(tail.count("{"), tail.count("}"))

    def test_admin_tab_links_to_shiny_names(self):
        source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertGreaterEqual(source.count('href="/admin/shiny"'), 2)


if __name__ == "__main__":
    unittest.main()
