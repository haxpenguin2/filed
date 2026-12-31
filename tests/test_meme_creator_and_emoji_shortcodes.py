import tempfile
import unittest
from pathlib import Path
from unittest import mock

from filed import server as filed_server

ROOT = Path(__file__).parents[1]


class MemeCreatorAndEmojiShortcodeTests(unittest.TestCase):
    def test_meme_creator_is_authenticated_and_saves_via_standard_upload(self):
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        js = (ROOT / "filed" / "assets" / "meme-maker.js").read_text(encoding="utf-8")
        self.assertIn('if parsed.path == "/meme":', server)
        self.assertIn('require_file_directory(directory, current_user_id)', server)
        self.assertIn('data-csrf=', server)
        self.assertIn('form.append("file", blob, safeFilename())', js)
        self.assertIn('request.open("POST", "/upload", true)', js)
        self.assertIn('canvas.toBlob', js)
        self.assertNotIn('WHEN THE BUILD FINALLY PASSES', server)
        self.assertNotIn('IT WAS THE MISSING SEMICOLON', server)

    def test_meme_maker_is_not_in_global_file_browser_nav(self):
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertNotIn('<a href="/meme">Meme maker</a>', server)
        self.assertIn('"meme-maker.js": "application/javascript; charset=utf-8"', server)
        self.assertTrue((ROOT / "filed" / "assets" / "meme-maker.js").is_file())

    def test_meme_caption_and_style_controls_redraw_preview_live(self):
        js = (ROOT / "filed" / "assets" / "meme-maker.js").read_text(encoding="utf-8")
        self.assertIn('["meme-top-text", "meme-bottom-text", "meme-top-size", "meme-bottom-size", "meme-font", "meme-fill", "meme-stroke", "meme-uppercase"]', js)
        self.assertIn('control.addEventListener("input", function ()', js)
        self.assertIn('control.addEventListener("change", function ()', js)

    def test_meme_creator_is_available_inside_chat_toolbar(self):
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        chat = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn('id="chat-meme-toggle"', server)
        self.assertIn('aria-controls="chat-meme-picker"', server)
        self.assertIn('id="chat-meme-picker"', server)
        toolbar_start = server.index('<div class="chat-action-toolbar"')
        toolbar_end = server.index('</div>', toolbar_start)
        self.assertIn('id="chat-meme-toggle"', server[toolbar_start:toolbar_end])
        self.assertIn('meme_creator_widget_html(meme_csrf, MEME_EDITED_PATH, meme_can_save, chat_mode=True)', server)
        self.assertIn('"chat-meme-picker"', chat)
        self.assertIn('toggleChatUtilityPanel("chat-meme-picker")', chat)
        self.assertIn('src="/assets/meme-maker.js?v=1.2.214"', server)
        with mock.patch.object(filed_server, "CHAT_SECRET", b"test-chat-secret"), \
             mock.patch.object(filed_server, "chat_file_owner", return_value=None):
            panel = filed_server.chat_document_panel_html({"uid": 7, "name": "alice"}, "session-token", "chat.txt", "/")
        self.assertIn('id="chat-meme-toggle"', panel)
        self.assertIn('id="chat-meme-picker"', panel)
        self.assertIn('data-save-path="memes/images/edited"', panel)
        self.assertLess(panel.index('class="chat-action-toolbar"'), panel.index('id="chat-meme-picker"'))
        self.assertLess(panel.index('id="chat-meme-picker"'), panel.index('class="chat-transcript-wrap"'))


    def test_chat_meme_creator_interactions_do_not_dismiss_the_panel(self):
        chat = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        meme = (ROOT / "filed" / "assets" / "meme-maker.js").read_text(encoding="utf-8")
        self.assertIn('function clickIsInsidePanel(panel, event, target)', chat)
        self.assertIn('clickIsInsidePanel(panel, event, target)', chat)
        self.assertIn('var chatMemePanel = byId("chat-meme-picker")', chat)
        self.assertIn('chatMemePanel.addEventListener("click"', chat)
        self.assertIn('event.stopPropagation()', chat)
        self.assertIn('link.addEventListener("click"', meme)
        self.assertIn('event.stopPropagation()', meme)


    def test_meme_add_text_creates_rendered_removable_text_layers(self):
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        meme = (ROOT / "filed" / "assets" / "meme-maker.js").read_text(encoding="utf-8")
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('id="meme-add-text"', server)
        self.assertIn('id="meme-extra-text-list"', server)
        self.assertIn('function addTextLayer()', meme)
        self.assertIn('remove.className = "quiet-button meme-extra-text-remove"', meme)
        self.assertIn('drawCaption(overlayCtx, input.value, position ? position.value : "middle", offsetFor(row), size ? size.value : 7)', meme)
        self.assertIn('.meme-extra-text-row', css)
        self.assertIn('You can add up to 8 extra text layers.', meme)

    def test_meme_creator_edits_and_exports_animated_gifs(self):
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        meme = (ROOT / "filed" / "assets" / "meme-maker.js").read_text(encoding="utf-8")
        self.assertIn('id="meme-format"', server)
        self.assertIn("function decodeGif(buffer)", meme)
        self.assertIn("function encodeGifBlob(done)", meme)
        self.assertIn('type: "image/gif"', meme)
        self.assertIn('"Download GIF"', meme)
        self.assertIn("function lzwEncode(pixels, out)", meme)


    def test_each_meme_caption_has_an_independent_size_control(self):
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        meme = (ROOT / "filed" / "assets" / "meme-maker.js").read_text(encoding="utf-8")
        self.assertIn('id="meme-top-size"', server)
        self.assertIn('id="meme-bottom-size"', server)
        self.assertIn('className = "meme-extra-text-size"', meme)
        self.assertIn('function drawCaption(c, raw, position, offset, sizeValue)', meme)
        self.assertIn('Number(sizeValue || 7)', meme)
        self.assertNotIn('id="meme-size"', server)
        self.assertIn('"meme-top-size", "meme-bottom-size"', meme)

    def test_chat_message_shortcode_resolves_builtin_and_custom_emoji(self):
        chat = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.assertIn('cry:"😢"', chat)
        self.assertIn('builtinEmojiShortcodes[token.substring(1, token.length - 1).toLowerCase()]', chat)
        self.assertIn('customEmoji[token.substring(1, token.length - 1)]', chat)

    def test_text_previews_render_builtin_shortcodes_as_unicode(self):
        server_source = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('def builtin_emoji_shortcode_lookup():', server_source)
        self.assertIn('BUILTIN_EMOJI_ALIASES', server_source)
        self.assertIn('builtin_emoji_shortcode_lookup().get(emoji_code.casefold())', server_source)
        with tempfile.TemporaryDirectory() as temporary:
            with mock.patch.object(filed_server, "ROOT", Path(temporary)):
                rendered = filed_server.render_text_preview("hello :cry: :heart: :unknown:")
        self.assertIn("😢", rendered)
        self.assertIn("❤️", rendered)
        self.assertIn(":unknown:", rendered)

    def test_picker_shortcode_library_contains_common_aliases(self):
        mapping = filed_server.builtin_emoji_shortcode_lookup()
        self.assertEqual(mapping["cry"], "😢")
        self.assertEqual(mapping["sob"], "😭")
        self.assertEqual(mapping["heart"], "❤️")
        self.assertEqual(mapping["thumbsup"], "👍")


    def test_chat_meme_creator_fullscreen_done_attaches_to_pending_chat_message(self):
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        chat = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        meme = (ROOT / "filed" / "assets" / "meme-maker.js").read_text(encoding="utf-8")
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('id="meme-done" disabled', server)
        self.assertIn('id="chat-meme-picker"', server)
        self.assertIn('id="meme-done"', server)
        self.assertIn('mountChatMemeFullscreen()', chat)
        self.assertIn('document.body.appendChild(chatMemePanel)', chat)
        self.assertIn('unmountChatMemeFullscreen()', chat)
        self.assertIn('document.addEventListener("filed:meme-done"', chat)
        self.assertIn('uploadChatFileWithDone(detail.file', chat)
        self.assertIn('setPendingFile(result.file', chat)
        self.assertIn('Meme attached to your message. Press Send to share it.', chat)
        self.assertIn('document.dispatchEvent(event)', meme)
        self.assertIn('new File([blob], filename, {type: blob.type || "image/png"', meme)
        self.assertIn('#chat-meme-picker.chat-meme-fullscreen', css)
        self.assertIn('body.filed-meme-fullscreen-open', css)

    def test_anton_is_default_meme_font_and_is_loaded_for_canvas(self):
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        meme = (ROOT / "filed" / "assets" / "meme-maker.js").read_text(encoding="utf-8")
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('<option value="Anton" selected>Anton</option>', server)
        self.assertIn('value || "Anton"', meme)
        self.assertIn("document.fonts.load('900 42px \"Anton\"')", meme)
        self.assertIn("fonts.googleapis.com/css2?family=Anton", meme)


    def test_meme_creator_uses_compact_consistent_links_layout(self):
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        with mock.patch.object(filed_server, "MEME_IMAGES_ROOT", Path("/tmp/memes/images")):
            markup = filed_server.meme_creator_widget_html("token", "memes/images", True)
        self.assertIn('class="meme-control-group"', markup)
        self.assertIn('class="meme-preview-panel"', markup)
        self.assertIn('class="meme-image-library-panel"', markup)
        self.assertIn('class="meme-source-button"', markup)
        self.assertNotIn('class="meme-dropzone"', markup)
        self.assertIn('grid-template-columns: minmax(250px, 310px) minmax(0, 1fr)', css)
        self.assertIn('--links-control-height: 32px', css)
        self.assertIn(':is(html body #page, #chat-meme-picker.chat-meme-fullscreen)', css)
        self.assertIn('href="/assets/site.css?v=1.2.214"', server)

    def test_meme_creator_has_no_redundant_example_caption_copy(self):
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        markup = filed_server.meme_creator_widget_html("token", "memes/images", True)
        self.assertNotIn("WHEN THE BUILD", server + markup)
        self.assertNotIn("BOTTOM CAPTION", markup)
        self.assertNotIn("Drop an image", markup)

    def test_version_is_consistent(self):
        init = (ROOT / "filed" / "__init__.py").read_text(encoding="utf-8")
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("1.2.214", init)
        self.assertIn('ASSET_VERSION = "1.2.214"', server)
        self.assertIn('Current release: **1.2.214**.', readme)


if __name__ == "__main__":
    unittest.main()
