import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


class MemeImageLibraryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.memes = self.root / "memes"
        self.images = self.memes / "images"
        self.images.mkdir(parents=True)
        self.patches = [
            mock.patch.object(server, "ROOT", self.root),
            mock.patch.object(server, "MEME_IMAGES_ROOT", self.images),
        ]
        for patch in self.patches:
            patch.start()

    def tearDown(self):
        for patch in reversed(self.patches):
            patch.stop()
        self.temp.cleanup()

    def test_image_library_is_created_under_public_memes_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with mock.patch.object(server, "ROOT", root), mock.patch.object(server, "MEME_IMAGES_ROOT", None):
                target = server.initialize_meme_image_storage()
            self.assertEqual(target, root / "memes" / "images")
            self.assertTrue(target.is_dir())

    def test_image_library_refuses_symlinked_memes_or_images_directory(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            outside = root / "outside"
            outside.mkdir()
            (root / "memes").symlink_to(outside, target_is_directory=True)
            with mock.patch.object(server, "ROOT", root), mock.patch.object(server, "MEME_IMAGES_ROOT", None):
                with self.assertRaises(SystemExit):
                    server.initialize_meme_image_storage()

    def test_library_lists_supported_images_and_ignores_hidden_unsupported_and_symlink_items(self):
        (self.images / "cat.PNG").write_bytes(b"png")
        (self.images / "party.webp").write_bytes(b"webp")
        (self.images / "notes.txt").write_text("not an image")
        (self.images / ".secret.png").write_bytes(b"hidden")
        outside = self.root / "outside.png"
        outside.write_bytes(b"outside")
        (self.images / "linked.png").symlink_to(outside)
        with mock.patch.object(server, "chat_user_can_access_chat_file_db", return_value=True):
            items = server.meme_image_library_items()
        self.assertEqual([item["name"] for item in items], ["cat.PNG", "party.webp"])
        self.assertTrue(items[0]["url"].startswith("/media?path=memes%2Fimages%2F"))
        self.assertEqual(items[0]["mime"], "image/png")

    def test_library_search_is_case_insensitive(self):
        (self.images / "Funny-Cat.jpg").write_bytes(b"jpg")
        (self.images / "other.gif").write_bytes(b"gif")
        with mock.patch.object(server, "chat_user_can_access_chat_file_db", return_value=True):
            items = server.meme_image_library_items("FUNNY")
        self.assertEqual([item["name"] for item in items], ["Funny-Cat.jpg"])

    def test_image_upload_validation_checks_extension_signature_and_size(self):
        import io
        valid_png = io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"x" * 24)
        mime, size = server.validate_meme_image_upload("cat.png", valid_png)
        self.assertEqual(mime, "image/png")
        self.assertEqual(size, 32)
        with self.assertRaises(ValueError):
            server.validate_meme_image_upload("cat.jpg", io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"x" * 24))
        with self.assertRaises(ValueError):
            server.validate_meme_image_upload("cat.svg", io.BytesIO(b"<svg/>"))

    def test_duplicate_image_names_get_a_unique_destination(self):
        (self.images / "cat.png").write_bytes(b"existing")
        destination = server.meme_image_destination("cat.png")
        self.assertEqual(destination.name, "cat (2).png")

    def test_meme_page_contains_upload_and_shared_library_gallery(self):
        body = server.meme_creator_page_body("csrf", "", True)
        self.assertIn('id="meme-image-library"', body)
        self.assertIn('id="meme-library-search"', body)
        self.assertIn('id="meme-library-refresh"', body)
        self.assertIn('href="/?path=memes%2Fimages"', body)
        self.assertIn('/api/meme-images/upload', (Path(__file__).parents[1] / "filed/assets/meme-maker.js").read_text())

    def test_authenticated_get_and_post_routes_expose_library_and_upload(self):
        source = (Path(__file__).parents[1] / "filed/server.py").read_text(encoding="utf-8")
        self.assertIn('if parsed.path == "/api/meme-images":', source)
        self.assertIn('if parsed.path == "/api/meme-images/upload":', source)
        self.assertIn('request_path == "/api/meme-images/upload"', source)
        self.assertIn('assign_file_owner(destination, 0)', source)

    def test_upload_handler_saves_to_shared_library_and_returns_image(self):
        import io
        import os
        import tempfile

        png_bytes = b"\x89PNG\r\n\x1a\n" + b"x" * 24
        temp = tempfile.NamedTemporaryFile(mode="w+b", dir=self.images, delete=False)
        temp.write(png_bytes)
        temp.seek(0)

        class FakeHandler:
            def __init__(self):
                self.result = None
                self.status = None

            def parse_multipart(self):
                return {"csrf": "token"}, [("file", "test-image.png", temp)]

            def send_bytes(self, data, content_type, status=200, headers=None, precompressed=None):
                self.result = json.loads(data.decode("utf-8"))
                self.status = status

        handler = FakeHandler()
        with mock.patch.object(server, "csrf_for", return_value="token"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 42}), \
             mock.patch.object(server, "require_file_directory"), \
             mock.patch.object(server, "assign_file_owner") as owner_mock, \
             mock.patch.object(server, "record_file_activity"):
            server.Handler.handle_meme_image_upload(handler, "session")
        self.assertEqual(handler.status, 201)
        self.assertTrue(handler.result["ok"])
        self.assertEqual(handler.result["image"]["path"], "memes/images/test-image.png")
        self.assertTrue((self.images / "test-image.png").is_file())
        owner_mock.assert_called_once_with(self.images / "test-image.png", 0)
        self.assertFalse(Path(temp.name).exists())


if __name__ == "__main__":
    unittest.main()
