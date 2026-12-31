import unittest
from unittest import mock

from filed import server


class ListeningPresenceTests(unittest.TestCase):
    def setUp(self):
        self.previous = dict(server.LISTENING_NOW)
        server.LISTENING_NOW.clear()

    def tearDown(self):
        server.LISTENING_NOW.clear()
        server.LISTENING_NOW.update(self.previous)

    def test_song_metadata_is_stored_and_returned_as_a_copy(self):
        with mock.patch("filed.server.time.time", return_value=100.0):
            server.set_listening_now(42, {
                "title": "Track Name", "artist": "Artist Name", "album": "Album Name",
                "year": 2001, "genre": "Ambient", "path": "Music/Album/track.mp3",
                "location": "Music/Album/track.mp3", "listen_url": "/media?path=Music%2FAlbum%2Ftrack.mp3",
                "album_url": "/library?album=123456789abcde", "cover_url": "/cover?path=track.mp3",
            })
        with mock.patch("filed.server.time.time", return_value=100.5):
            result = server.listening_now_payloads()
        self.assertEqual(result[42]["title"], "Track Name")
        self.assertEqual(result[42]["artist"], "Artist Name")
        self.assertEqual(result[42]["album"], "Album Name")
        self.assertEqual(result[42]["location"], "Music/Album/track.mp3")
        result[42]["title"] = "changed locally"
        with mock.patch("filed.server.time.time", return_value=100.6):
            self.assertEqual(server.listening_now_payloads()[42]["title"], "Track Name")

    def test_external_action_urls_are_removed(self):
        server.set_listening_now(7, {
            "title": "Song", "listen_url": "https://example.invalid/song.mp3",
            "album_url": "//example.invalid/album", "cover_url": "/cover?path=song.mp3",
        })
        payload = server.listening_now_payloads()[7]
        self.assertEqual(payload["listen_url"], "")
        self.assertEqual(payload["album_url"], "")
        self.assertEqual(payload["cover_url"], "/cover?path=song.mp3")

    def test_empty_title_clears_current_song(self):
        server.set_listening_now(9, {"title": "Song", "artist": "Artist"})
        server.set_listening_now(9, "")
        self.assertNotIn(9, server.listening_now_payloads())

    def test_song_details_popup_is_connected_to_chat_and_online_list(self):
        from pathlib import Path
        root = Path(__file__).parents[1]
        js = (root / "filed/assets/chat.js").read_text(encoding="utf-8")
        source = (root / "filed/server.py").read_text(encoding="utf-8")
        css = (root / "filed/assets/site.css").read_text(encoding="utf-8")
        self.assertIn("function openListeningSong(song, listenerName)", js)
        self.assertIn('openListeningSong(listeningByUser[id]', js)
        self.assertIn('openListeningSong(song, personName)', js)
        self.assertIn('id="chat-song-overlay"', source)
        self.assertIn('id="chat-song-open-album"', source)
        self.assertIn('id="chat-song-listen"', source)
        self.assertIn(".chat-song-card", css)


    def test_song_details_use_legacy_browser_fallbacks(self):
        from pathlib import Path
        root = Path(__file__).parents[1]
        js = (root / "filed/assets/chat.js").read_text(encoding="utf-8")
        css = (root / "filed/assets/site.css").read_text(encoding="utf-8")
        self.assertIn("function setSongText(node, value)", js)
        self.assertIn("else node.innerText = value", js)
        self.assertIn("function stopSongEvent(event)", js)
        self.assertIn("else event.cancelBubble = true", js)
        self.assertIn('function songKeyIs(event, name, code)', js)
        self.assertIn('songKeyIs(event, "Enter", 13)', js)
        self.assertIn('songKeyIs(event, "Escape", 27)', js)
        self.assertIn('overlay.style.display = ""', js)
        self.assertIn('span.style.display = show ? "" : "none"', js)
        self.assertIn('top:0 !important; right:0 !important; bottom:0 !important; left:0 !important;', css)
        self.assertIn('display:inline-block !important;', css)
        self.assertIn('.chat-song-cover { float:left;', css)
        self.assertIn('.chat-song-content { display:grid;', css)


if __name__ == "__main__":
    unittest.main()
