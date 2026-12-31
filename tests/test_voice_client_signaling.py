import unittest
from pathlib import Path


class VoiceClientSignalingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = (Path(__file__).parents[1] / "filed" / "assets" / "voice.js").read_text(encoding="utf-8")

    def test_stale_answers_after_offer_rollback_are_ignored(self):
        answer_start = self.script.index('if (description.type === "answer") {')
        offer_start = self.script.index('var collision = entry.makingOffer', answer_start)
        answer_handler = self.script[answer_start:offer_start]
        state_guard = 'if (pc.signalingState !== "have-local-offer") return;'
        self.assertIn(state_guard, answer_handler)
        self.assertLess(answer_handler.index(state_guard), answer_handler.index('await pc.setRemoteDescription(description)'))

    def test_peer_description_transitions_are_serialized(self):
        self.assertIn('operationQueue: Promise.resolve()', self.script)
        self.assertIn('function queuePeerOperation(entry, operation)', self.script)
        self.assertIn('await queuePeerOperation(entry, async function ()', self.script)

    def test_initial_offer_has_a_deterministic_single_initiator(self):
        self.assertIn('polite: selfId.localeCompare(peerId) > 0', self.script)
        self.assertIn('if (!entry.initialNegotiationDone && !entry.polite) return;', self.script)

    def test_ice_candidates_wait_until_their_sdp_is_sent(self):
        self.assertIn('outboundDescriptionReady: false', self.script)
        self.assertIn('if (!entry.outboundDescriptionReady) entry.outgoingCandidates.push(candidate);', self.script)
        self.assertIn('var sent = await sendSignal(peerId, "description", localDescription, entry.outboundDescriptionClientId);', self.script)
        self.assertIn('await flushOutgoingCandidates(peerId, entry);', self.script)

    def test_candidates_from_old_ice_generations_are_ignored(self):
        self.assertIn('function hasIceUsernameFragment(description, candidate)', self.script)
        self.assertIn('if (!hasIceUsernameFragment(pc.remoteDescription, candidate)) return;', self.script)

    def test_duplicate_signal_ids_are_not_processed_twice(self):
        self.assertIn('seenSignalIds: {}', self.script)
        self.assertIn('if (message.id && entry.seenSignalIds[message.id]) return true;', self.script)

    def test_signaling_state_change_retries_deferred_negotiation(self):
        self.assertIn('pc.onsignalingstatechange = function ()', self.script)
        self.assertIn('if (pc.signalingState === "stable" && entry.negotiationPending)', self.script)

    def test_signals_are_acknowledged_only_after_processing(self):
        self.assertIn('function acknowledgeSignals(signalIds)', self.script)
        self.assertIn('"/vc/api/signals/ack"', self.script)
        self.assertIn('var handled = await handleSignal(message);', self.script)
        self.assertIn('await acknowledgeSignals(acknowledgements)', self.script)

    def test_signal_posts_retry_with_an_idempotency_key(self):
        self.assertIn('client_id: clientId', self.script)
        self.assertIn('sendSignal(peerId, "description", localDescription, entry.outboundDescriptionClientId)', self.script)
        self.assertIn('for (var attempt = 0; attempt < 4; attempt++)', self.script)
        self.assertIn('function newSignalClientId()', self.script)

    def test_failed_ice_connections_automatically_restart(self):
        self.assertIn('function scheduleIceRecovery(peerId, entry, immediate)', self.script)
        self.assertIn('entry.pendingIceRestart = true;', self.script)
        self.assertIn('entry.descriptionRetryTimer = window.setTimeout', self.script)
        self.assertIn('pc.iceConnectionState === "failed"', self.script)
        self.assertIn('pc.createOffer(offerOptions)', self.script)

    def test_browser_wake_and_network_restore_refresh_presence_and_signaling(self):
        self.assertIn('document.addEventListener("visibilitychange"', self.script)
        self.assertIn('window.addEventListener("online"', self.script)
        self.assertIn('window.addEventListener("pageshow"', self.script)
        self.assertIn('function scheduleStatePoll(delay)', self.script)
        self.assertIn('scheduleStatePoll(5000)', self.script)

    def test_microphone_device_recovery_replaces_live_sender_tracks(self):
        self.assertIn('async function recoverMicrophone()', self.script)
        self.assertIn('audioSender.replaceTrack(nextTrack)', self.script)
        self.assertIn('navigator.mediaDevices.addEventListener("devicechange"', self.script)

    def test_candidate_and_state_pollers_back_off_on_server_errors(self):
        self.assertIn('Math.min(10000, 700 * Math.pow(2, Math.min(signalPollFailures, 4)))', self.script)
        self.assertIn('Math.min(30000, 5000 * Math.pow(2, Math.min(statePollFailures, 3)))', self.script)
        self.assertIn('var voiceGeneration = 0;', self.script)

    def test_manual_join_is_not_treated_as_a_resume(self):
        self.assertIn('id("vc-join").onclick = function () { joinVoice(false); };', self.script)
        self.assertNotIn('id("vc-join").onclick = joinVoice;', self.script)

    def test_resume_keeps_the_server_mute_state(self):
        self.assertIn('resume: isResume ? "1" : "0"', self.script)
        self.assertIn('localMuted = isResume ? !!result.data.muted : false;', self.script)

    def test_screen_share_audio_does_not_replace_a_voice_stream(self):
        self.assertIn('entry.audioEls[streamKey]', self.script)
        self.assertNotIn('entry.audio.srcObject', self.script)

    def test_connections_that_never_connect_are_rebuilt(self):
        self.assertIn('function scheduleConnectWatchdog(peerId, entry)', self.script)
        self.assertIn('function rebuildPeer(peerId, entry)', self.script)
        self.assertIn('scheduleConnectWatchdog(peerId, entry);', self.script)

    def test_late_heartbeats_do_not_drop_a_connected_call(self):
        self.assertIn('var grace = peerIsConnected(entry) ? 25000 : 8000;', self.script)
        self.assertIn('if (data.joined === false) reassertPresence();', self.script)

    def test_stale_signals_for_rebuilt_connections_are_dropped(self):
        self.assertIn('if (targetTag && (!entry || entry.tag !== targetTag))', self.script)
        self.assertIn('signalOrder <= peerLastSignal[peerId]', self.script)
        self.assertIn('remoteTag !== entry.remoteTag', self.script)

    def test_pagehide_hands_off_like_beforeunload(self):
        self.assertIn('window.addEventListener("pagehide"', self.script)
        self.assertIn('event.persisted', self.script)

    def test_blocked_remote_audio_resumes_on_any_gesture(self):
        self.assertIn('function resumeBlockedAudio()', self.script)
        self.assertIn('["click", "keydown", "touchstart"]', self.script)


if __name__ == "__main__":
    unittest.main()
