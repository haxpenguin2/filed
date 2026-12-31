import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from filed import server


class VoiceDiagnosticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).parents[1]
        cls.script = (root / "filed" / "assets" / "voice.js").read_text(encoding="utf-8")
        cls.server = (root / "filed" / "server.py").read_text(encoding="utf-8")
        cls.voice_css = (root / "filed" / "assets" / "voice.css").read_text(encoding="utf-8")
        cls.site_css = (root / "filed" / "assets" / "site.css").read_text(encoding="utf-8")

    def test_vc_channel_no_longer_contains_a_diagnostics_panel(self):
        self.assertNotIn('id="vc-diagnostics"', self.server)
        self.assertNotIn('id="vc-diag-copy"', self.server)
        self.assertNotIn('id="vc-diag-events"', self.server)
        self.assertNotIn("vc-diagnostics", self.voice_css)

    def test_diagnostics_page_contains_persisted_voice_log(self):
        self.assertIn('class="diag-card diag-voice-log"', self.server)
        self.assertIn('id="diag-vc-logs"', self.server)
        self.assertIn('id="diag-vc-samples"', self.server)
        self.assertIn('/api/voice-diagnostics?limit=200', self.server)
        self.assertIn('.diag-voice-table', self.site_css)

    def test_webrtc_stats_continue_to_collect_for_saved_quality_samples(self):
        self.assertIn('async function collectPeerDiagnostics(peerId, entry)', self.script)
        self.assertIn('pc.getStats()', self.script)
        self.assertIn('currentRoundTripTime', self.script)
        self.assertIn('packetsLost', self.script)
        self.assertIn('jitter', self.script)
        self.assertIn('bytesReceived', self.script)
        self.assertIn('bytesSent', self.script)
        self.assertIn('recordDiagnosticQualitySample()', self.script)
        self.assertIn('avg_loss_percent', self.script)

    def test_selected_candidate_pair_is_used_only_as_route_type_not_address(self):
        self.assertIn('selectedCandidatePairId', self.script)
        self.assertIn('candidateType', self.script)
        self.assertIn('TURN relay', self.script)
        self.assertIn('Direct / STUN', self.script)
        self.assertNotIn('remoteCandidate.address', self.script)
        self.assertNotIn('localCandidate.address', self.script)

    def test_event_tracking_posts_voice_and_device_events_to_backend(self):
        for event in ('Joined voice', 'Microphone changed', 'Speaker changed',
                      'Microphone muted', 'Screen sharing started', 'Network offline',
                      'Participant joined', 'ICE restart'):
            self.assertIn(event, self.script)
        self.assertIn('function recordDiagnosticEvent(kind, detail, metrics)', self.script)
        self.assertIn('"/vc/api/diagnostics"', self.script)

    def test_stats_poll_automatically_during_calls_and_write_periodic_samples(self):
        self.assertIn('function startDiagnosticPolling()', self.script)
        self.assertIn('function stopDiagnosticPolling()', self.script)
        self.assertIn('window.setInterval(function () { refreshDiagnostics(); }, 15000)', self.script)
        self.assertIn('Date.now() - diagnosticLastSampleAt >= 30000', self.script)
        self.assertNotIn('diagnosticsOpen()', self.script)

    def test_backend_stores_only_allowlisted_metrics_with_retention(self):
        self.assertIn('CREATE TABLE IF NOT EXISTS voice_diagnostic_logs', self.server)
        self.assertIn('def store_voice_diagnostic_log(user_id, room_path, event):', self.server)
        self.assertIn('DELETE FROM voice_diagnostic_logs WHERE created_at < ?', self.server)
        self.assertIn('LIMIT 1000', self.server)
        self.assertIn('"avg_rtt_ms"', self.server)
        self.assertIn('"avg_loss_percent"', self.server)

    def test_voice_diagnostic_storage_is_scoped_and_sanitized(self):
        with tempfile.TemporaryDirectory() as temporary:
            db_path = Path(temporary) / "chat.sqlite3"
            with patch.object(server, "CHAT_DB_PATH", db_path), patch.object(server, "MIRROR", None):
                with server.chat_db() as db:
                    db.executescript("""
                        CREATE TABLE chat_users (
                            user_id INTEGER PRIMARY KEY,
                            username TEXT NOT NULL
                        );
                        CREATE TABLE voice_diagnostic_logs (
                            diagnostic_id INTEGER PRIMARY KEY AUTOINCREMENT,
                            user_id INTEGER NOT NULL,
                            room_path TEXT NOT NULL,
                            session_id TEXT NOT NULL,
                            event_type TEXT NOT NULL,
                            detail TEXT NOT NULL DEFAULT '',
                            metrics_json TEXT NOT NULL DEFAULT '{}',
                            created_at INTEGER NOT NULL
                        );
                        INSERT INTO chat_users(user_id,username) VALUES (7,'alice');
                    """)
                event_id = server.store_voice_diagnostic_log(7, "projects/voice", {
                    "session_id": "session_123456",
                    "kind": "Quality sample",
                    "detail": "3/3 connected · RTT 42 ms",
                    "metrics": {
                        "peer_count": 3, "connected_peers": 3, "avg_rtt_ms": 42.4,
                        "avg_loss_percent": 0.25, "raw_sdp": "must not persist",
                        "rx_kbps": 32.5, "tx_kbps": 64.5,
                        "remote_candidate_address": "192.0.2.1"
                    }
                })
                with server.chat_db() as db:
                    row = db.execute("SELECT * FROM voice_diagnostic_logs WHERE diagnostic_id=?", (event_id,)).fetchone()
                metrics = json.loads(row["metrics_json"])
                self.assertEqual(row["user_id"], 7)
                self.assertEqual(row["room_path"], "projects/voice")
                self.assertEqual(row["event_type"], "Quality sample")
                self.assertEqual(metrics["avg_rtt_ms"], 42.4)
                self.assertNotIn("raw_sdp", metrics)
                self.assertNotIn("remote_candidate_address", metrics)

    def test_diagnostics_api_is_authenticated_and_routes_are_registered(self):
        self.assertIn('if parsed.path == "/api/voice-diagnostics":', self.server)
        self.assertIn('if path == "/vc/api/diagnostics":', self.server)
        self.assertIn('self.send_voice_diagnostics_json(parsed, diagnostics_session["uid"])', self.server)
        self.assertIn('chat_csrf_ok(handler, current_token, fields)', self.server)


if __name__ == "__main__":
    unittest.main()
