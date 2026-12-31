"""Regression tests for the 1.2.199 security hardening, exercised through Filed's own code paths."""
import base64
import hashlib
import hmac
import http.client
import json
import os
import socket
import sqlite3
import ssl
import tempfile
import threading
import time
import unittest
from contextlib import closing
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import mock

from filed import server, tls, vault, security

KEY = base64.b64encode(bytes(range(32))).decode()

NEW_SCHEMA = """
CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL, approved INTEGER NOT NULL DEFAULT 1,
    session_epoch INTEGER NOT NULL DEFAULT 0);
CREATE TABLE chat_revoked_sessions(sid TEXT PRIMARY KEY, expires_at INTEGER NOT NULL);
CREATE TABLE chat_bans(user_id INTEGER PRIMARY KEY, banned_at INTEGER NOT NULL);
CREATE TABLE chat_presence(user_id INTEGER PRIMARY KEY, last_seen INTEGER);
CREATE TABLE chat_settings(setting_key TEXT PRIMARY KEY, setting_value TEXT);
INSERT INTO chat_users(user_id,username) VALUES(1,'bob');
INSERT INTO chat_users(user_id,username) VALUES(2,'carol');
"""
LEGACY_SCHEMA = """
CREATE TABLE chat_users(user_id INTEGER PRIMARY KEY, username TEXT NOT NULL, approved INTEGER NOT NULL DEFAULT 1);
CREATE TABLE chat_bans(user_id INTEGER PRIMARY KEY, banned_at INTEGER NOT NULL);
CREATE TABLE chat_presence(user_id INTEGER PRIMARY KEY, last_seen INTEGER);
CREATE TABLE chat_settings(setting_key TEXT PRIMARY KEY, setting_value TEXT);
INSERT INTO chat_users(user_id,username) VALUES(1,'bob');
"""
SECRET = b"s" * 40


class SessionBase(unittest.TestCase):
    schema = NEW_SCHEMA

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "chat.sqlite3"
        with closing(sqlite3.connect(self.db_path)) as connection:
            with connection as db:
                db.executescript(self.schema)
        self.patches = [mock.patch.object(server, "CHAT_DB_PATH", self.db_path),
                        mock.patch.object(server, "CHAT_SECRET", SECRET)]
        for patch in self.patches:
            patch.start()
        server.SESSION_CACHE.clear()

    def tearDown(self):
        server.SESSION_CACHE.clear()
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def read(self, token):
        server.SESSION_CACHE.clear()
        return server.chat_session_read(token)


