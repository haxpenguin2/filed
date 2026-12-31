import json
import tempfile
import unittest
from urllib.parse import urlencode
from unittest.mock import patch
from pathlib import Path

from filed.voice import VoiceStore
from filed import server


class VoiceStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.public = self.base / "public"
        self.public.mkdir()
        self.store = VoiceStore(self.base / "private", self.public)
        self.store.initialize()

    def tearDown(self):
        self.temp.cleanup()

    def test_mute_and_unmute_are_persistent_action_files(self):
        self.store.set_mute(7, True)
        user_dir = self.public / "chat" / "vc" / "users" / "7"
        self.assertTrue((user_dir / "mute").is_file())
        self.assertTrue((user_dir / "unmute").is_file())
        self.assertTrue(self.store.is_muted(7))
        self.store.set_mute(7, False)
        self.assertFalse(self.store.is_muted(7))
        state = json.loads((user_dir / ".state.json").read_text(encoding="utf-8"))
        self.assertFalse(state["muted"])

    def test_presence_and_signal_inbox_are_file_backed(self):
        self.store.set_mute(1, False)
        self.store.set_mute(2, False)
        self.store.touch(1, "alice")
        self.store.touch(2, "bob")
        people = self.store.online()
        self.assertEqual({person["user_id"] for person in people}, {1, 2})
        signal_id = self.store.send_signal(1, "alice", 2, "description", {"type": "offer"})
        signals = self.store.pop_signals(2)
        self.assertEqual(signals[0]["id"], signal_id)
        self.assertEqual(signals[0]["from"], 1)
        # Delivery is at-least-once: fetching does not delete until ACK.
        self.assertEqual(self.store.pop_signals(2)[0]["id"], signal_id)
        self.assertEqual(self.store.ack_signals(2, [signal_id]), 1)
        self.assertEqual(self.store.pop_signals(2), [])

    def test_signals_are_delivered_in_creation_order(self):
        self.store.touch(1, "alice")
        self.store.touch(2, "bob")
        with patch("filed.voice.time.time_ns", side_effect=[100, 200]):
            self.store.send_signal(1, "alice", 2, "description", {"type": "offer"})
            self.store.send_signal(1, "alice", 2, "candidate", {"candidate": "candidate"})
        messages = self.store.pop_signals(2)
        self.assertEqual([message["kind"] for message in messages], ["description", "candidate"])
        self.assertEqual(self.store.ack_signals(2, [message["id"] for message in messages]), 2)


    def test_presence_lease_tolerates_background_throttling_then_expires(self):
        with patch("filed.voice.time.time", return_value=1000):
            self.store.touch(9, "tab-waker")
        with patch("filed.voice.time.time", return_value=1085):
            self.assertEqual([person["user_id"] for person in self.store.online()], [9])
        with patch("filed.voice.time.time", return_value=1095):
            self.assertEqual(self.store.online(), [])
            self.assertTrue((self.store.presence_root / "9.json").exists())
        with patch("filed.voice.time.time", return_value=1241):
            self.assertEqual(self.store.online(), [])
            self.assertFalse((self.store.presence_root / "9.json").exists())

    def test_refresh_renews_members_but_never_resurrects_someone_who_left(self):
        self.assertIsNone(self.store.refresh(5, "ghost"))
        self.assertEqual(self.store.online(), [])
        self.store.touch(5, "alice")
        with patch("filed.voice.time.time", return_value=int(__import__("time").time()) + 50):
            self.assertEqual(self.store.refresh(5, "alice")["user_id"], 5)
        self.store.leave(5)
        self.assertIsNone(self.store.refresh(5, "alice"))
        self.assertEqual(self.store.online(), [])

    def test_refresh_keeps_sharing_flag_and_can_be_throttled(self):
        self.store.touch(6, "bob", sharing=True)
        self.assertTrue(self.store.refresh(6, "bob")["sharing"])
        self.assertTrue(self.store.refresh(6, "bob", min_interval=60)["throttled"])
        self.assertFalse(self.store.refresh(6, "bob", sharing=False)["sharing"])

    def test_hangup_from_a_member_who_already_left_is_delivered(self):
        server_text = Path(server.__file__).read_text(encoding="utf-8")
        self.assertIn('if kind != "hangup":', server_text)
        self.store.touch(2, "bob")
        signal_id = self.store.send_signal(1, "alice", 2, "hangup", {"tag": "abc"})
        self.assertEqual(self.store.pop_signals(2)[0]["id"], signal_id)

    def test_only_marked_folders_are_voice_directories(self):
        root = self.base / "file-root"
        ordinary = root / "ordinary"
        voice = root / "projects" / "hangout"
        ordinary.mkdir(parents=True)
        voice.mkdir(parents=True)
        (voice / ".filed-vc.json").write_text(
            json.dumps({"type": "filed-voice-channel", "created": 1}), encoding="utf-8"
        )
        with patch.object(server, "ROOT", root):
            self.assertFalse(server.is_voice_directory(ordinary))
            self.assertTrue(server.is_voice_directory(voice))
            link = root / "linked-vc"
            link.symlink_to(voice, target_is_directory=True)
            self.assertFalse(server.is_voice_directory(link))

    def test_voice_panel_uses_chat_document_styling_and_room_path(self):
        class FakeStore:
            def _user_dir(self, user_id):
                folder = self.base / str(user_id)
                folder.mkdir(parents=True, exist_ok=True)
                return folder
        store = FakeStore()
        store.base = self.base / "voice-users"
        with patch.object(server, "voice_store_for_room", return_value=store), \
             patch.object(server, "chat_csrf", return_value="csrf"), \
             patch.object(server, "voice_ice_servers", return_value=[]), \
             patch.object(server, "assign_tree_owner"):
            panel = server.voice_panel_html({"uid": 7, "name": "alice"}, "token", "projects/hangout")
        self.assertIn('class="vc-shell chat-document-panel vc-chat-style"', panel)
        self.assertIn('data-room-path="projects/hangout"', panel)
        self.assertIn("Join voice", panel)

    def test_custom_voice_folders_have_isolated_presence_and_signals(self):
        alpha = VoiceStore(self.base / "private", self.public, room_relative_path="projects/alpha")
        beta = VoiceStore(self.base / "private", self.public, room_relative_path="projects/beta")
        alpha.initialize()
        beta.initialize()

        alpha.touch(1, "alice")
        beta.touch(2, "bob")
        self.assertEqual([person["username"] for person in alpha.online()], ["alice"])
        self.assertEqual([person["username"] for person in beta.online()], ["bob"])
        self.assertNotEqual(alpha.private_root, beta.private_root)
        self.assertEqual(alpha.public_root, self.public / "projects" / "alpha")
        self.assertEqual(beta.public_root, self.public / "projects" / "beta")

        signal_id = alpha.send_signal(1, "alice", 2, "description", {"type": "offer"})
        self.assertEqual(alpha.pop_signals(2)[0]["id"], signal_id)
        self.assertEqual(alpha.ack_signals(2, [signal_id]), 1)
        self.assertEqual(beta.pop_signals(2), [])

    def test_ack_api_deletes_only_confirmed_signal_messages(self):
        from urllib.parse import urlsplit
        import json

        self.store.touch(1, "alice")
        self.store.touch(2, "bob")
        signal_id = self.store.send_signal(1, "alice", 2, "description", {"type": "offer"})
        body = urlencode({"csrf": "csrf", "ids": json.dumps([signal_id])}).encode("utf-8")

        class FakeHandler:
            headers = {}
            def cookies(self):
                return {server.CHAT_COOKIE_NAME: "session-token"}
            def read_body(self, limit):
                self.assert_limit = limit
                return body

        responses = []
        with patch.object(server, "chat_session_read", return_value={"uid": 2, "name": "bob"}), \
             patch.object(server, "voice_store_for_room", return_value=self.store), \
             patch.object(server, "chat_csrf_ok", return_value=True), \
             patch.object(server, "chat_json", side_effect=lambda handler, payload, status=200: responses.append((payload, status))):
            server.vc_handle_post(FakeHandler(), urlsplit("/vc/api/signals/ack"))

        self.assertEqual(responses[0][0], {"ok": True, "acknowledged": 1})
        self.assertEqual(self.store.pop_signals(2), [])

    def test_signal_retries_are_idempotent_while_pending(self):
        self.store.touch(1, "alice")
        self.store.touch(2, "bob")
        first = self.store.send_signal(1, "alice", 2, "description", {"type": "offer"}, client_id="signal_retry_001")
        second = self.store.send_signal(1, "alice", 2, "description", {"type": "offer"}, client_id="signal_retry_001")
        self.assertEqual(first, second)
        self.assertEqual(len(self.store.pop_signals(2)), 1)
        self.store.ack_signals(2, [first])
        third = self.store.send_signal(1, "alice", 2, "description", {"type": "offer"}, client_id="signal_retry_001")
        self.assertEqual(first, third)
        self.assertEqual(self.store.pop_signals(2), [])

    def test_signal_ack_rejects_path_like_ids(self):
        self.store.touch(1, "alice")
        self.store.touch(2, "bob")
        signal_id = self.store.send_signal(1, "alice", 2, "hangup", {})
        self.assertEqual(self.store.ack_signals(2, ["../" + signal_id, signal_id]), 1)
        self.assertEqual(self.store.pop_signals(2), [])

    def test_signal_dedupe_keys_are_scoped_to_the_recipient(self):
        for user_id, name in ((1, "alice"), (2, "bob"), (3, "carol")):
            self.store.touch(user_id, name)
        to_bob = self.store.send_signal(1, "alice", 2, "description", {"type": "offer"},
                                        client_id="shared_retry_id_001")
        to_carol = self.store.send_signal(1, "alice", 3, "description", {"type": "offer"},
                                          client_id="shared_retry_id_001")
        self.assertNotEqual(to_bob, to_carol)
        self.assertEqual(self.store.pop_signals(2)[0]["id"], to_bob)
        self.assertEqual(self.store.pop_signals(3)[0]["id"], to_carol)


if __name__ == "__main__":
    unittest.main()
