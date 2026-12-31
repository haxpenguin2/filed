import os
import stat
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from filed import age
from filed import server


FAKE_AGE = r'''#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
audit = os.environ.get("AGE_TEST_AUDIT")
if audit:
    Path(audit).write_text(json.dumps({"args": args, "environment": dict(os.environ)}))
try:
    output = Path(args[args.index("--output") + 1])
    source = Path(args[-1])
except Exception:
    raise SystemExit(20)

def ask(prompt):
    sys.stderr.write(prompt)
    sys.stderr.flush()
    return sys.stdin.readline().rstrip("\r\n")

password = ask("Enter passphrase: ")
if "--encrypt" in args:
    confirmation = ask("Confirm passphrase: ")
    if confirmation != password:
        raise SystemExit(21)
    output.write_bytes(b"FAKE-AGE\\0" + password.encode("utf-8") + b"\\0" + source.read_bytes())
else:
    try:
        blob = source.read_bytes()
        prefix, stored_password, payload = blob.split(b"\\0", 2)
    except Exception:
        raise SystemExit(22)
    if prefix != b"FAKE-AGE" or stored_password.decode("utf-8") != password:
        raise SystemExit(23)
    output.write_bytes(payload)
'''


class AgeBackendTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.fake_age = self.root / "age"
        self.fake_age.write_text(FAKE_AGE, encoding="utf-8")
        self.fake_age.chmod(0o700)
        self.source = self.root / "hello.txt"
        self.source.write_bytes(b"hello from Filed\n")

    def tearDown(self):
        self.temp.cleanup()

    def test_passphrase_validation(self):
        with self.assertRaises(age.AgeError):
            age.validate_passphrase("")
        with self.assertRaises(age.AgeError):
            age.validate_passphrase("line\nbreak")
        with self.assertRaises(age.AgeError):
            age.validate_passphrase("x" * 4097)
        self.assertEqual(age.validate_passphrase("sëcret"), "sëcret".encode("utf-8"))

    def test_encrypt_decrypt_round_trip_uses_terminal_prompts(self):
        encrypted = self.root / "hello.txt.age"
        decrypted = self.root / "decrypted.txt"
        age.encrypt_file(self.source, encrypted, "correct horse", binary=str(self.fake_age))
        self.assertEqual(encrypted.read_bytes().split(b"\\0", 1)[0], b"FAKE-AGE")
        age.decrypt_file(encrypted, decrypted, "correct horse", binary=str(self.fake_age))
        self.assertEqual(decrypted.read_bytes(), self.source.read_bytes())
        self.assertEqual(stat.S_IMODE(encrypted.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(decrypted.stat().st_mode), 0o600)

    def test_wrong_passphrase_does_not_leave_output(self):
        encrypted = self.root / "hello.txt.age"
        decrypted = self.root / "decrypted.txt"
        age.encrypt_file(self.source, encrypted, "correct horse", binary=str(self.fake_age))
        with self.assertRaises(age.AgeError):
            age.decrypt_file(encrypted, decrypted, "wrong horse", binary=str(self.fake_age))
        self.assertFalse(decrypted.exists())
        self.assertFalse(list(self.root.glob(".filed-age-*")))

    def test_existing_destination_is_never_overwritten(self):
        encrypted = self.root / "hello.txt.age"
        encrypted.write_bytes(b"keep me")
        with self.assertRaises(age.AgeError):
            age.encrypt_file(self.source, encrypted, "correct horse", binary=str(self.fake_age))
        self.assertEqual(encrypted.read_bytes(), b"keep me")

    def test_password_is_not_in_process_arguments_or_environment(self):
        encrypted = self.root / "hello.txt.age"
        audit = self.root / "audit.json"
        with mock.patch.dict(os.environ, {"AGE_TEST_AUDIT": str(audit)}):
            age.encrypt_file(self.source, encrypted, "not-in-argv-or-env", binary=str(self.fake_age))
        import json
        captured = json.loads(audit.read_text(encoding="utf-8"))
        self.assertNotIn("not-in-argv-or-env", repr(captured["args"]))
        self.assertNotIn("not-in-argv-or-env", repr(captured["environment"]))


class AgePreviewLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.encrypted = self.root / "report.pdf.age"
        self.encrypted.write_bytes(b"pretend encrypted")
        self.patcher = mock.patch.object(server.filed_age, "decrypt_file", side_effect=self.fake_decrypt)
        self.patcher.start()

    def tearDown(self):
        self.patcher.stop()
        server.age_temp_preview_cleanup_all()
        self.temp.cleanup()

    @staticmethod
    def fake_decrypt(source, destination, passphrase):
        Path(destination).write_bytes(b"temporary plaintext")
        Path(destination).chmod(0o600)
        return Path(destination)

    def test_temporary_preview_is_session_bound_and_can_be_closed(self):
        token = server.age_temp_preview_create(self.encrypted, "report.pdf.age", "password", 42, "session-a")
        record = server.age_temp_preview_get(token, 42, "session-a")
        self.assertTrue(record["path"].is_file())
        self.assertEqual(record["name"], "report.pdf")
        self.assertIsNone(server.age_temp_preview_get(token, 42, "session-b"))
        self.assertFalse(server.age_temp_preview_close(token, 42, "session-b"))
        self.assertTrue(server.age_temp_preview_close(token, 42, "session-a"))
        self.assertFalse(record["path"].exists())

    def test_temporary_preview_expires(self):
        token = server.age_temp_preview_create(self.encrypted, "report.pdf.age", "password", 42, "session-a")
        record = server.age_temp_preview_get(token, 42, "session-a")
        record["expires_at"] = 0
        self.assertIsNone(server.age_temp_preview_get(token, 42, "session-a"))
        self.assertFalse(record["path"].exists())

    def test_decrypted_filename_drops_only_the_final_age_suffix(self):
        self.assertEqual(server.age_decrypted_filename("archive.tar.gz.age"), "archive.tar.gz")
        self.assertEqual(server.age_decrypted_filename("photo.JPG.AGE"), "photo.JPG")


class FakeAgeHandler:
    def __init__(self, body=b"", fields=None, files=None):
        self.body = body
        self.multipart = (fields or {}, files or [])
        self.redirected_to = None
        self.response = None

    def read_body(self, _limit):
        return self.body

    def parse_multipart(self):
        return self.multipart

    def redirect(self, location, headers=None):
        self.redirected_to = location

    def respond_page(self, title, body, status=200, headers=None):
        self.response = (title, body, status, headers)


class AgeHandlerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name) / "public"
        self.root.mkdir()
        self.documents = self.root / "Documents"
        self.documents.mkdir()
        self.root_patch = mock.patch.object(server, "ROOT", self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)
        self.addCleanup(self.temp.cleanup)

    def _user_patches(self):
        return (
            mock.patch.object(server, "csrf_for", return_value="valid-csrf"),
            mock.patch.object(server, "chat_session_read", return_value={"uid": 42, "kind": "user"}),
            mock.patch.object(server, "require_chat_file_access"),
            mock.patch.object(server, "chat_file_enabled", return_value=False),
            mock.patch.object(server, "require_file_directory"),
        )

    def test_age_page_shows_upload_and_existing_file_controls(self):
        encrypted = self.documents / "report.pdf.age"
        encrypted.write_bytes(b"ciphertext")
        handler = FakeAgeHandler()
        with mock.patch.object(server, "ADMIN_CONFIG", {"secret": b"admin-secret"}),              mock.patch.object(server, "csrf_for", return_value="csrf"):
            server.Handler.age_page(handler, "admin-session", {"path": ["Documents/report.pdf.age"]}, admin=True)
        self.assertEqual(handler.response[0], "Age encryption")
        page = handler.response[1]
        self.assertIn("Decrypt permanently", page)
        self.assertIn("Open temporarily", page)
        self.assertIn("/admin/age/decrypt-existing", page)
        self.assertIn("/admin/age/open-existing", page)
        self.assertIn("/admin/age/encrypt-upload", page)
        self.assertIn("/admin/age/decrypt-upload", page)

    def test_existing_file_encrypt_creates_age_sibling_and_keeps_source(self):
        source = self.documents / "notes.txt"
        source.write_text("important notes", encoding="utf-8")
        body = b"csrf=valid-csrf&path=Documents%2Fnotes.txt&passphrase=secret"
        handler = FakeAgeHandler(body=body)

        def fake_encrypt(src, dest, passphrase):
            Path(dest).write_bytes(Path(src).read_bytes() + b" encrypted")

        patches = self._user_patches()
        with patches[0], patches[1], patches[2], patches[3], patches[4],              mock.patch.object(server.filed_age, "encrypt_file", side_effect=fake_encrypt),              mock.patch.object(server, "effective_file_owner", return_value=42),              mock.patch.object(server, "assign_file_owner"),              mock.patch.object(server, "record_file_activity"):
            server.Handler.handle_age_existing(handler, "user-session", "encrypt")
        self.assertEqual((self.documents / "notes.txt.age").read_bytes(), b"important notes encrypted")
        self.assertEqual(source.read_text(encoding="utf-8"), "important notes")
        self.assertIn("status=encrypted", handler.redirected_to)
        self.assertIsNone(handler.response)

    def test_uploaded_files_can_be_encrypted_as_a_batch(self):
        staging = Path(self.temp.name) / "staging"
        staging.mkdir()
        one = staging / "one.txt"
        two = staging / "two.txt"
        one.write_text("one", encoding="utf-8")
        two.write_text("two", encoding="utf-8")
        streams = [one.open("rb"), two.open("rb")]
        files = [("age_files", "one.txt", streams[0]), ("age_files", "two.txt", streams[1])]
        handler = FakeAgeHandler(fields={"csrf": "valid-csrf", "path": "Documents", "passphrase": "secret"}, files=files)

        def fake_encrypt(src, dest, passphrase):
            Path(dest).write_bytes(Path(src).read_bytes() + b" encrypted")

        patches = self._user_patches()
        with patches[0], patches[1], patches[2], patches[3], patches[4],              mock.patch.object(server.filed_age, "encrypt_file", side_effect=fake_encrypt),              mock.patch.object(server, "assign_file_owner"),              mock.patch.object(server, "record_file_activity"):
            server.Handler.handle_age_upload(handler, "user-session", "encrypt-upload")
        self.assertEqual((self.documents / "one.txt.age").read_bytes(), b"one encrypted")
        self.assertEqual((self.documents / "two.txt.age").read_bytes(), b"two encrypted")
        self.assertIn("status=encrypted", handler.redirected_to)
        self.assertFalse(one.exists())
        self.assertFalse(two.exists())

    def test_uploaded_age_file_can_be_decrypted_permanently(self):
        staging = Path(self.temp.name) / "staging"
        staging.mkdir()
        encrypted = staging / "report.pdf.age"
        encrypted.write_bytes(b"ciphertext")
        stream = encrypted.open("rb")
        handler = FakeAgeHandler(
            fields={"csrf": "valid-csrf", "path": "Documents", "passphrase": "secret", "mode": "permanent"},
            files=[("age_file", "report.pdf.age", stream)],
        )

        def fake_decrypt(src, dest, passphrase):
            Path(dest).write_bytes(b"pdf bytes")

        patches = self._user_patches()
        with patches[0], patches[1], patches[2], patches[3], patches[4], \
             mock.patch.object(server.filed_age, "decrypt_file", side_effect=fake_decrypt), \
             mock.patch.object(server, "assign_file_owner"), \
             mock.patch.object(server, "record_file_activity"):
            server.Handler.handle_age_upload(handler, "user-session", "decrypt-upload")
        self.assertEqual((self.documents / "report.pdf").read_bytes(), b"pdf bytes")
        self.assertIn("status=decrypted", handler.redirected_to)
        self.assertFalse(encrypted.exists())

    def test_uploaded_age_file_can_be_opened_temporarily(self):
        staging = Path(self.temp.name) / "staging"
        staging.mkdir()
        encrypted = staging / "report.pdf.age"
        encrypted.write_bytes(b"ciphertext")
        stream = encrypted.open("rb")
        handler = FakeAgeHandler(
            fields={"csrf": "valid-csrf", "path": "Documents", "passphrase": "secret", "mode": "temporary"},
            files=[("age_file", "report.pdf.age", stream)],
        )
        patches = self._user_patches()
        with patches[0], patches[1], patches[2], patches[3], patches[4],              mock.patch.object(server, "age_temp_preview_create", return_value="a" * 48) as create_preview,              mock.patch.object(server, "record_file_activity"):
            server.Handler.handle_age_upload(handler, "user-session", "decrypt-upload")
        self.assertEqual(handler.redirected_to, "/age/temp/" + "a" * 48)
        self.assertEqual(create_preview.call_args.args[:4], (str(encrypted), "report.pdf.age", "secret", 42))
        self.assertFalse((self.documents / "report.pdf").exists())

    def test_encrypted_files_route_to_age_controls_in_both_browsers(self):
        source = (Path(__file__).parents[1] / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('if target.name.casefold().endswith(".age"):', source)
        self.assertIn('if parsed.path == "/admin/preview" and target.name.casefold().endswith(".age"):', source)
        self.assertIn('href="/age">Age</a>', source)
        self.assertIn('href="/admin/age">Age encryption</a>', source)



if __name__ == "__main__":
    unittest.main()
