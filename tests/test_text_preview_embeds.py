import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server


class TextPreviewEmbedTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "notes").mkdir()
        (self.root / "docs").mkdir()
        (self.root / "dev" / "filed").mkdir(parents=True)
        (self.root / "notes" / "diagram.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (self.root / "dev" / "filed" / "filed-file.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (self.root / "root-image.webp").write_bytes(b"RIFF0000WEBP")
        (self.root / "notes" / "clip.mp4").write_bytes(b"video")
        (self.root / "notes" / "clip.webm").write_bytes(b"video")
        (self.root / "notes" / "clip.avi").write_bytes(b"video")
        (self.root / "dev" / "filed" / "root-clip.webm").write_bytes(b"video")
        (self.root / "notes" / "a clip with spaces.webm").write_bytes(b"video")
        (self.root / "notes" / "not-image.txt").write_text("not an image", encoding="utf-8")
        self.root_patch = mock.patch.object(server, "ROOT", self.root)
        self.root_patch.start()

    def tearDown(self):
        self.root_patch.stop()
        self.temp.cleanup()

    def test_relative_image_embed_resolves_from_text_file_directory(self):
        rendered = server.render_text_preview(
            "A diagram: ![sample diagram](diagram.png)", "notes/readme.txt", "/media", {}
        )
        self.assertIn('class="text-document-image"', rendered)
        self.assertIn('src="/media?path=notes%2Fdiagram.png"', rendered)
        self.assertIn('alt="sample diagram"', rendered)

    def test_root_relative_image_embed_works(self):
        rendered = server.render_text_preview(
            "![root image](/root-image.webp)", "notes/readme.txt", "/admin/media", {}
        )
        self.assertIn('src="/admin/media?path=root-image.webp"', rendered)

    def test_plain_relative_image_path_embeds_inline(self):
        rendered = server.render_text_preview(
            "notes:\ndiagram.png\n", "notes/readme.txt", "/media", {}
        )
        self.assertIn('class="text-document-image"', rendered)
        self.assertIn('src="/media?path=notes%2Fdiagram.png"', rendered)

    def test_plain_rooted_image_path_embeds_when_mentioned_in_a_sentence(self):
        rendered = server.render_text_preview(
            "Look at /notes/diagram.png here.", "readme.txt", "/media", {}
        )
        self.assertIn('class="text-document-image"', rendered)
        self.assertIn('src="/media?path=notes%2Fdiagram.png"', rendered)

    def test_plain_relative_video_path_uses_chat_style_click_to_load_player(self):
        rendered = server.render_text_preview(
            "clip.mp4", "notes/readme.txt", "/media", {}
        )
        self.assertIn('class="text-document-video chat-video-embed"', rendered)
        self.assertIn('class="chat-video-load text-document-video-load"', rendered)
        self.assertIn('data-video-url="/media?path=notes%2Fclip.mp4"', rendered)
        self.assertIn('data-stream-url="/stream/start?path=notes%2Fclip.mp4"', rendered)
        self.assertIn('data-transcode-on-unsupported="1"', rendered)

    def test_avi_path_embeds_video_and_admin_conversion_links(self):
        rendered = server.render_text_preview(
            "clip.avi", "notes/readme.txt", "/admin/media", {}
        )
        self.assertIn('data-video-url="/admin/media?path=notes%2Fclip.avi"', rendered)
        self.assertIn('data-stream-url="/admin/stream/start?path=notes%2Fclip.avi"', rendered)
        self.assertIn('data-video-mime="video/x-msvideo"', rendered)

    def test_video_path_with_spaces_is_supported_when_it_is_a_standalone_line(self):
        rendered = server.render_text_preview(
            "a clip with spaces.webm", "notes/readme.txt", "/media", {}
        )
        self.assertIn('class="text-document-video chat-video-embed"', rendered)
        self.assertIn('data-video-url="/media?path=notes%2Fa+clip+with+spaces.webm"', rendered)

    def test_admin_video_preview_uses_admin_stream_endpoint(self):
        rendered = server.render_text_preview(
            "clip.mp4", "notes/readme.txt", "/admin/media", {}
        )
        self.assertIn('data-video-url="/admin/media?path=notes%2Fclip.mp4"', rendered)
        self.assertIn('data-stream-url="/admin/stream/start?path=notes%2Fclip.mp4"', rendered)

    def test_standalone_image_path_accepts_custom_visual_size(self):
        rendered = server.render_text_preview(
            "diagram.png {width=320px height=200px}", "notes/readme.txt", "/media", {}
        )
        self.assertIn('class="text-document-image"', rendered)
        self.assertIn('style="width:320px;height:200px;max-width:100%;max-height:80vh"', rendered)

    def test_markdown_image_accepts_percentage_width(self):
        rendered = server.render_text_preview(
            "![diagram](diagram.png){width=50%}", "notes/readme.txt", "/media", {}
        )
        self.assertIn('alt="diagram"', rendered)
        self.assertIn('style="width:50%;max-width:100%;max-height:80vh"', rendered)

    def test_markdown_image_falls_back_to_filed_root_and_consumes_size_suffix(self):
        rendered = server.render_text_preview(
            "![Filed File](dev/filed/filed-file.png){width=320px height=180px}",
            "docs/readme.txt", "/media", {}
        )
        self.assertIn('class="text-document-image"', rendered)
        self.assertIn('src="/media?path=dev%2Ffiled%2Ffiled-file.png"', rendered)
        self.assertIn('alt="Filed File"', rendered)
        self.assertIn('style="width:320px;height:180px;max-width:100%;max-height:80vh"', rendered)
        self.assertNotIn("{width=320px height=180px}", rendered)

    def test_standalone_video_path_accepts_custom_visual_size(self):
        rendered = server.render_text_preview(
            "clip.mp4 {width=640px height=360px}", "notes/readme.txt", "/media", {}
        )
        self.assertIn('class="text-document-video chat-video-embed"', rendered)
        self.assertIn('style="width:640px;height:360px;max-width:100%;max-height:80vh"', rendered)
        self.assertIn('class="chat-video-load text-document-video-load"', rendered)

    def test_video_path_falls_back_to_filed_root_and_applies_custom_size(self):
        rendered = server.render_text_preview(
            "dev/filed/root-clip.webm {width=480px height=270px}",
            "docs/readme.txt", "/media", {}
        )
        self.assertIn('class="text-document-video chat-video-embed"', rendered)
        self.assertIn('style="width:480px;height:270px;max-width:100%;max-height:80vh"', rendered)
        self.assertIn('data-video-url="/media?path=dev%2Ffiled%2Froot-clip.webm"', rendered)
        self.assertNotIn("{width=480px height=270px}", rendered)

    def test_inline_video_path_accepts_custom_width(self):
        rendered = server.render_text_preview(
            "Watch clip.mp4 {width=75%} here.", "notes/readme.txt", "/media", {}
        )
        self.assertIn('style="width:75%;max-width:100%;max-height:80vh"', rendered)
        self.assertIn('here.', rendered)

    def test_media_size_rejects_arbitrary_css(self):
        rendered = server.render_text_preview(
            "diagram.png {width=320px;color:red}", "notes/readme.txt", "/media", {}
        )
        self.assertNotIn('style="', rendered)
        self.assertIn("color:red", rendered)

    def test_custom_emoji_shortcode_is_rendered_as_a_protected_preview_image(self):
        emoji_id = "A" * 32
        rendered = server.render_text_preview(
            "Hello :party_blob:!", "notes/readme.txt", "/media", {"party_blob": emoji_id}
        )
        self.assertIn('src="/preview/emoji?id=' + emoji_id + '"', rendered)
        self.assertIn('alt=":party_blob:"', rendered)

    def test_unicode_emoji_stays_as_text_and_copy_source_is_not_modified(self):
        rendered = server.render_text_preview("hello 😀", "notes/readme.txt", "/media", {})
        self.assertEqual(rendered, "hello 😀")

    def test_unsafe_or_non_image_embeds_remain_plain_text(self):
        source = (
            '![remote](https://example.invalid/image.png) '
            '![escape](../outside.png) '
            '![text](not-image.txt) '
            '![html](active.svg)'
        )
        rendered = server.render_text_preview(source, "notes/readme.txt", "/media", {})
        self.assertNotIn('<img ', rendered)
        self.assertIn("https://example.invalid/image.png", rendered)
        self.assertIn("../outside.png", rendered)
        self.assertIn("not-image.txt", rendered)

    def test_absolute_filed_paths_render_as_internal_navigation_links(self):
        rendered = server.render_text_preview(
            "Visit /CHATS, /chats/vc, /memes/images and /welcome_centre/rules.txt.",
            "welcome_centre/guide.txt", "/media", {}
        )
        self.assertIn('class="text-document-path-link" href="/?path=CHATS">/CHATS</a>,', rendered)
        self.assertIn('href="/?path=chats%2Fvc">/chats/vc</a>', rendered)
        self.assertIn('href="/?path=memes%2Fimages">/memes/images</a>', rendered)
        self.assertIn('href="/?path=welcome_centre%2Frules.txt">/welcome_centre/rules.txt</a>.', rendered)

    def test_external_urls_and_parent_traversal_are_not_linkified_as_filed_paths(self):
        rendered = server.render_text_preview(
            "https://example.invalid/path and /../private", "guide.txt", "/media", {}
        )
        self.assertNotIn('class="text-document-path-link"', rendered)
        self.assertIn("https://example.invalid/path", rendered)
        self.assertIn("/../private", rendered)

    def test_html_is_escaped_and_does_not_become_markup(self):
        rendered = server.render_text_preview("<script>alert(1)</script>", "notes/readme.txt")
        self.assertEqual(rendered, "&lt;script&gt;alert(1)&lt;/script&gt;")

    def test_preview_body_loads_chat_player_for_embedded_text_video(self):
        body = server.Handler.preview_body(
            object.__new__(server.Handler), "readme.txt", "text/plain", "/media", "/download", "/",
            text_content="clip.mp4", text_path="notes/readme.txt"
        )
        self.assertIn('/assets/stream-player.js', body)
        self.assertIn('text-document-video-load', body)
        self.assertIn('data-stream-url="/stream/start?path=notes%2Fclip.mp4"', body)

    def test_preview_body_keeps_original_text_for_copy(self):
        body = server.Handler.preview_body(
            object.__new__(server.Handler), "readme.txt", "text/plain", "/media", "/download", "/",
            text_content="Original 😀 source", text_path="notes/readme.txt"
        )
        self.assertIn("Copy text", body)
        self.assertIn("Download original", body)
        self.assertIn('class="text-document-source"', body)
        self.assertIn("Original 😀 source", body)

    def test_text_editor_shows_split_live_preview_with_initial_image_embed(self):
        target = self.root / "notes" / "readme.txt"
        target.write_text("![diagram](diagram.png){width=240px}", encoding="utf-8")
        handler = object.__new__(server.Handler)
        with mock.patch.object(server, "chat_emoji_preview_lookup", return_value={}):
            body = handler.text_editor_body(target, "notes/readme.txt", "csrf-token", "/edit", "/")
        self.assertIn('class="text-editor-workspace"', body)
        self.assertIn('id="text-editor-live-preview-content"', body)
        self.assertIn('data-render-url="/text-preview-render"', body)
        self.assertIn('class="text-document-image"', body)
        self.assertIn('style="width:240px;max-width:100%;max-height:80vh"', body)
        self.assertIn('Live preview', body)

    def test_text_editor_preview_endpoint_renders_unsaved_content_without_writing(self):
        target = self.root / "notes" / "readme.txt"
        target.write_text("old contents", encoding="utf-8")
        from urllib.parse import urlencode
        raw = urlencode({
            "csrf": "csrf-token",
            "path": "notes/readme.txt",
            "content": "![new diagram](diagram.png){width=240px}",
        }).encode("utf-8")
        handler = object.__new__(server.Handler)
        handler.read_body = lambda limit: raw
        handler.send_bytes = mock.Mock()
        with mock.patch.object(server, "csrf_for", return_value="csrf-token"), \
             mock.patch.object(server, "chat_session_read", return_value={"uid": 123}), \
             mock.patch.object(server, "require_chat_file_access"), \
             mock.patch.object(server, "require_file_edit"), \
             mock.patch.object(server, "chat_emoji_preview_lookup", return_value={}):
            handler.handle_text_preview_render("session-token", admin=False)
        self.assertEqual(target.read_text(encoding="utf-8"), "old contents")
        self.assertEqual(handler.send_bytes.call_count, 1)
        rendered = handler.send_bytes.call_args.args[0].decode("utf-8")
        self.assertIn('class="text-document-image"', rendered)
        self.assertIn('style="width:240px;max-width:100%;max-height:80vh"', rendered)

    def test_text_file_embedded_images_have_no_border_or_outline(self):
        css = (Path(server.__file__).parent / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn(".text-document-image,", css)
        self.assertIn("border: 0 !important;", css)
        self.assertIn("outline: 0 !important;", css)
        self.assertIn("box-shadow: none !important;", css)


if __name__ == "__main__":
    unittest.main()
