import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from unittest import mock

from filed import server


class UserAboutMeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / "public"
        self.root.mkdir()
        (self.root / "profiles").mkdir()
        (self.root / "private").mkdir()
        self.db_path = Path(self.temp.name) / "chat.sqlite3"
        with sqlite3.connect(self.db_path) as db:
            db.executescript("""
                CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL, created_at INTEGER NOT NULL DEFAULT 1);
                INSERT INTO chat_users(user_id,username) VALUES(1,'alice'),(2,'bob');
                CREATE TABLE chat_user_profiles(
                    user_id INTEGER PRIMARY KEY, avatar_storage_name TEXT NOT NULL DEFAULT '',
                    avatar_mime TEXT NOT NULL DEFAULT '', updated_at INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE file_owners(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL);
                CREATE TABLE chat_file_settings(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL DEFAULT 1, updated_at INTEGER NOT NULL DEFAULT 1);
                CREATE TABLE chat_file_access(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL, updated_at INTEGER NOT NULL DEFAULT 1);
                CREATE TABLE chat_file_members(relative_path TEXT NOT NULL, user_id INTEGER NOT NULL, added_at INTEGER NOT NULL DEFAULT 1,
                    PRIMARY KEY(relative_path,user_id));
                CREATE TABLE chat_roles(
                    role_id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_color TEXT NOT NULL DEFAULT '#d8d8d8',
                    self_assignable INTEGER NOT NULL DEFAULT 0, allow_avatar INTEGER NOT NULL DEFAULT 0,
                    can_moderate INTEGER NOT NULL DEFAULT 0, role_image_storage_name TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE chat_user_roles(user_id INTEGER NOT NULL, role_id INTEGER NOT NULL, assigned_at INTEGER NOT NULL DEFAULT 1);
                CREATE TABLE chat_user_preferences(user_id INTEGER PRIMARY KEY, sound_autoplay INTEGER NOT NULL DEFAULT 1);
                INSERT INTO chat_user_preferences(user_id,sound_autoplay) VALUES(1,1);
            """)
        self.patches = [
            mock.patch.object(server, "ROOT", self.root),
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
        ]
        for patcher in self.patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def own_file(self, relative, content, owner=1):
        target = self.root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        with server.chat_db() as db:
            db.execute("INSERT OR REPLACE INTO file_owners(relative_path,owner_user_id) VALUES(?,?)", (relative, owner))
        return target

    def test_profile_column_migration_preserves_existing_avatar_data(self):
        with server.chat_db() as db:
            db.execute(
                "INSERT INTO chat_user_profiles(user_id,avatar_storage_name,avatar_mime,updated_at) VALUES(1,'avatar.png','image/png',5)"
            )
            server.ensure_chat_user_profile_columns(db)
            row = db.execute("SELECT avatar_storage_name,aboutme_path FROM chat_user_profiles WHERE user_id=1").fetchone()
        self.assertEqual(row["avatar_storage_name"], "avatar.png")
        self.assertEqual(row["aboutme_path"], "")

    def test_account_picker_lists_only_owned_public_small_txt_files(self):
        self.own_file("profiles/about.txt", "Hello there")
        self.own_file("profiles/not-mine.txt", "Nope", owner=2)
        self.own_file("profiles/private.txt", "Not public")
        self.own_file("profiles/readme.md", "wrong extension")
        self.own_file("profiles/large.txt", "x" * (server.MAX_ABOUTME_BYTES + 1))
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_file_access(relative_path,owner_user_id) VALUES('profiles/private.txt',1)")
        self.assertEqual(server.account_aboutme_candidates(1), ["profiles/about.txt"])

    def test_aboutme_link_inherits_the_owner_of_its_parent_folder(self):
        folder = self.root / "profiles" / "my-folder"
        folder.mkdir()
        about = folder / "about.txt"
        about.write_text("A bio inside my folder", encoding="utf-8")
        with server.chat_db() as db:
            db.execute(
                "INSERT INTO file_owners(relative_path,owner_user_id) VALUES('profiles/my-folder',1)"
            )
            # This stale child row must not override the folder's ownership.
            db.execute(
                "INSERT INTO file_owners(relative_path,owner_user_id) VALUES('profiles/my-folder/about.txt',2)"
            )
        self.assertEqual(server.account_aboutme_candidates(1), ["profiles/my-folder/about.txt"])
        self.assertEqual(server.read_aboutme_file(1, "profiles/my-folder/about.txt"), "A bio inside my folder")
        with self.assertRaises(ValueError):
            server.read_aboutme_file(2, "profiles/my-folder/about.txt")

    def test_admin_transfer_updates_every_item_and_chat_acl_in_the_folder(self):
        folder = self.root / "transfer"
        folder.mkdir()
        child = folder / "nested"
        child.mkdir()
        file_path = child / "notes.txt"
        file_path.write_text("hello", encoding="utf-8")
        with server.chat_db() as db:
            db.execute("INSERT INTO file_owners(relative_path,owner_user_id) VALUES('transfer',1)")
            db.execute("INSERT INTO file_owners(relative_path,owner_user_id) VALUES('transfer/nested',1)")
            db.execute("INSERT INTO file_owners(relative_path,owner_user_id) VALUES('transfer/nested/notes.txt',1)")
            db.execute("INSERT INTO chat_file_settings(relative_path,owner_user_id,updated_at) VALUES('transfer/nested/notes.txt',1,1)")
            db.execute("INSERT INTO chat_file_access(relative_path,owner_user_id,updated_at) VALUES('transfer/nested/notes.txt',1,1)")
            db.execute("CREATE TABLE file_preview_settings(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER NOT NULL, updated_at INTEGER NOT NULL)")
            db.execute("INSERT INTO file_preview_settings(relative_path,owner_user_id,updated_at) VALUES('transfer/nested/notes.txt',1,1)")
        count = server.transfer_file_tree_owner(folder, 2)
        self.assertEqual(count, 3)
        with server.chat_db() as db:
            owners = dict(db.execute("SELECT relative_path,owner_user_id FROM file_owners WHERE relative_path LIKE 'transfer%'").fetchall())
            chat_owner = db.execute("SELECT owner_user_id FROM chat_file_settings WHERE relative_path='transfer/nested/notes.txt'").fetchone()[0]
            private_owner = db.execute("SELECT owner_user_id FROM chat_file_access WHERE relative_path='transfer/nested/notes.txt'").fetchone()[0]
            preview_owner = db.execute("SELECT owner_user_id FROM file_preview_settings WHERE relative_path='transfer/nested/notes.txt'").fetchone()[0]
        self.assertEqual(owners, {
            "transfer": 2,
            "transfer/nested": 2,
            "transfer/nested/notes.txt": 2,
        })
        self.assertEqual(chat_owner, 2)
        self.assertEqual(private_owner, 2)
        self.assertEqual(preview_owner, 2)

    def test_aboutme_reader_rejects_other_users_private_files_and_non_txt(self):
        self.own_file("profiles/about.txt", "Public bio")
        self.own_file("profiles/other.txt", "Other account", owner=2)
        self.own_file("profiles/private.txt", "Secret")
        self.own_file("profiles/readme.md", "Not a txt file")
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_file_access(relative_path,owner_user_id) VALUES('profiles/private.txt',1)")
        self.assertEqual(server.read_aboutme_file(1, "profiles/about.txt"), "Public bio")
        for path in ("profiles/other.txt", "profiles/private.txt", "profiles/readme.md"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                server.read_aboutme_file(1, path)

    def test_profile_payload_reads_linked_file_and_returns_no_text_after_it_becomes_private(self):
        self.own_file("profiles/about.txt", "Hello from Alice\nI like coding.")
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
            db.execute(
                "INSERT INTO chat_user_profiles(user_id,aboutme_path,updated_at) VALUES(1,'profiles/about.txt',1)"
            )
        profile = server.chat_user_aboutme_payload(1)
        self.assertEqual(profile["id"], 1)
        self.assertEqual(profile["name"], "alice")
        self.assertEqual(profile["about_me"], "Hello from Alice\nI like coding.")
        self.assertEqual(profile["roles"], [])
        self.assertFalse(profile["is_root"])
        self.assertTrue(profile["is_site_owner"])
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_file_access(relative_path,owner_user_id) VALUES('profiles/about.txt',1)")
        self.assertEqual(server.chat_user_aboutme_payload(1)["about_me"], "")

    def test_profile_payload_includes_assigned_roles_and_role_presentation(self):
        with server.chat_db() as db:
            db.execute("INSERT INTO chat_roles(role_id,name,name_color,allow_avatar,can_moderate) VALUES(1,'Root','#ee77bb',1,1)")
            db.execute("INSERT INTO chat_roles(role_id,name,name_color) VALUES(2,'Linux User','#9bbcff')")
            db.execute("INSERT INTO chat_user_roles(user_id,role_id,assigned_at) VALUES(1,1,1)")
            db.execute("INSERT INTO chat_user_roles(user_id,role_id,assigned_at) VALUES(1,2,1)")
        profile = server.chat_user_aboutme_payload(1)
        self.assertEqual([role["name"] for role in profile["roles"]], ["Linux User", "Root"])
        self.assertEqual(profile["roles"][0]["color"], "#9bbcff")
        self.assertTrue(profile["is_root"])
        self.assertTrue(profile["is_site_owner"])

    def test_account_page_offers_aboutme_file_selector(self):
        self.own_file("profiles/about.txt", "Hello")

        class FakeHandler:
            def respond_page(self, title, body, status=200, headers=None):
                self.title, self.body, self.status = title, body, status
            def redirect(self, location):
                self.location = location

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"):
            server.Handler.account_page(handler, {"uid": 1}, "token")
        self.assertEqual(handler.title, "Account management")
        self.assertIn('action="/account/aboutme"', handler.body)
        self.assertIn('name="aboutme_path"', handler.body)
        self.assertIn('value="profiles/about.txt"', handler.body)

    def test_aboutme_post_validates_file_and_saves_reference(self):
        self.own_file("profiles/about.txt", "A little bio")

        class FakeHandler:
            def read_body(self, _limit):
                return b"csrf=csrf&aboutme_path=profiles%2Fabout.txt"
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1}):
            server.Handler.handle_account_aboutme(handler, "token")
        self.assertEqual(handler.location, "/account")
        with server.chat_db() as db:
            row = db.execute("SELECT aboutme_path FROM chat_user_profiles WHERE user_id=1").fetchone()
        self.assertEqual(row["aboutme_path"], "profiles/about.txt")

    def test_aboutme_post_rejects_another_users_file(self):
        self.own_file("profiles/other.txt", "Not yours", owner=2)

        class FakeHandler:
            def read_body(self, _limit):
                return b"csrf=csrf&aboutme_path=profiles%2Fother.txt"
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1}):
            server.Handler.handle_account_aboutme(handler, "token")
        self.assertEqual(handler.status, 400)
        self.assertIn("own", handler.body)

    def test_authenticated_profile_endpoint_returns_plain_text_payload(self):
        self.own_file("profiles/about.txt", "<script>alert('no')</script>")
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
            db.execute(
                "INSERT INTO chat_user_profiles(user_id,aboutme_path,updated_at) VALUES(1,'profiles/about.txt',1)"
            )

        class FakeHandler:
            def cookies(self):
                return {server.CHAT_COOKIE_NAME: "signed-in"}
            def send_bytes(self, data, content_type="text/html; charset=utf-8", status=200, headers=None):
                self.data = json.loads(data.decode("utf-8"))
                self.status = status

        handler = FakeHandler()
        with mock.patch.object(server, "CHAT_SECRET", b"x" * 32), \
             mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 2, "name": "bob"}):
            server.chat_handle_get(handler, urlsplit("/chat/profile?id=1"))
        self.assertEqual(handler.status, 200)
        self.assertEqual(handler.data["profile"]["about_me"], "<script>alert('no')</script>")

    def test_aboutme_reference_follows_file_moves_and_is_cleared_on_delete(self):
        with server.chat_db() as db:
            server.ensure_chat_user_profile_columns(db)
            db.execute("CREATE TABLE file_preview_settings(relative_path TEXT PRIMARY KEY, owner_user_id INTEGER, updated_at INTEGER)")
            db.execute("CREATE TABLE chat_files(file_id TEXT PRIMARY KEY, source_path TEXT NOT NULL DEFAULT '', chat_path TEXT NOT NULL DEFAULT '')")
            db.execute("CREATE TABLE chat_messages(message_id INTEGER PRIMARY KEY, chat_path TEXT NOT NULL DEFAULT '')")
            db.execute("INSERT INTO chat_user_profiles(user_id,aboutme_path,updated_at) VALUES(1,'profiles/about.txt',1)")
        server.update_file_owner_prefix(self.root / "profiles" / "about.txt", self.root / "moved" / "about.txt")
        with server.chat_db() as db:
            moved = db.execute("SELECT aboutme_path FROM chat_user_profiles WHERE user_id=1").fetchone()[0]
        self.assertEqual(moved, "moved/about.txt")
        server.remove_file_owner_prefix(self.root / "moved" / "about.txt")
        with server.chat_db() as db:
            cleared = db.execute("SELECT aboutme_path FROM chat_user_profiles WHERE user_id=1").fetchone()[0]
        self.assertEqual(cleared, "")

    def test_chat_ui_makes_usernames_open_profiles_and_linkifies_aboutme_safely(self):
        with mock.patch.object(server, "CHAT_SECRET", b"x" * 32), mock.patch.object(server, "chat_csrf", return_value="csrf"):
            panel = server.chat_document_panel_html({"uid": 1, "name": "alice"}, "token", "chat/chat.txt", "/")
        self.assertIn('id="chat-profile-overlay"', panel)
        assets = Path(__file__).parents[1] / "filed" / "assets"
        script = (assets / "chat.js").read_text(encoding="utf-8")
        css = (assets / "site.css").read_text(encoding="utf-8")
        source = (Path(__file__).parents[1] / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"sender_id": sender_uid', source)
        self.assertIn('"/chat/profile?id="', script)
        self.assertIn('elem("button", "chat-profile-name " + nameClass', script)
        self.assertIn('elem("button", "chat-online-user")', script)
        self.assertIn('renderAboutMe(about, profile.about_me', script)
        about_renderer = script.split('function renderAboutMe(parent, value)', 1)[1].split('function renderBody', 1)[0]
        self.assertIn("while (parent.firstChild) parent.removeChild(parent.firstChild);", about_renderer)
        self.assertIn('document.createTextNode', script)
        self.assertIn('filePathLink(parent, token, source.substring(match.index), false)', about_renderer)
        self.assertNotIn('innerHTML', about_renderer)
        self.assertIn('id="chat-profile-roles"', panel)
        self.assertNotIn('id="chat-profile-avatar"', panel)
        self.assertNotIn('id="chat-profile-account-id"', panel)
        self.assertNotIn('class="chat-profile-filebar"', panel)
        self.assertNotIn('ABOUTME.TXT', panel)
        self.assertIn(".chat-profile-overlay", css)
        self.assertIn(".chat-profile-aboutme", css)
        profile_layer = css.split("/* Compact About Me window: account + roles, followed directly by the bio. */", 1)[1]
        self.assertIn(".chat-profile-roles", profile_layer)
        self.assertIn(".chat-profile-card.chat-profile-owner", profile_layer)
        self.assertIn("filed-profile-border-shimmer", profile_layer)
        self.assertIn('var roles = profile.roles || []', script)
        self.assertIn('if (card && profile.is_site_owner)', script)
        # Clickable Root usernames must retain the 1.2.24 gradient and glow,
        # including the global button hover state.
        self.assertIn("button.chat-profile-name.chat-root-name:hover", css)
        self.assertIn("linear-gradient(100deg,#ff77c8 0%,#e947a8 28%,#77aaff 68%,#b7a0ff 100%)", css)
        self.assertIn(".chat-document-panel .chat-message-head,", css)


if __name__ == "__main__":
    unittest.main()
