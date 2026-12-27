import json
from pathlib import Path
import sys
from unittest.mock import Mock
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_core as fixtures
from engine import Engine
import features
import qwen_relay
import remote_bridge


class QwenRelayTests(unittest.TestCase):
    setUp = fixtures.CoreTests.setUp
    tearDown = fixtures.CoreTests.tearDown

    def run_qwen(self, e, text, model_reply=None):
        e.command(text, "telegram:" + text, channel="telegram")
        e.model.chat = Mock(return_value=model_reply)
        request = remote_bridge.claim(e.db, "qwen")
        return request, qwen_relay.handle(self.s, e.db, e.model, request)

    def outbox(self, e):
        return [json.loads(x["payload"])["text"] for x in e.db.pending("outbox")]

    def test_qwen_answers_without_ack_or_handoff(self):
        e = Engine(self.s)
        _, handoff = self.run_qwen(e, "@anderdingus What is due this week?", {"reply": "Nothing urgent.", "handoff": "none", "reason": ""})
        self.assertIsNone(handoff)
        self.assertEqual(len(self.outbox(e)), 1)
        self.assertIn("Qwen reply", self.outbox(e)[0]);self.assertIn("Nothing urgent.", self.outbox(e)[0])
        self.assertIsNone(remote_bridge.claim(e.db))

    def test_qwen_hands_big_jobs_to_codex_and_still_replies(self):
        e = Engine(self.s)
        request, handoff = self.run_qwen(e, "@anderdingus Refactor my Roblox project", {"reply": "Passing this on.", "handoff": "codex", "reason": "code changes"})
        self.assertIn("Handed to Codex · " + handoff[:8], self.outbox(e)[0])
        codex = remote_bridge.claim(e.db)
        self.assertEqual(codex["id"], handoff);self.assertIn("Refactor my Roblox project", codex["text"])
        self.assertEqual(codex["metadata"]["from_qwen"], request["id"])

    def test_andrew_can_force_the_route_without_calling_qwen(self):
        e = Engine(self.s)
        _, handoff = self.run_qwen(e, "@anderdingus claude: plan my week")
        e.model.chat.assert_not_called()
        self.assertEqual(remote_bridge.claim(e.db, "claude")["id"], handoff)
        self.assertEqual(qwen_relay.forced("send it to codex fix the bug"), ("codex", "fix the bug"))
        self.assertEqual(qwen_relay.forced("codexes are books"), (None, "codexes are books"))

    def test_paused_target_keeps_the_request_with_qwen(self):
        e = Engine(self.s);features.set_enabled(e.db, "claude_relay", False)
        _, handoff = self.run_qwen(e, "@anderdingus Hard one", {"reply": "Tried.", "handoff": "claude", "reason": "big"})
        self.assertIsNone(handoff);self.assertIn("paused", self.outbox(e)[0])

    def test_failed_answer_is_released_for_retry(self):
        e = Engine(self.s)
        e.command("@anderdingus Hi", "telegram:9", channel="telegram")
        request = remote_bridge.claim(e.db, "qwen")
        remote_bridge.release(e.db, request["id"], request["lease"])
        self.assertEqual(remote_bridge.claim(e.db, "qwen")["id"], request["id"])
        self.assertEqual(self.outbox(e), [])

    def test_failing_request_does_not_block_the_queue(self):
        e = Engine(self.s)
        e.command("@anderdingus Bad one", "telegram:b1", channel="telegram")
        e.command("@anderdingus Good one", "telegram:b2", channel="telegram")
        bad = remote_bridge.claim(e.db, "qwen")
        self.assertEqual(bad["text"], "Bad one")
        self.assertEqual(remote_bridge.release(e.db, bad["id"], bad["lease"]), "pending")
        # The failed request goes to the back of the line, so the next one is served.
        self.assertEqual(remote_bridge.claim(e.db, "qwen")["text"], "Good one")

    def test_request_is_dropped_with_a_notice_after_max_attempts(self):
        e = Engine(self.s)
        e.command("@anderdingus Always fails", "telegram:f1", channel="telegram")
        for i in range(remote_bridge.MAX_ATTEMPTS):
            r = remote_bridge.claim(e.db, "qwen")
            status = remote_bridge.release(e.db, r["id"], r["lease"])
        self.assertEqual(status, "failed")
        self.assertIsNone(remote_bridge.claim(e.db, "qwen"))
        self.assertIn("couldn't answer", self.outbox(e)[0])

    def test_claim_left_by_a_crash_is_recovered(self):
        e = Engine(self.s)
        e.command("@anderdingus Crashed", "telegram:c1", channel="telegram")
        e.command("@anderdingus Waiting", "telegram:c2", channel="telegram")
        crashed = remote_bridge.claim(e.db, "qwen")
        self.assertIsNone(remote_bridge.claim(e.db, "qwen"))  # still within the lease window
        with e.db.connect() as c:
            c.execute("UPDATE remote_requests SET claimed=? WHERE id=?", (0, crashed["id"]))
        self.assertEqual(remote_bridge.claim(e.db, "qwen")["text"], "Waiting")

    def test_codex_claims_are_never_replayed(self):
        e = Engine(self.s)
        rid = remote_bridge.queue(e.db, "t:x", "do it", "telegram", agent="codex")
        first = remote_bridge.claim(e.db, "codex")
        with e.db.connect() as c:
            c.execute("UPDATE remote_requests SET claimed=? WHERE id=?", (0, rid))
        self.assertIsNone(remote_bridge.claim(e.db, "codex"))


if __name__ == "__main__":
    unittest.main()
