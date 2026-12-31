import gzip
import tempfile
import unittest
from pathlib import Path

from filed import perf


class PerfHelperTests(unittest.TestCase):
    def test_accepts_gzip(self):
        self.assertTrue(perf.accepts_gzip("gzip, deflate, br"))
        self.assertTrue(perf.accepts_gzip("deflate, gzip;q=0.5"))
        self.assertFalse(perf.accepts_gzip("gzip;q=0"))
        self.assertFalse(perf.accepts_gzip("br"))
        self.assertFalse(perf.accepts_gzip(""))

    def test_compressible_types(self):
        for kind in ("text/html; charset=utf-8", "text/css", "application/javascript; charset=utf-8", "application/json"):
            self.assertTrue(perf.is_compressible(kind), kind)
        for kind in ("image/png", "video/mp4", "audio/wav", "application/zip"):
            self.assertFalse(perf.is_compressible(kind), kind)

    def test_gzip_round_trip(self):
        data = b"hello world " * 1000
        packed = perf.gzip_bytes(data)
        self.assertLess(len(packed), len(data))
        self.assertEqual(gzip.decompress(packed), data)

    def test_versioned_assets_only_touch_asset_references(self):
        html = '<link href="/assets/site.css"><script src="/assets/chat.js"></script><a href="/files/x.css">'
        out = perf.version_assets(html, "9")
        self.assertIn('/assets/site.css?v=9"', out)
        self.assertIn('/assets/chat.js?v=9"', out)
        self.assertIn('href="/files/x.css"', out)

    def test_etag_matching(self):
        tag = perf.make_etag("a", 1, 2)
        self.assertTrue(perf.etag_matches(tag, tag))
        self.assertTrue(perf.etag_matches('"other", ' + tag, tag))
        self.assertTrue(perf.etag_matches("W/" + tag, tag))
        self.assertFalse(perf.etag_matches('"other"', tag))
        self.assertFalse(perf.etag_matches("", tag))

    def test_asset_cache_refreshes_when_file_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "a.css"
            path.write_text("a{}" * 500)
            cache = perf.AssetCache()
            first = cache.get(path)
            self.assertIs(first, cache.get(path))
            self.assertIsNotNone(cache.gzipped(first))
            path.write_text("b{}" * 700)
            second = cache.get(path)
            self.assertNotEqual(first["etag"], second["etag"])

    def test_ttl_cache_expires(self):
        cache = perf.TTLCache(0.05)
        cache.set("k", 1)
        self.assertEqual(cache.get("k"), 1)
        import time
        time.sleep(0.08)
        self.assertIsNone(cache.get("k"))


if __name__ == "__main__":
    unittest.main()
