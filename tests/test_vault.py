import base64
import os
import stat
import tempfile
import unittest
from pathlib import Path

from filed import vault


KEY_A = base64.b64encode(bytes(range(32))).decode()
KEY_B = base64.b64encode(bytes(range(1, 33))).decode()


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def env(self, key=KEY_A, mode=None):
        env = {}
        if key:
            env[vault.KEY_ENV] = key
        if mode:
            env[vault.MODE_ENV] = mode
        return env

    def test_key_parsing_accepts_hex_and_base64_only_at_32_bytes(self):
        self.assertEqual(vault.parse_key_text(bytes(range(32)).hex()), bytes(range(32)))
        self.assertEqual(vault.parse_key_text(KEY_A), bytes(range(32)))
        for bad in ("", "short", base64.b64encode(b"x" * 16).decode(), "zz" * 32):
            with self.assertRaises(vault.VaultError):
                vault.parse_key_text(bad)

    def test_round_trip_hides_plaintext_and_binds_purpose(self):
        master = vault.parse_key_text(KEY_A)
        blob = vault.seal(b"super secret value", "filed:credentials", master)
        self.assertTrue(vault.is_sealed(blob))
        self.assertNotIn(b"super secret value", blob)
        self.assertEqual(vault.unseal(blob, "filed:credentials", master), b"super secret value")
        with self.assertRaises(vault.VaultError):
            vault.unseal(blob, "filed:admin", master)  # blobs cannot be swapped between purposes
        with self.assertRaises(vault.VaultError):
            vault.unseal(blob, "filed:credentials", vault.parse_key_text(KEY_B))

    def test_tampering_is_detected_and_nonces_are_fresh(self):
        master = vault.parse_key_text(KEY_A)
        first = vault.seal(b"data", "p", master)
        self.assertNotEqual(first, vault.seal(b"data", "p", master))
        # Flip one bit of the *decoded* ciphertext so base64 stays valid and only the GCM tag can catch it.
        raw = bytearray(base64.b64decode(first[len(vault.MAGIC):].strip()))
        raw[vault.NONCE_BYTES + 1] ^= 0x01
        forged = vault.MAGIC + base64.b64encode(bytes(raw)) + b"\n"
        with self.assertRaises(vault.VaultError):
            vault.unseal(forged, "p", master)

    def test_plain_file_is_sealed_in_place_when_a_key_exists(self):
        path = self.dir / "credentials.json"
        path.write_bytes(b'{"secret": "plain"}')
        self.assertEqual(vault.read_secret_file(path, "filed:credentials", self.env()), b'{"secret": "plain"}')
        on_disk = path.read_bytes()
        self.assertTrue(vault.is_sealed(on_disk))
        self.assertNotIn(b"plain", on_disk)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(vault.read_secret_file(path, "filed:credentials", self.env()), b'{"secret": "plain"}')

    def test_sealed_file_without_key_fails_closed(self):
        path = self.dir / "s"
        vault.write_secret_file(path, b"x", "p", self.env())
        with self.assertRaises(vault.VaultError):
            vault.read_secret_file(path, "p", self.env(key=None))

    def test_auto_without_key_keeps_plain_private_files(self):
        path = self.dir / "s"
        vault.write_secret_file(path, b"x", "p", self.env(key=None))
        self.assertEqual(path.read_bytes(), b"x")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(vault.read_secret_file(path, "p", self.env(key=None)), b"x")

    def test_required_mode_needs_a_key(self):
        path = self.dir / "s"
        with self.assertRaises(vault.VaultError):
            vault.write_secret_file(path, b"x", "p", self.env(key=None, mode="required"))
        path.write_bytes(b"x")
        with self.assertRaises(vault.VaultError):
            vault.read_secret_file(path, "p", self.env(key=None, mode="required"))
        self.assertEqual(vault.read_secret_file(path, "p", self.env(mode="required")), b"x")
        self.assertTrue(vault.is_sealed(path.read_bytes()))

    def test_off_mode_never_seals(self):
        path = self.dir / "s"
        vault.write_secret_file(path, b"x", "p", self.env(mode="off"))
        self.assertEqual(path.read_bytes(), b"x")

    def test_key_file_must_be_private(self):
        key_file = self.dir / "master.key"
        key_file.write_text(KEY_A + "\n")
        os.chmod(key_file, 0o644)
        with self.assertRaises(vault.VaultError):
            vault.load_master_key({vault.KEY_FILE_ENV: str(key_file)})
        os.chmod(key_file, 0o600)
        self.assertEqual(vault.load_master_key({vault.KEY_FILE_ENV: str(key_file)}), bytes(range(32)))

    def test_systemd_credential_is_used(self):
        (self.dir / vault.CREDENTIAL_NAME).write_text(KEY_A)
        self.assertEqual(vault.load_master_key({"CREDENTIALS_DIRECTORY": str(self.dir)}), bytes(range(32)))

    def test_generated_key_is_private_and_never_overwritten(self):
        path = vault.generate_master_key_file(self.dir / "k" / "master.key")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(len(vault.load_master_key({vault.KEY_FILE_ENV: str(path)})), 32)
        with self.assertRaises(vault.VaultError):
            vault.generate_master_key_file(path)

    def test_status_line_reports_the_truth(self):
        self.assertIn("NOT ACTIVE", vault.status({}))
        self.assertIn("active", vault.status(self.env()))
        with self.assertRaises(vault.VaultError):
            vault.status({vault.MODE_ENV: "required"})


if __name__ == "__main__":
    unittest.main()
