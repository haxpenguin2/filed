import sqlite3
import tempfile
from contextlib import closing
import unittest
from pathlib import Path
from unittest import mock

from filed import server
from filed.chat_store import append_chat_line, read_chat_log, remove_chat_line


class ChatRolesAndDeleteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "chat.sqlite3"
        self.avatar_root = self.root / "avatars"
        self.avatar_root.mkdir()
        self.role_image_root = self.root / "role-images"
        self.role_image_root.mkdir()
        with closing(sqlite3.connect(self.db_path)) as connection:
            with connection as db:
                db.executescript("""
                    CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL);
                    CREATE TABLE chat_roles(role_id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_color TEXT NOT NULL,
                        allow_avatar INTEGER NOT NULL, can_moderate INTEGER NOT NULL, created_at INTEGER NOT NULL,
                        role_image_storage_name TEXT NOT NULL DEFAULT '', role_image_mime TEXT NOT NULL DEFAULT '');
                    CREATE TABLE chat_user_roles(user_id INTEGER NOT NULL, role_id INTEGER NOT NULL, assigned_at INTEGER NOT NULL,
                        PRIMARY KEY(user_id, role_id));
                    CREATE TABLE chat_user_profiles(user_id INTEGER PRIMARY KEY, avatar_storage_name TEXT NOT NULL,
                        avatar_mime TEXT NOT NULL, updated_at INTEGER NOT NULL);
                    INSERT INTO chat_users VALUES(1,'alice');
                    INSERT INTO chat_users VALUES(2,'root');
                    INSERT INTO chat_roles(role_id,name,name_color,allow_avatar,can_moderate,created_at) VALUES(1,'Member','#58a6ff',0,0,1);
                    INSERT INTO chat_roles(role_id,name,name_color,allow_avatar,can_moderate,created_at) VALUES(2,'Artist','#e67bdc',1,0,1);
                    INSERT INTO chat_roles(role_id,name,name_color,allow_avatar,can_moderate,created_at) VALUES(3,'Root','#ff69c8',1,1,1);
                    INSERT INTO chat_user_roles VALUES(1,1,1);
                    INSERT INTO chat_user_roles VALUES(1,2,1);
                    INSERT INTO chat_user_roles VALUES(2,3,1);
                """)
        self.patches = [
            mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
            mock.patch.object(server, "CHAT_AVATAR_ROOT", self.avatar_root),
            mock.patch.object(server, "CHAT_ROLE_IMAGE_ROOT", self.role_image_root),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def test_role_presentation_combines_roles_and_root_special_case(self):
        profiles = server.chat_role_presentation([1, 2])
        self.assertEqual(profiles[1]["name_color"], "#e67bdc")
        self.assertTrue(profiles[1]["allow_avatar"])
        self.assertEqual(profiles[1]["roles"][0]["image_url"], "")
        self.assertFalse(profiles[1]["can_moderate"])
        self.assertTrue(profiles[2]["is_root"])
        self.assertTrue(profiles[2]["can_moderate"])
        self.assertTrue(server.chat_user_can_avatar(1))
        self.assertTrue(server.chat_user_can_moderate(2))

    def test_admin_roles_page_exposes_role_assignment_and_permissions(self):
        class FakeHandler:
            def respond_page(self, title, body, status=200, headers=None):
                self.title, self.body, self.status = title, body, status
        handler = FakeHandler()
        with mock.patch.object(server, "ADMIN_CONFIG", {"secret": "test"}), \
             mock.patch.object(server, "csrf_for", return_value="csrf"):
            server.chat_admin_roles_page(handler, "admin-token")
        self.assertEqual(handler.title, "Chat roles")
        self.assertIn('name="user_roles_1"', handler.body)
        self.assertIn('name="role_moderate_3"', handler.body)
        self.assertIn("Allow avatars", handler.body)
        self.assertIn('action="/admin/chat/roles/image"', handler.body)
        self.assertIn('name="role_image_path"', handler.body)

    def test_delete_line_removes_only_selected_transcript_message(self):
        transcript = self.root / "chat.txt"
        append_chat_line(transcript, 1, "alice", "keep one", 100)
        append_chat_line(transcript, 2, "bob", "remove me", 101)
        append_chat_line(transcript, 3, "alice", "keep three", 102)
        self.assertTrue(remove_chat_line(transcript, 2))
        self.assertFalse(remove_chat_line(transcript, 2))
        rows = read_chat_log(transcript)
        self.assertEqual([row["id"] for row in rows], [1, 3])
        self.assertEqual([row["text"] for row in rows], ["keep one", "keep three"])

    def test_admin_can_create_a_self_assignable_role(self):
        class FakeHandler:
            def read_body(self, _limit):
                return (b"csrf=csrf&role_name_1=Member&role_color_1=%2358a6ff&"
                        b"role_name_2=Artist&role_color_2=%23e67bdc&"
                        b"role_name_3=Root&role_color_3=%23ff69c8&"
                        b"new_role_name=Game+Night&new_role_color=%23aabbcc&new_role_self_assignable=1")
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "ADMIN_CONFIG", {"secret": "test"}), \
             mock.patch.object(server, "csrf_for", return_value="csrf"):
            server.chat_admin_roles_save(handler, "admin-token")
        self.assertEqual(handler.location, "/admin/chat/roles")
        with server.chat_db() as db:
            role = db.execute("SELECT self_assignable FROM chat_roles WHERE name='Game Night'").fetchone()
        self.assertEqual(int(role[0]), 1)

    def test_users_can_only_change_self_assignable_roles(self):
        with server.chat_db() as db:
            server.ensure_chat_role_image_columns(db)
            db.execute("INSERT INTO chat_roles(role_id,name,name_color,allow_avatar,can_moderate,created_at,self_assignable) VALUES(4,'Community','#aabbcc',0,0,1,1)")
            db.execute("UPDATE chat_roles SET self_assignable=1 WHERE role_id=2")
            db.execute("INSERT INTO chat_user_roles(user_id,role_id,assigned_at) VALUES(1,4,1)")

        class FakeHandler:
            def read_body(self, _limit):
                return b"csrf=csrf&role_ids=2"
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 1, "name": "alice"}):
            server.Handler.handle_account_roles(handler, "chat-token")
        self.assertEqual(handler.location, "/account")
        with server.chat_db() as db:
            assigned = {int(row[0]) for row in db.execute(
                "SELECT role_id FROM chat_user_roles WHERE user_id=1"
            )}
        # Role 1 is admin-managed and stays assigned; role 2 remains selected;
        # role 4 is self-assignable and is removed because the user unchecked it.
        self.assertEqual(assigned, {1, 2})

    def test_user_account_page_shows_account_management_and_community_roles(self):
        with server.chat_db() as db:
            server.ensure_chat_role_image_columns(db)
            db.execute("UPDATE chat_roles SET self_assignable=1 WHERE role_id=2")

        class FakeHandler:
            def respond_page(self, title, body, status=200, headers=None):
                self.title, self.body, self.status = title, body, status
            def redirect(self, location):
                self.location = location

        handler = FakeHandler()
        with mock.patch.object(server, "chat_csrf", return_value="csrf"):
            server.Handler.account_page(handler, {"uid": 1}, "token")
        self.assertEqual(handler.title, "Account management")
        self.assertIn("Change password", handler.body)
        self.assertIn('name="role_ids" value="2"', handler.body)
        self.assertNotIn('name="role_ids" value="1"', handler.body)

    def test_admin_roles_page_exposes_self_assignment_controls(self):
        class FakeHandler:
            def respond_page(self, title, body, status=200, headers=None):
                self.title, self.body, self.status = title, body, status
        handler = FakeHandler()
        with mock.patch.object(server, "ADMIN_CONFIG", {"secret": "test"}), \
             mock.patch.object(server, "csrf_for", return_value="csrf"):
            server.chat_admin_roles_page(handler, "admin-token")
        self.assertIn('name="new_role_self_assignable"', handler.body)
        self.assertIn('name="role_self_assignable_2"', handler.body)

    def test_admin_can_assign_roles_to_accounts(self):
        class FakeHandler:
            def read_body(self, _limit):
                return (b"csrf=csrf&role_name_1=Member&role_color_1=%2358a6ff&"
                        b"role_name_2=Artist&role_color_2=%23e67bdc&"
                        b"role_name_3=Root&role_color_3=%23ff69c8&user_roles_1=3")
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "ADMIN_CONFIG", {"secret": "test"}), \
             mock.patch.object(server, "csrf_for", return_value="csrf"):
            server.chat_admin_roles_save(handler, "admin-token")
        self.assertEqual(handler.location, "/admin/chat/roles")
        with server.chat_db() as db:
            assigned = {int(row[0]) for row in db.execute(
                "SELECT role_id FROM chat_user_roles WHERE user_id=1"
            )}
        self.assertEqual(assigned, {3})

    def test_avatar_upload_is_stored_privately_for_avatar_role(self):
        image = self.root / "pixel.png"
        image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
        stored = server.chat_store_avatar(1, image, "pixel.png")
        self.assertTrue(stored["url"].startswith("/chat/avatar?id=1"))
        with server.chat_db() as db:
            profile = db.execute(
                "SELECT avatar_storage_name,avatar_mime FROM chat_user_profiles WHERE user_id=1"
            ).fetchone()
        target = self.avatar_root / profile["avatar_storage_name"]
        self.assertTrue(target.is_file())
        self.assertEqual(profile["avatar_mime"], "image/png")
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)


    def test_existing_role_schema_migrates_without_removing_roles_or_assignments(self):
        legacy = self.root / "legacy.sqlite3"
        with closing(sqlite3.connect(legacy)) as connection:
            with connection as db:
                db.row_factory = sqlite3.Row
                db.executescript("""
                    CREATE TABLE chat_roles(role_id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                        name_color TEXT NOT NULL, allow_avatar INTEGER NOT NULL,
                        can_moderate INTEGER NOT NULL, created_at INTEGER NOT NULL);
                    CREATE TABLE chat_user_roles(user_id INTEGER NOT NULL, role_id INTEGER NOT NULL,
                        assigned_at INTEGER NOT NULL, PRIMARY KEY(user_id, role_id));
                    INSERT INTO chat_roles VALUES(42,'Root','#ff69c8',1,1,123);
                    INSERT INTO chat_user_roles VALUES(7,42,124);
                """)
                server.ensure_chat_role_image_columns(db)
                columns = {row[1] for row in db.execute("PRAGMA table_info(chat_roles)")}
                self.assertIn("role_image_storage_name", columns)
                self.assertIn("role_image_mime", columns)
                role = db.execute("SELECT * FROM chat_roles WHERE role_id=42").fetchone()
                assignment = db.execute("SELECT role_id FROM chat_user_roles WHERE user_id=7").fetchone()
        self.assertEqual(role["name"] if isinstance(role, sqlite3.Row) else role[1], "Root")
        self.assertEqual(assignment[0], 42)
        self.assertEqual(role["role_image_storage_name"] if isinstance(role, sqlite3.Row) else role[-2], "")

    def test_role_image_upload_is_stored_privately_and_appears_in_presentation(self):
        image = self.root / "star.png"
        image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
        stored = server.chat_store_role_image(2, image, "star.png")
        self.assertEqual(stored["url"], "/chat/role-image?id=2")
        with server.chat_db() as db:
            row = db.execute("SELECT role_image_storage_name,role_image_mime FROM chat_roles WHERE role_id=2").fetchone()
        target = self.role_image_root / row["role_image_storage_name"]
        self.assertTrue(target.is_file())
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        self.assertEqual(row["role_image_mime"], "image/png")
        presentation = server.chat_role_presentation([1])
        artist_role = next(role for role in presentation[1]["roles"] if role["name"] == "Artist")
        self.assertEqual(artist_role["image_url"], "/chat/role-image?id=2")


    def test_admin_can_set_role_image_from_shared_file_path(self):
        image = self.root / "shared-badge.png"
        image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)

        class FakeHandler:
            def parse_multipart(self):
                return {"csrf": "csrf", "role_id": "2", "role_image_path": "images/shared-badge.png"}, []
            def redirect(self, location):
                self.location = location
            def respond_page(self, title, body, status=200):
                self.title, self.body, self.status = title, body, status

        handler = FakeHandler()
        with mock.patch.object(server, "ADMIN_CONFIG", {"secret": "test"}), \
             mock.patch.object(server, "csrf_for", return_value="csrf"), \
             mock.patch.object(server, "safe_path", return_value=image):
            server.chat_admin_role_image(handler, "admin-token")
        self.assertEqual(handler.location, "/admin/chat/roles")
        presentation = server.chat_role_presentation([1])
        artist = next(role for role in presentation[1]["roles"] if role["name"] == "Artist")
        self.assertEqual(artist["image_url"], "/chat/role-image?id=2")


    def test_role_image_route_allows_signed_in_chat_or_admin_sessions_only(self):
        image = self.root / "role.png"
        image.write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 32)
        server.chat_store_role_image(2, image, "role.png")

        class FakeHandler:
            def __init__(self, admin_token):
                self.admin_token = admin_token
                self.sent_file = None
                self.sent_bytes = None
            def cookies(self):
                return {}
            def admin_authenticated(self):
                return self.admin_token
            def send_file(self, path, inline=False):
                self.sent_file = (path, inline)
            def send_bytes(self, data, content_type, status=200):
                self.sent_bytes = (data, content_type, status)

        request = type("Parsed", (), {"path": "/chat/role-image", "query": "id=2"})()
        admin_handler = FakeHandler("admin-session")
        server.chat_handle_get(admin_handler, request)
        self.assertTrue(admin_handler.sent_file[0].is_file())
        self.assertTrue(admin_handler.sent_file[1])

        anonymous_handler = FakeHandler(None)
        server.chat_handle_get(anonymous_handler, request)
        self.assertEqual(anonymous_handler.sent_bytes[2], 404)

    def test_role_image_can_be_cleared_without_deleting_role(self):
        image = self.root / "badge.gif"
        image.write_bytes(b"GIF89a" + b"0" * 32)
        server.chat_store_role_image(1, image, "badge.gif")
        with server.chat_db() as db:
            stored = db.execute("SELECT role_image_storage_name FROM chat_roles WHERE role_id=1").fetchone()[0]
        server.chat_clear_role_image(1)
        with server.chat_db() as db:
            role = db.execute("SELECT name,role_image_storage_name FROM chat_roles WHERE role_id=1").fetchone()
        self.assertEqual(role["name"], "Member")
        self.assertEqual(role["role_image_storage_name"], "")
        self.assertFalse((self.role_image_root / stored).exists())

    def test_invalid_image_extension_is_rejected(self):
        fake = self.root / "fake.svg"
        fake.write_text("<svg></svg>", encoding="utf-8")
        with self.assertRaises(ValueError):
            server._chat_image_type(fake.name, fake)


if __name__ == "__main__":
    unittest.main()
