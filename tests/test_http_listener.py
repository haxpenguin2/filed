import importlib
import io
import os
import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class PlainHTTPListenerTests(unittest.TestCase):
    def setUp(self):
        self.source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")

    def test_listener_is_configurable_and_off_by_default(self):
        self.assertIn('"FILED_HTTP_PORT"', self.source)
        self.assertIn('"FILED_HTTP_HOST"', self.source)
        self.assertIn("if HTTP_PORT_TEXT.lower() in HTTP_PORT_OFF_WORDS:", self.source)
        self.assertIn("http_server = start_http_listener()", self.source)

    def test_plain_handler_drops_secure_only_on_set_cookie(self):
        server = importlib.import_module("filed.server")
        sent = []

        class Probe(server.PlainHTTPHandler):
            def __init__(self):
                pass

        # Capture what the parent send_header would receive.
        parent = server.Handler
        original = parent.send_header
        parent.send_header = lambda self, k, v: sent.append((k, v))
        try:
            probe = Probe()
            probe.send_header("Set-Cookie", "a=b; Path=/; Max-Age=5; Secure; HttpOnly; SameSite=Lax")
            probe.send_header("Cache-Control", "no-store; Secure")
        finally:
            parent.send_header = original
        self.assertEqual(sent[0][1], "a=b; Path=/; Max-Age=5; HttpOnly; SameSite=Lax")
        self.assertEqual(sent[1][1], "no-store; Secure")

    def test_share_links_use_handler_scheme(self):
        server = importlib.import_module("filed.server")

        class FakeHeaders(dict):
            pass

        for cls, scheme in ((server.Handler, "https"), (server.PlainHTTPHandler, "http")):
            obj = cls.__new__(cls)
            obj.headers = FakeHeaders({"Host": "nas.lan:8081"})
            saved = server.PUBLIC_URL_TEXT
            server.PUBLIC_URL_TEXT = ""
            try:
                self.assertEqual(obj.public_base_url(), scheme + "://nas.lan:8081")
            finally:
                server.PUBLIC_URL_TEXT = saved


if __name__ == "__main__":
    unittest.main()
