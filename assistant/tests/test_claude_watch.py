import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import remote_bridge
from store import Store


class FakeTG:
    def __init__(self):
        self.sent = []

    def queue(self, source, text):
        self.sent.append(text)


class ClaudeWatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Store(Path(self.tmp.name) / "t.db")
        remote_bridge.init(self.db)
        self.tg = FakeTG()

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, created):
        with self.db.connect() as c:
            c.execute("INSERT INTO remote_requests(id,source,channel,text,metadata,created,agent) VALUES('r1','s','telegram','hi','{}',?,'claude')", (created,))

    def test_alerts_once_then_recovers(self):
        now = time.time()
        self.db.set("claude_heartbeat", now)
        self.add(now - 900)                                   # waiting 15 min
        self.assertTrue(remote_bridge.claude_watch(self.db, self.tg, now))
        remote_bridge.claude_watch(self.db, self.tg, now + 60)
        self.assertEqual(len(self.tg.sent), 1)                # only one alert per outage
        with self.db.connect() as c:
            c.execute("UPDATE remote_requests SET status='completed'")
        self.assertIsNone(remote_bridge.claude_watch(self.db, self.tg, now + 120))
        self.assertIn("connected again", self.tg.sent[-1])

    def test_quiet_when_healthy(self):
        now = time.time()
        self.db.set("claude_heartbeat", now - 5)
        self.add(now - 120)                                   # just arrived
        self.assertIsNone(remote_bridge.claude_watch(self.db, self.tg, now))
        self.assertEqual(self.tg.sent, [])

    def test_dead_listener_alerts_without_messages(self):
        now = time.time()
        self.db.set("claude_heartbeat", now - 3600)
        self.assertIn("quiet", remote_bridge.claude_watch(self.db, self.tg, now))


if __name__ == "__main__":
    unittest.main()
