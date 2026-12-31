import unittest
from pathlib import Path

ROOT = Path(__file__).parents[1]


class ChatVideoEmbedTests(unittest.TestCase):
    def test_chat_attachments_use_filed_custom_player_and_webm_fallback(self):
        chat_js = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        player_js = (ROOT / "filed" / "assets" / "stream-player.js").read_text(encoding="utf-8")
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        video_branch = chat_js.split('} else if (mime.indexOf("video/") === 0) {', 1)[1].split('} else if (mime.indexOf("audio/") === 0) {', 1)[0]
        self.assertIn('elem("div", "chat-video-embed")', video_branch)
        self.assertIn('elem("div", "filed-video-player chat-video-player")', video_branch)
        self.assertIn('data-click-started', video_branch)
        self.assertIn('video.className = "preview chat-video-preview"', video_branch)
        self.assertIn('video.preload = "auto"', video_branch)
        self.assertIn('"/chat/stream/start?id=" + encodeURIComponent(file.id)', video_branch)
        self.assertIn('data-transcode-on-unsupported', video_branch)
        self.assertIn('player.setAttribute("data-source-mime", mime)', video_branch)
        self.assertIn('player.setAttribute("data-autoplay", "0")', video_branch)
        self.assertIn('var autoplayDisabled = root.getAttribute("data-autoplay") === "0"', player_js)
        self.assertIn('if (autoplayDisabled) autoplayRow.style.display = "none"', player_js)
        self.assertIn('var startupQuality = sourceMime === "video/mp4" ? "webm" : "1080p"', player_js)
        self.assertIn('window.FiledInitVideoPlayer(player)', video_branch)
        self.assertIn('src="/assets/stream-player.js"', server)
        self.assertIn('var CHAT_PREF_KEY = "filed-chat-video-prefs.v1"', player_js)
        self.assertIn('var isChatPlayer = !!(root.classList && root.classList.contains("chat-video-player"))', player_js)
        self.assertIn('var playerPrefs = isChatPlayer ? normalizedPrefs(readJson(CHAT_PREF_KEY, {})) : prefs', player_js)
        self.assertIn('if (isChatPlayer) {', player_js)
        self.assertIn('The browser blocked playback with audio.', player_js)
        self.assertIn('if (isChatPlayer && !isFullscreen())', player_js)
        self.assertIn('["webm", "WebM compatibility"]', player_js)
        self.assertIn('!video.canPlayType(sourceMime)', player_js)
        self.assertIn('var fallbackQuality = sourceMime === "video/mp4" ? "webm" : "1080p"', player_js)

    def test_chat_videos_load_only_on_click(self):
        chat_js = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        video_branch = chat_js.split('} else if (mime.indexOf("video/") === 0) {', 1)[1].split('} else if (mime.indexOf("audio/") === 0) {', 1)[0]
        render, click = video_branch.split("loadButton.onclick = function () {", 1)
        # Rendering a message creates only the placeholder: no <video>, no src, no player init.
        self.assertIn('elem("button", "chat-video-load")', render)
        self.assertNotIn("createElement(\"video\")", render)
        self.assertNotIn("video.src", render)
        self.assertNotIn("FiledInitVideoPlayer", render)
        # The player (and its network traffic) exists only inside the click handler.
        self.assertIn('document.createElement("video")', click)
        self.assertIn("video.src = url", click)
        self.assertIn("window.FiledInitVideoPlayer(player)", click)
        self.assertIn("loadedChatVideos", chat_js)

    def test_removed_players_are_stopped_and_released(self):
        player_js = (ROOT / "filed" / "assets" / "stream-player.js").read_text(encoding="utf-8")
        self.assertIn("function destroy() {", player_js)
        self.assertIn('video.removeAttribute("src"); video.load();', player_js)
        self.assertIn("window.MutationObserver", player_js)
        self.assertIn("window.FiledDestroyVideoPlayer = destroyPlayer", player_js)
        self.assertIn('data-click-started', player_js)
        # Chat players answer keyboard shortcuts only when they are the last one used.
        self.assertIn("if (isChatPlayer && keyOwner !== root) return;", player_js)
        # Media keys are claimed on play, never at init.
        self.assertIn("claimMediaSession();", player_js)

    def test_chat_video_embed_has_bounded_responsive_dimensions(self):
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertIn('.chat-attachment .chat-video-embed { position: relative; display: block; width: 100%; max-width: 480px; aspect-ratio: 16 / 9; height: auto; max-height: 270px;', css)
        self.assertIn('.chat-attachment .chat-video-preview { display: block; width: 100%; height: 100%; max-width: 100%; max-height: 100%; object-fit: contain;', css)

    def test_standalone_preview_keeps_advanced_player(self):
        server = (ROOT / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('body += STREAM_PLAYER_SCRIPT', server)
        self.assertIn('class="filed-video-player"', server)

    def test_youtube_preview_is_thumbnail_and_title_only(self):
        chat_js = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        css = (ROOT / "filed" / "assets" / "site.css").read_text(encoding="utf-8")
        preview = chat_js.split("function youtubePreview(parent, url) {", 1)[1].split("function trimPathPunctuation", 1)[0]
        self.assertIn('image.className = "chat-youtube-thumbnail"', preview)
        self.assertIn('elem("span", "chat-youtube-title", "Loading video title...")', preview)
        self.assertIn('card.appendChild(image);', preview)
        self.assertIn('card.appendChild(title);', preview)
        self.assertNotIn("chat-youtube-play", preview)
        self.assertNotIn("chat-youtube-author", preview)
        self.assertNotIn("chat-youtube-details", preview)
        self.assertIn('flex-direction: column', css)
        self.assertIn('gap: 7px', css)
        self.assertNotIn(".chat-youtube-play", css)
        self.assertNotIn(".chat-youtube-author", css)

    def test_youtube_preview_strips_pipe_delimiters_around_links(self):
        chat_js = (ROOT / "filed" / "assets" / "chat.js").read_text(encoding="utf-8")
        render = chat_js.split("function renderBody(parent, value, autoplaySounds) {", 1)[1].split("function showReplyBanner", 1)[0]
        self.assertIn('prefix = prefix.replace(/\\s*\\|\\s*$/, " ")', render)
        self.assertIn('urlParts.suffix = urlParts.suffix.replace(/\\|/g, "")', render)



if __name__ == "__main__":
    unittest.main()

