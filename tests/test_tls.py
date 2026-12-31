import os
import socket
import ssl
import stat
import tempfile
import threading
import unittest
from pathlib import Path

from filed import tls


class TLSTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)

    def make_cert(self, name="a"):
        return tls.generate_self_signed(self.dir / (name + ".crt"), self.dir / (name + ".key"),
                                        ["localhost", "127.0.0.1"])

    def test_generated_key_is_private_and_not_overwritten(self):
        cert, key = self.make_cert()
        self.assertEqual(stat.S_IMODE(key.stat().st_mode), 0o600)
        with self.assertRaises(tls.TLSConfigError):
            self.make_cert()

    def test_context_is_hardened(self):
        cert, key = self.make_cert()
        context = tls.build_context(cert, key)
        self.assertEqual(context.minimum_version, ssl.TLSVersion.TLSv1_2)
        self.assertTrue(context.options & ssl.OP_NO_COMPRESSION)
        names = {cipher["name"] for cipher in context.get_ciphers()}
        self.assertFalse([name for name in names if "CBC" in name or "RC4" in name or "3DES" in name], names)

    def test_real_handshake_negotiates_modern_tls(self):
        cert, key = self.make_cert()
        holder = tls.ReloadingContext(cert, key)
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        port = listener.getsockname()[1]
        served = []

        def serve():
            raw, _ = listener.accept()
            with holder.context.wrap_socket(raw, server_side=True) as secure:
                served.append(secure.version())
                secure.sendall(secure.recv(16))

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        client_context = ssl.create_default_context(cafile=str(cert))
        with socket.create_connection(("127.0.0.1", port), timeout=5) as raw:
            with client_context.wrap_socket(raw, server_hostname="localhost") as secure:
                secure.sendall(b"ping")
                self.assertEqual(secure.recv(16), b"ping")
                self.assertIn(secure.version(), ("TLSv1.2", "TLSv1.3"))
        thread.join(5)
        listener.close()
        self.assertTrue(served)

    def test_old_tls_versions_are_refused(self):
        cert, key = self.make_cert()
        context = tls.build_context(cert, key)
        listener = socket.socket()
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        result = []

        def serve():
            raw, _ = listener.accept()
            try:
                context.wrap_socket(raw, server_side=True)
                result.append("accepted")
            except ssl.SSLError as exc:
                result.append("refused")

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        client = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        client.check_hostname = False
        client.verify_mode = ssl.CERT_NONE
        try:
            client.minimum_version = ssl.TLSVersion.TLSv1
            client.maximum_version = ssl.TLSVersion.TLSv1_1
            client.set_ciphers("ALL:@SECLEVEL=0")
        except (ssl.SSLError, ValueError):
            listener.close()
            self.skipTest("this OpenSSL build cannot even offer TLS 1.1")
        try:
            with socket.create_connection(("127.0.0.1", listener.getsockname()[1]), timeout=5) as raw:
                client.wrap_socket(raw, server_hostname="localhost")
        except (ssl.SSLError, OSError):
            pass
        thread.join(5)
        listener.close()
        self.assertEqual(result, ["refused"])

    def test_certificate_is_reloaded_when_files_change(self):
        cert, key = self.make_cert("one")
        clock = [0.0]
        holder = tls.ReloadingContext(cert, key, check_seconds=10, clock=lambda: clock[0])
        first = holder.context
        self.assertIs(holder.context, first)
        # Renew in place (what certbot / tailscale cert do).
        new_cert, new_key = self.make_cert("two")
        os.replace(new_cert, cert)
        os.replace(new_key, key)
        clock[0] = 5
        self.assertIs(holder.context, first)          # not due for a check yet
        clock[0] = 11
        self.assertIsNot(holder.context, first)       # picked up the renewal

    def test_a_broken_renewal_keeps_the_old_certificate(self):
        cert, key = self.make_cert("one")
        clock = [0.0]
        holder = tls.ReloadingContext(cert, key, check_seconds=1, clock=lambda: clock[0])
        first = holder.context
        cert.write_text("garbage")
        clock[0] = 5
        self.assertIs(holder.context, first)

    def test_environment_configuration(self):
        self.assertIsNone(tls.from_environment({}))
        with self.assertRaises(tls.TLSConfigError):
            tls.from_environment({tls.CERT_ENV: "/x.pem"})
        cert, key = self.make_cert()
        self.assertIsNotNone(tls.from_environment({tls.CERT_ENV: str(cert), tls.KEY_ENV: str(key)}))
        with self.assertRaises(tls.TLSConfigError):
            tls.from_environment({tls.CERT_ENV: str(self.dir / "missing.pem"), tls.KEY_ENV: str(key)})


if __name__ == "__main__":
    unittest.main()