class SessionRevocationTests(SessionBase):
    def test_logout_revokes_only_that_cookie(self):
        first = server.chat_session_create("user", "bob", 1)
        second = server.chat_session_create("user", "bob", 1)
        self.assertEqual(self.read(first)["uid"], 1)
        server.chat_session_revoke(first)
        self.assertIsNone(self.read(first))
        self.assertEqual(self.read(second)["uid"], 1)

    def test_a_forged_cookie_cannot_fill_the_revocation_table(self):
        token = server.chat_session_create("user", "bob", 1)
        encoded, signature = token.split(".")
        server.chat_session_revoke(encoded + "." + "0" * len(signature))
        server.chat_session_revoke("garbage")
        with closing(sqlite3.connect(self.db_path)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM chat_revoked_sessions").fetchone()[0], 0)

    def test_epoch_bump_signs_out_every_old_cookie_but_not_new_ones(self):
        old = server.chat_session_create("user", "bob", 1)
        other_user = server.chat_session_create("user", "carol", 2)
        server.chat_bump_session_epoch(1)
        self.assertIsNone(self.read(old))
        self.assertEqual(self.read(other_user)["uid"], 2)
        fresh = server.chat_session_create("user", "bob", 1)
        self.assertEqual(self.read(fresh)["uid"], 1)

    def test_cookie_issued_before_this_release_still_works_until_the_epoch_changes(self):
        payload = {"kind": "user", "name": "bob", "uid": 1, "sid": "legacy-sid", "exp": int(time.time()) + 3600}
        encoded = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
        token = encoded + "." + hmac.new(SECRET, encoded.encode("ascii"), hashlib.sha256).hexdigest()
        self.assertEqual(self.read(token)["uid"], 1)
        server.chat_bump_session_epoch(1)
        self.assertIsNone(self.read(token))

    def test_tampered_epoch_is_rejected(self):
        token = server.chat_session_create("user", "bob", 1)
        encoded, signature = token.split(".")
        padded = encoded + "=" * (-len(encoded) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
        payload["ep"] = 99
        forged = base64.urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode()).decode().rstrip("=")
        self.assertIsNone(self.read(forged + "." + signature))


class LegacyDatabaseTests(SessionBase):
    schema = LEGACY_SCHEMA

    def test_databases_without_the_new_columns_keep_working(self):
        token = server.chat_session_create("user", "bob", 1)
        self.assertEqual(self.read(token)["uid"], 1)
        server.chat_session_revoke(token)          # creates the revocation table on demand
        self.assertIsNone(self.read(token))


class CredentialFileTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)

    def test_new_password_files_use_scrypt_and_verify(self):
        path = self.dir / "credentials.json"
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(vault.KEY_ENV, None), os.environ.pop(vault.KEY_FILE_ENV, None)
            server.save_password_config("shared-passphrase-one", str(path))
            config = server.load_optional_config(str(path))
        self.assertTrue(config["salt"].startswith(security.SCRYPT_TAG))
        self.assertTrue(server.password_matches("shared-passphrase-one", config))
        self.assertFalse(server.password_matches("shared-passphrase-two", config))
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_with_a_master_key_the_file_is_sealed_and_still_loads(self):
        path = self.dir / "credentials.json"
        with mock.patch.dict(os.environ, {vault.KEY_ENV: KEY}):
            server.save_password_config("shared-passphrase-one", str(path))
            raw = path.read_bytes()
            self.assertTrue(vault.is_sealed(raw))
            self.assertNotIn(b"password_hash", raw)
            self.assertTrue(server.password_matches("shared-passphrase-one", server.load_optional_config(str(path))))
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(vault.KEY_ENV, None), os.environ.pop(vault.KEY_FILE_ENV, None)
            with self.assertRaises(SystemExit):
                server.load_optional_config(str(path))      # sealed, but the key is gone: fail closed

    def test_a_credentials_file_from_the_previous_release_still_works_and_is_sealed_on_first_read(self):
        salt = bytes(range(16))
        digest = hashlib.pbkdf2_hmac("sha256", b"old-shared-password", salt, 310_000, dklen=32)
        document = {"salt": base64.b64encode(salt).decode(), "password_hash": base64.b64encode(digest).decode(),
                    "secret": base64.b64encode(b"k" * 32).decode(), "rounds": 310_000}
        path = self.dir / "credentials.json"
        path.write_text(json.dumps(document))
        with mock.patch.dict(os.environ, {vault.KEY_ENV: KEY}):
            config = server.load_optional_config(str(path))
            self.assertTrue(server.password_matches("old-shared-password", config))
            self.assertTrue(vault.is_sealed(path.read_bytes()))

    def test_admin_and_main_files_cannot_be_swapped(self):
        main, admin = self.dir / "credentials.json", self.dir / "admin.json"
        with mock.patch.dict(os.environ, {vault.KEY_ENV: KEY}), mock.patch.object(server, "ADMIN_CONFIG_TEXT", str(admin)):
            server.save_password_config("main-passphrase-123", str(main))
            server.save_password_config("admin-passphrase-123", str(admin))
            admin.write_bytes(main.read_bytes())            # attacker copies the shared-password file over the admin one
            with self.assertRaises(SystemExit):
                server.load_optional_config(str(admin))

    def test_admin_sessions_are_short_lived(self):
        config = {"secret": b"x" * 32}
        long_token = server.session_token(config)           # a 30-day token
        self.assertTrue(server.valid_session(long_token, config))
        self.assertFalse(server.valid_session(long_token, config, server.ADMIN_SESSION_SECONDS))
        short = server.session_token(config, server.ADMIN_SESSION_SECONDS)
        self.assertTrue(server.valid_session(short, config, server.ADMIN_SESSION_SECONDS))
        self.assertLessEqual(server.ADMIN_SESSION_SECONDS, 24 * 3600)


class SecureDefaultsTests(unittest.TestCase):
    def test_no_implicit_superuser_or_plaintext_listener(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("FILED_SUPERUSERS", None)
            self.assertEqual(server.configured_superusers(), set())
        self.assertIn(server.HTTP_PORT_TEXT.lower(), server.HTTP_PORT_OFF_WORDS)
        self.assertEqual(server.HTTP_HOST, "127.0.0.1")
        self.assertEqual(server.Handler.server_version, "Filed")

    def test_source_contains_no_hardcoded_account_names(self):
        source = Path(server.__file__).read_text(encoding="utf-8")
        self.assertNotIn('raw = "alice"', source)


class EchoHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def do_GET(self):
        body = b"hello"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class NativeTLSServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        cert, key = tls.generate_self_signed(Path(self.temp.name) / "c.pem", Path(self.temp.name) / "k.pem", ["127.0.0.1"])
        self.cert = cert
        self.httpd = server.FiledServer(("127.0.0.1", 0), EchoHandler)
        self.httpd.tls = tls.ReloadingContext(cert, key)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.server_close)
        self.addCleanup(self.httpd.shutdown)

    def https_get(self):
        context = ssl.create_default_context(cafile=str(self.cert))
        connection = http.client.HTTPSConnection("127.0.0.1", self.port, context=context, timeout=5)
        connection.request("GET", "/")
        response = connection.getresponse()
        return response.status, response.read()

    def test_serves_over_tls(self):
        self.assertEqual(self.https_get(), (200, b"hello"))

    def test_plain_http_to_the_tls_port_gets_no_http_answer(self):
        with socket.create_connection(("127.0.0.1", self.port), timeout=5) as raw:
            raw.sendall(b"GET / HTTP/1.0\r\n\r\n")
            raw.settimeout(5)
            try:
                data = raw.recv(64)
            except OSError:
                data = b""
        self.assertFalse(data.startswith(b"HTTP/"))

    def test_a_stalled_handshake_does_not_block_other_visitors(self):
        stalled = socket.create_connection(("127.0.0.1", self.port), timeout=5)   # connects, then says nothing
        try:
            started = time.monotonic()
            self.assertEqual(self.https_get(), (200, b"hello"))
            self.assertLess(time.monotonic() - started, 3)
        finally:
            stalled.close()


if __name__ == "__main__":
    unittest.main()
