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


if __name__ == "__main__":
    unittest.main()
