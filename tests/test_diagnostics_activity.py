import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from filed import server

DAY = 86400
# Monday 2026-11-09 00:00 UTC
MON = 1794182400


class DiagnosticsActivityTests(unittest.TestCase):
    def rows(self):
        return [
            ("user:1", "alice", MON + 21 * 3600, 10, False, False),
            ("user:1", "alice", MON + 21 * 3600 + 120, 30, True, True),
            ("user:1", "alice", MON + 3 * 3600, 20, False, False),
            ("user:2", "bob", MON + 21 * 3600 + 60, 5, False, False),
            ("user:1", "alice", MON + DAY + 21 * 3600, 10, False, False),
            ("user:1", "alice", MON + 2 * DAY + 21 * 3600, 10, False, False),
        ]

    def test_hours_week_and_totals_are_counted_in_utc(self):
        rows = sorted(self.rows(), key=lambda row: row[2])
        report = server.build_activity_report(rows, ["bob", "alice"], now=MON + 3 * DAY)
        self.assertEqual(report["total_messages"], 6)
        self.assertEqual(report["total_people"], 2)
        self.assertEqual(report["week"][0 * 24 + 21], 3)
        self.assertEqual(report["week"][1 * 24 + 21], 1)
        self.assertEqual(report["week"][0 * 24 + 3], 1)
        self.assertEqual(sum(report["week"]), 6)
        self.assertEqual(report["online_now"], ["alice", "bob"])
        self.assertEqual(report["busiest_day"], ["2026-11-09", 4])
        self.assertEqual(len(report["daily"]), 60)

    def test_sessions_streaks_and_per_user_stats(self):
        rows = sorted(self.rows(), key=lambda row: row[2])
        report = server.build_activity_report(rows, now=MON + 3 * DAY)
        alice = [u for u in report["users"] if u["name"] == "alice"][0]
        self.assertEqual(alice["messages"], 5)
        self.assertEqual(alice["files"], 1)
        self.assertEqual(alice["replies"], 1)
        self.assertEqual(alice["active_days"], 3)
        self.assertEqual(alice["longest_streak"], 3)
        self.assertEqual(alice["hours"][21], 4)
        # four sessions: 03:00 alone, the 21:00 pair, then one on each following night
        self.assertEqual(alice["sessions"], 4)
        pair = 120 + server.ACTIVITY_SESSION_PAD
        self.assertEqual(alice["longest_session"], pair)
        self.assertEqual(alice["online_seconds"], 3 * server.ACTIVITY_SESSION_PAD + pair)
        self.assertEqual(report["users"][0]["name"], "alice")

    def test_longest_silence_and_empty_report(self):
        rows = sorted(self.rows(), key=lambda row: row[2])
        report = server.build_activity_report(rows, now=MON + 3 * DAY)
        self.assertEqual(report["longest_silence"]["seconds"], DAY)
        empty = server.build_activity_report([], now=MON)
        self.assertEqual(empty["total_messages"], 0)
        self.assertIsNone(empty["busiest_day"])
        self.assertEqual(empty["week"], [0] * 168)

    def test_daily_bars_follow_viewer_local_midnight(self):
        first = int(datetime(2026, 11, 10, 6, 30, tzinfo=timezone.utc).timestamp())  # Nov 9, 23:30 MST
        second = int(datetime(2026, 11, 10, 7, 30, tzinfo=timezone.utc).timestamp())  # Nov 10, 00:30 MST
        rows = [
            ("user:1", "alice", first, 5, False, False),
            ("user:1", "alice", second, 5, False, False),
        ]
        report = server.build_activity_report(rows, now=second + 86400, timezone_name="America/Denver")
        daily = dict(report["daily"])
        self.assertEqual(daily["2026-11-09"], 1)
        self.assertEqual(daily["2026-11-10"], 1)
        self.assertEqual(report["first_message_date"], "2026-11-09")
        self.assertEqual(report["last_message_date"], "2026-11-10")
        self.assertEqual(report["calendar_days"], 2)
        self.assertEqual(report["timezone"], "America/Denver")

    def test_daily_bars_handle_daylight_saving_transition(self):
        before = int(datetime(2026, 3, 8, 8, 59, tzinfo=timezone.utc).timestamp())  # 01:59 MST
        after = int(datetime(2026, 3, 8, 9, 1, tzinfo=timezone.utc).timestamp())   # 03:01 MDT
        rows = [
            ("user:1", "alice", before, 5, False, False),
            ("user:1", "alice", after, 5, False, False),
        ]
        report = server.build_activity_report(rows, now=after + 3600, timezone_name="America/Denver")
        daily = dict(report["daily"])
        self.assertEqual(daily["2026-03-08"], 2)
        self.assertEqual(report["calendar_days"], 1)

    def test_unknown_timezone_falls_back_to_utc(self):
        report = server.build_activity_report([], now=MON, timezone_name="Not/A_Real_Zone")
        self.assertEqual(report["timezone"], "UTC")

    def test_compute_reads_chat_database_and_online_presence(self):
        with tempfile.TemporaryDirectory() as temporary:
            db_path = Path(temporary) / "chat.sqlite3"
            with mock.patch.object(server, "CHAT_DB_PATH", db_path), mock.patch.object(server, "MIRROR", None):
                with server.chat_db() as db:
                    db.executescript("""
                        CREATE TABLE chat_users (user_id INTEGER PRIMARY KEY, username TEXT, created_at INTEGER);
                        CREATE TABLE chat_presence (user_id INTEGER PRIMARY KEY, last_seen INTEGER);
                        CREATE TABLE chat_messages (message_id INTEGER PRIMARY KEY AUTOINCREMENT, sender_name TEXT, sender_key TEXT,
                            body TEXT, reply_to INTEGER, file_id TEXT, created_at INTEGER, edited_at INTEGER DEFAULT 0,
                            chat_path TEXT DEFAULT 'chat/chat.txt');
                        CREATE TABLE chat_message_attachments (message_id INTEGER, file_id TEXT);
                    """)
                    db.execute("INSERT INTO chat_users VALUES (1,'alice',0)")
                    db.execute("INSERT INTO chat_presence VALUES (1,?)", (MON + 100,))
                    db.execute("INSERT INTO chat_messages(sender_name,sender_key,body,created_at) VALUES ('alice','user:1','hello',?)", (MON + 50,))
                    db.execute("INSERT INTO chat_messages(sender_name,sender_key,body,created_at) VALUES ('alice','user:1','pic',?)", (MON + 60,))
                    db.execute("INSERT INTO chat_message_attachments VALUES (2,'abc')")
                server.ACTIVITY_CACHE.update(at=0, report=None)
                report = server.compute_chat_activity(now=MON + 120)
                server.ACTIVITY_CACHE.update(at=0, report=None)
        self.assertEqual(report["total_messages"], 2)
        self.assertEqual(report["users"][0]["files"], 1)
        self.assertEqual(report["online_now"], ["alice"])

    def test_routes_cover_users_admins_and_old_storage_links(self):
        source = (Path(__file__).parents[1] / "filed" / "server.py").read_text(encoding="utf-8")
        self.assertIn('if parsed.path == "/api/diagnostics-activity":', source)
        self.assertIn('if parsed.path == "/admin/diagnostics-activity":', source)
        self.assertIn("self.send_activity_json(parsed)", source)
        self.assertIn('"tz=" + encodeURIComponent(timeZone)', source)
        self.assertIn("compute_chat_activity(timezone_name=timezone_name)", source)


if __name__ == "__main__":
    unittest.main()
