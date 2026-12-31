import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

from filed import server


def tiny_png():
    def chunk(kind, payload):
        body = kind + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xffffffff)
    raw = b"\x00" + b"\xff\x00\x00\xff"
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)) +
            chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


ICO = b"\x00\x00\x01\x00\x01\x00" + b"\x00" * 20


class FakeHandler:
    def __init__(self, fields, files=None):
        self.fields, self.files = fields, files or []
        self.notice = self.error = None

    def parse_multipart(self):
        return self.fields, self.files

    def admin_dashboard_page(self, token, notice="", error=""):
        self.notice, self.error = notice, error


class SiteIconTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.site = Path(self._tmp.name) / "site"
        self.site.mkdir()
        self.patches = [
            mock.patch.object(server, "SITE_ROOT", self.site),
            mock.patch.object(server, "csrf_for", return_value="ok"),
            mock.patch.object(server, "ADMIN_CONFIG", {"secret": "x"}),
            mock.patch.object(server, "record_file_activity"),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self._tmp.cleanup()

    def upload(self, kind, data, name="icon.png", action="set"):
        src = Path(self._tmp.name) / ("upload-" + name)
        src.write_bytes(data)
        stream = open(src, "rb")
        try:
            handler = FakeHandler({"csrf": "ok", "kind": kind, "action": action}, [("icon_file", name, stream)])
            server.admin_site_icons_save(handler, "token")
        finally:
            stream.close()
        return handler

    def test_set_tab_icon_and_filed_icon(self):
        h = self.upload("favicon", tiny_png())
        self.assertEqual(h.notice, "Tab icon updated")
        self.assertEqual(server.site_icon_find("favicon"), self.site / "favicon.png")
        h = self.upload("filed-icon", ICO, "logo.ico")
        self.assertEqual(h.notice, "Filed icon updated")
        self.assertEqual(server.site_icon_find("filed-icon"), self.site / "filed-icon.ico")
        self.assertEqual(server.site_icon_mime(self.site / "filed-icon.ico"), "image/x-icon")

    def test_replacing_removes_old_format(self):
        self.upload("favicon", ICO, "a.ico")
        self.upload("favicon", tiny_png())
        self.assertFalse((self.site / "favicon.ico").exists())
        self.assertTrue((self.site / "favicon.png").exists())

    def test_rejects_non_images_and_svg(self):
        for data in (b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"not an image", b""):
            h = self.upload("favicon", data, "x.png")
            self.assertTrue(h.error)
        self.assertIsNone(server.site_icon_find("favicon"))

    def test_rejects_oversized(self):
        with mock.patch.object(server, "SITE_ICON_MAX_BYTES", 10):
            h = self.upload("favicon", tiny_png())
        self.assertIn("at most", h.error)

    def test_remove_and_bad_csrf_and_bad_kind(self):
        self.upload("favicon", tiny_png())
        h = self.upload("favicon", b"", action="clear")
        self.assertEqual(h.notice, "Tab icon removed")
        self.assertIsNone(server.site_icon_find("favicon"))
        h = FakeHandler({"csrf": "wrong", "kind": "favicon", "action": "clear"})
        server.admin_site_icons_save(h, "token")
        self.assertEqual(h.error, "Invalid request token")
        h = self.upload("../../etc/passwd", tiny_png())
        self.assertTrue(h.error)
        self.assertEqual([p.name for p in self.site.iterdir()], [])

    def test_symlink_icon_is_ignored(self):
        target = Path(self._tmp.name) / "secret.png"
        target.write_bytes(tiny_png())
        (self.site / "favicon.png").symlink_to(target)
        self.assertIsNone(server.site_icon_find("favicon"))

    def test_page_uses_custom_icons_and_injects_logo(self):
        html_default = server.page("T", '<div class="file-browser-top"><div class="path">x</div></div>')
        self.assertNotIn("filed-site-icon", html_default)
        self.assertIn('href="/favicon.png?v=0"', html_default)
        self.upload("favicon", tiny_png())
        self.upload("filed-icon", tiny_png())
        out = server.page("T", '<div class="file-browser-top"><div class="path">x</div></div>')
        text = out if isinstance(out, str) else out.decode("utf-8")
        self.assertIn('class="filed-site-icon"', text)
        self.assertIn("/filed-icon?v=", text)
        self.assertNotIn('href="/favicon.png?v=0"', text)

    def test_dashboard_section_has_both_forms(self):
        section = server.admin_site_icons_section("csrf")
        self.assertIn('value="filed-icon"', section)
        self.assertIn('value="favicon"', section)
        self.assertIn('action="/admin/site-icons"', section)
        self.upload("filed-icon", tiny_png())
        self.assertIn("Remove", server.admin_site_icons_section("csrf"))


if __name__ == "__main__":
    unittest.main()
