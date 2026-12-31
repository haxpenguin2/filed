import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class ChatLinkIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.script = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        self.server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")

    def test_youtube_links_keep_the_existing_thumbnail_and_title_preview(self):
        helper = self.script.split("function youtubeVideoInfo(url)", 1)[1].split("function loadYoutubePreview", 1)[0]
        self.assertIn('host === "youtu.be"', helper)
        self.assertIn('path === "/watch"', helper)
        self.assertIn("shorts|embed|live", helper)
        preview = self.script.split("function loadYoutubePreview(info, callback)", 1)[1].split("function trimPathPunctuation", 1)[0]
        self.assertIn("https://www.youtube.com/oembed?format=json&url=", preview)
        self.assertIn("response.title", preview)
        self.assertNotIn("response.author_name", preview)
        self.assertNotIn("author:", preview)

    def test_filed_paths_are_verified_before_becoming_simple_links(self):
        helper = self.script.split("function filePathAnchor(path, result)", 1)[1].split("function filePathLink", 1)[0]
        self.assertIn('elem("a", "chat-file-path-link", path)', helper)
        self.assertIn("link.href = result.url", helper)
        path_link = self.script.split("function filePathLink(parent, rawPath, rest, embed)", 1)[1].split("function renderAboutMe", 1)[0]
        self.assertIn('"/chat/path-link?path=" + encodeURIComponent(path)', path_link)
        self.assertIn("filePathAnchor(label, result)", path_link)
        self.assertIn("document.createTextNode(path)", path_link)
        self.assertNotIn("filePathEmbed", self.script)
        route = self.server.split('if parsed.path == "/chat/path-link":', 1)[1].split('if parsed.path == "/chat/profile":', 1)[0]
        self.assertIn('chat_resolve_path_text(raw, session["uid"])', route)
        resolver = self.server.split("def chat_resolve_path_text(", 1)[1].split("def require_chat_file_access", 1)[0]
        self.assertIn("safe_path(relative)", resolver)
        self.assertIn("require_chat_file_access(canonical, user_id)", resolver)
        self.assertIn('"/preview?" + urlencode({"path": canonical})', resolver)
        self.assertIn('"/?" + urlencode({"path": canonical})', resolver)
        self.assertIn('chat_json(handler, {"ok": False, "error": "File path not found"}, 404)', route)

    def test_typed_media_paths_embed_in_chat_but_not_in_aboutme(self):
        self.assertIn("function pathEmbed(anchor, media)", self.script)
        self.assertIn("pathEmbed(replacement, result.media)", self.script)
        self.assertIn("embed && result && result.ok && result.media", self.script)
        route = self.server.split('if parsed.path == "/chat/path-link":', 1)[1].split('if parsed.path == "/chat/profile":', 1)[0]
        self.assertNotIn("embed_type", route)
        self.assertIn("chat-path-embed", self.css)
        # No bytes are fetched by the lookup itself; videos wait for a click and audio does not preload.
        self.assertIn('audio.preload = "none"', self.script)
        self.assertIn("chat-video-load", self.script)

    def test_aboutme_uses_safe_linkifier_for_external_urls_and_filed_paths(self):
        self.assertIn("renderAboutMe(about, profile.about_me", self.script)
        helper = self.script.split("function renderAboutMe(parent, value)", 1)[1].split("function renderBody", 1)[0]
        self.assertIn("new RegExp(\"https?:", helper)
        self.assertIn("+ pathToken, \"ig\")", helper)
        self.assertIn('elem("a", "chat-inline-link", cleanUrl)', helper)
        self.assertIn("filePathLink(parent, token, source.substring(match.index), false)", helper)
        self.assertIn('external.rel = "noopener noreferrer"', helper)
        self.assertNotIn("innerHTML", helper)

    def test_file_and_external_links_are_highlighted_in_chat_and_aboutme(self):
        for selector in (
            ".chat-message-body .chat-file-path-link",
            ".chat-profile-aboutme .chat-file-path-link",
            ".chat-message-body .chat-inline-link",
            ".chat-profile-aboutme .chat-inline-link",
        ):
            self.assertIn(selector, self.css)
        self.assertIn("text-decoration:underline !important", self.css)
        self.assertIn("color:#b9a2d6 !important", self.css)

    def test_external_urls_in_chat_remain_links_and_youtube_previews_remain_supported(self):
        render = self.script.split("function renderBody(parent, value, autoplaySounds)", 1)[1].split("function showReplyBanner", 1)[0]
        self.assertIn("youtubePreview(parent, cleanUrl)", render)
        self.assertIn('elem("a", "chat-inline-link", cleanUrl)', render)
        self.assertIn('anchor.rel = "noopener noreferrer"', render)


if __name__ == "__main__":
    unittest.main()
