import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


class ChatPathSpacesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        (self.root / "My Videos").mkdir()
        (self.root / "My Videos" / "cool clip.mp4").write_bytes(b"x")
        (self.root / "My Videos" / "a song.mp3").write_bytes(b"x")
        (self.root / "My Videos" / "pic one.png").write_bytes(b"x")
        (self.root / "My Videos" / "vector.svg").write_text("<svg/>")
        (self.root / "My Videos" / "notes here.txt").write_text("hi")
        (self.root / "memes").mkdir()
        patcher = mock.patch.object(server, "ROOT", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = mock.patch.object(server, "require_chat_file_access", lambda rel, uid: None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def resolve(self, text):
        return server.chat_resolve_path_text(text, 1)

    def test_spaces_in_folder_and_file_names(self):
        r = self.resolve("/My Videos/cool clip.mp4 is great")
        self.assertEqual(r["matched"], "/My Videos/cool clip.mp4")
        self.assertEqual(r["kind"], "file")
        self.assertIn("My+Videos%2Fcool+clip.mp4", r["url"])

    def test_folder_with_space(self):
        r = self.resolve("/My Videos and more words")
        self.assertEqual((r["matched"], r["kind"]), ("/My Videos", "folder"))

    def test_longest_existing_prefix_wins_and_plain_words_stay_outside(self):
        self.assertEqual(self.resolve("/memes is where they live")["matched"], "/memes")

    def test_trailing_punctuation_is_not_part_of_the_path(self):
        self.assertEqual(self.resolve("/My Videos/notes here.txt.")["matched"], "/My Videos/notes here.txt")
        self.assertEqual(self.resolve("/memes,")["matched"], "/memes")

    def test_punctuation_and_parentheses_inside_names(self):
        odd = self.root / "yt_vids!! (dont fw this)"
        odd.mkdir()
        (odd / "v one.mp4").write_bytes(b"x")
        self.assertEqual(self.resolve("/yt_vids!! (dont fw this)/")["matched"], "/yt_vids!! (dont fw this)/")
        self.assertEqual(self.resolve("/yt_vids!! (dont fw this)/v one.mp4!!")["matched"], "/yt_vids!! (dont fw this)/v one.mp4")
        self.assertEqual(self.resolve("/yt_vids!! (dont fw this) lol")["matched"], "/yt_vids!! (dont fw this)")

    def test_relative_paths_do_not_span_spaces(self):
        self.assertIsNone(self.resolve("My Videos/cool clip.mp4"))
        self.assertEqual(self.resolve("memes")["matched"], "memes")

    def test_missing_traversal_and_hidden_paths_do_not_resolve(self):
        for text in ("/nope here", "/../etc/passwd", "/My Videos/../../x", "/.hidden"):
            self.assertIsNone(self.resolve(text), text)

    def test_stops_at_end_of_line(self):
        self.assertEqual(self.resolve("/memes\ncool clip.mp4")["matched"], "/memes")

    def test_media_kinds(self):
        self.assertEqual(self.resolve("/My Videos/cool clip.mp4")["media"]["type"], "video")
        self.assertEqual(self.resolve("/My Videos/a song.mp3")["media"]["type"], "audio")
        img = self.resolve("/My Videos/pic one.png")["media"]
        self.assertEqual(img["type"], "image")
        self.assertIn("/media?path=", img["url"])
        self.assertNotIn("media", self.resolve("/My Videos/vector.svg"))
        self.assertNotIn("media", self.resolve("/My Videos/notes here.txt"))
        self.assertNotIn("media", self.resolve("/My Videos"))

    def test_private_files_do_not_resolve(self):
        def deny(rel, uid):
            raise ValueError("File not found")
        with mock.patch.object(server, "require_chat_file_access", deny):
            self.assertIsNone(self.resolve("/My Videos/cool clip.mp4"))


class ChatPathSourceTests(unittest.TestCase):
    def setUp(self):
        base = Path(server.__file__).parent / "assets"
        self.js = (base / "chat.js").read_text(encoding="utf-8")

    def test_client_sends_the_line_and_embeds_in_chat_only(self):
        self.assertIn('"&text=" + encodeURIComponent(lookup)', self.js)
        self.assertIn("absorbFollowingText(placeholder", self.js)
        self.assertIn("filePathLink(parent, token, value.substring(match.index), true)", self.js)
        self.assertIn("filePathLink(parent, token, source.substring(match.index), false)", self.js)

    def test_trailing_marks_do_not_stop_the_lookup_from_spanning_spaces(self):
        self.assertIn("var lookup = pathLookupText(rawPath, rest);", self.js)
        self.assertNotIn("split.suffix ? path : pathLookupText", self.js)

    def test_path_autocomplete_is_gone(self):
        # Path suggestions are back (1.2.184) and understand paths with spaces.
        self.assertIn("function getPathSuggestionContexts()", self.js)
        self.assertIn("requestPathSuggestions(panel, contexts, index + 1", self.js)
        self.assertIn("/hyperlinks/suggest?q=", self.js)


if __name__ == "__main__":
    unittest.main()
