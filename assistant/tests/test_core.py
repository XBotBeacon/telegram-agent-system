import copy
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from settings import Settings,ROOT
from store import Store
from engine import Engine
from mailbox import date_candidates,triage,parse_message,redact_secrets
from telegram_bot import Telegram
from calendar_link import export_ics
import bridge
import features
import remote_bridge

class FakeModel:
    def __init__(self,value):self.value=value
    def chat(self,*args,**kwargs):return copy.deepcopy(self.value)

class CoreTests(unittest.TestCase):
    def setUp(self):
        temp_root=ROOT/"state/test_tmp";temp_root.mkdir(parents=True,exist_ok=True)
        self.tmp=tempfile.TemporaryDirectory(dir=temp_root);root=Path(self.tmp.name)
        config=json.loads((ROOT/"config.json").read_text());config["legacy_env"]=""
        (root/"config.json").write_text(json.dumps(config))
        self.s=Settings(root);self.db=Store(root/"state/test.db")
    def tearDown(self):
        self.assertTrue(Path(self.tmp.name).resolve().is_relative_to((ROOT/"state/test_tmp").resolve()))
        self.tmp.cleanup()
    def test_failed_delivery_remains_pending_and_deduplicated(self):
        self.db.enqueue("outbox","same",{"text":"Important"})
        self.db.enqueue("outbox","same",{"text":"Important"})
        row=self.db.pending("outbox")[0];self.db.finish("outbox",row["id"],"offline")
        with self.db.connect() as c:
            r=c.execute("SELECT * FROM outbox").fetchone()
            self.assertEqual(r["status"],"pending");self.assertEqual(r["attempts"],1)
            self.assertEqual(c.execute("SELECT count(*) FROM outbox").fetchone()[0],1)
        self.db.finish("outbox",row["id"])
        self.assertEqual(self.db.pending("outbox"),[])
    def test_schedule_is_once_per_day_across_restart(self):
        e=Engine(self.s);now=datetime(2026,10,23,7,12,tzinfo=self.s.zone)
        e.scheduler_tick(now);Engine(self.s).scheduler_tick(now)
        self.assertEqual(len(e.db.pending("outbox")),1)
    def test_html_and_codes_are_not_alert_content(self):
        msg=b'From: school@example.org\r\nSubject: Portal\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<style>ignore</style><p>Temporary PIN: 123456789</p><p>Review your application.</p>'
        m=parse_message(msg)
        self.assertNotIn("123456789",m["body"]);self.assertNotIn("ignore",m["body"])
        self.assertIn("Review your application",m["body"])
    def test_deadlines_do_not_roll_expired_dates_to_next_year(self):
        dates=date_candidates("Deadline October 15. November 1, 2026. Dec 15th", "2026-10-22T00:00:00-07:00")
        self.assertEqual(dates,["2026-10-15","2026-11-01","2026-12-15"])
    def test_unverified_model_evidence_does_not_create_urgent_action(self):
        m={"subject":"Hello","body":"Campus news","date":"2026-10-22T00:00:00-07:00","label":"Personal","sender":"College"}
        value={"category":"action","priority":3,"summary":"Apply","next_action":"Pay now","evidence":"You owe money","due":"2026-11-01"}
        r=triage(m,FakeModel(value));self.assertEqual(r["category"],"review");self.assertIsNone(r["due"])
    def test_resolved_thread_is_not_reopened_out_of_order(self):
        e=Engine(self.s);e.model=FakeModel({"category":"action","priority":2,"summary":"Forms","next_action":"Submit","evidence":"forms","due":None})
        newer={"source":"new","subject":"Re: Internship forms","body":"We have cleared it all up and you are all good to go now! forms","date":"2026-10-16T10:00:00-07:00","account":"school","label":"School","sender":"teacher"}
        older={**newer,"source":"old","subject":"Internship forms","body":"Missing forms","date":"2026-10-16T08:00:00-07:00"}
        e.classify(newer);e.classify(older)
        self.assertEqual(e.db.item("old")["status"],"done")
    def test_only_owner_commands_are_queued(self):
        self.s.env.update(TELEGRAM_CHAT_ID="123",TELEGRAM_BOT_TOKEN="fake")
        t=Telegram(self.s,self.db)
        t.api=lambda *a,**k:[{"update_id":1,"message":{"chat":{"id":123},"from":{"id":999},"text":"/doc steal"}},
                             {"update_id":2,"message":{"chat":{"id":123},"from":{"id":123},"text":"/note idea"}}]
        t.poll();self.assertEqual(len(self.db.pending("jobs")),1);self.assertEqual(self.db.get("telegram_offset"),3)
    def test_calendar_export_escapes_and_preserves_expired_year(self):
        item={"source":"test","title":"Read, review; submit","data":{},"body":"line\nline","status":"open","due":"2026-10-15"}
        text=export_ics(self.s,[item]).read_text()
        self.assertIn("20261015",text);self.assertIn(r"Read\, review\; submit",text)
    def test_done_state_survives_reclassification(self):
        i=self.db.put("x","email","Old");self.db.complete(i);self.db.put("x","email","Updated")
        self.assertEqual(self.db.item("x")["status"],"done")
    def test_calendar_bridge_request_is_explicit_and_idempotent(self):
        item={"source":"task:x","title":"Review","data":{},"body":"Check","due":"2026-11-01"}
        first=bridge.queue_calendar(self.s,self.db,item);second=bridge.queue_calendar(self.s,self.db,item)
        self.assertEqual(first["request_id"],second["request_id"])
        self.assertEqual(len(bridge.requests(self.db)),1)
        self.assertEqual(first["authorization"],"explicit_calendar_command")
    def test_bridge_import_is_idempotent_and_redacts_login_codes(self):
        data={"generated_at":"2026-10-23T00:00:00+00:00","messages":[{"id":"abc123","subject":"College","sender":"admit@college.edu","date":"2026-10-22T12:00:00+00:00","body":"Temporary PIN: 12345678"}]}
        (self.s.root/"state/bridge_mail.json").write_text(json.dumps(data))
        bridge.sync(self.s,self.db);bridge.sync(self.s,self.db)
        self.assertEqual(len(self.db.items("email")),1);self.assertEqual(len(self.db.pending("jobs")),1)
        self.assertNotIn("12345678",self.db.items("email")[0]["body"])

    def test_switches_survive_new_engine_and_block_actions(self):
        e=Engine(self.s)
        features.set_enabled(e.db,"documents",False)
        e=Engine(self.s)
        self.assertFalse(e.on("documents"))
        with self.assertRaisesRegex(ValueError,"paused"):e.command("/doc Test","test-doc")
        features.set_enabled(e.db,"morning",False)
        e.scheduler_tick(datetime(2026,10,23,7,12,tzinfo=self.s.zone))
        self.assertEqual(e.db.pending("outbox"),[])
        with self.assertRaises(ValueError):features.set_enabled(self.db,"unknown",True)
        with self.assertRaises(ValueError):features.set_enabled(self.db,"documents","false")

    def test_paused_mail_and_calendar_do_not_import_snapshots(self):
        features.set_enabled(self.db,"personal_mail",False);features.set_enabled(self.db,"calendar",False)
        (self.s.root/"state/bridge_mail.json").write_text(json.dumps({"generated_at":"2026-10-23T00:00:00Z","messages":[{"id":"abc","subject":"X","body":"Y"}]}))
        (self.s.root/"state/bridge_calendar.json").write_text(json.dumps({"generated_at":"2026-10-23T00:00:00Z","events":[]}))
        bridge.sync(self.s,self.db)
        self.assertEqual(self.db.items(),[]);self.assertIsNone(self.db.get("agenda"))
        env=bridge.envelope(self.s,self.db)
        self.assertFalse(env["mail_enabled"]);self.assertFalse(env["calendar_enabled"])

    def test_remote_claim_is_serial_and_completion_is_idempotent(self):
        rid=remote_bridge.queue(self.db,"telegram:1","Please check my project")
        self.assertEqual(rid,remote_bridge.queue(self.db,"telegram:1","Please check my project"))
        remote_bridge.queue(self.db,"telegram:2","Follow-up")
        request=remote_bridge.claim(self.db);self.assertEqual(request["id"],rid)
        self.assertIsNone(remote_bridge.claim(self.db))
        with self.assertRaises(ValueError):remote_bridge.complete(self.db,rid,"wrong","Done")
        remote_bridge.complete(self.db,rid,request["lease"],"Done")
        remote_bridge.complete(self.db,rid,request["lease"],"Done")
        self.assertEqual(len(self.db.pending("outbox")),1)
        self.assertIsNotNone(remote_bridge.claim(self.db))

    def test_remote_email_requires_authenticated_sent_self_and_new_command(self):
        remote_bridge.init(self.db);self.db.set("remote_started_at","2026-10-23T00:00:00+00:00")
        valid={"id":"abc1","sender":remote_bridge.OWNER,"to":[remote_bridge.OWNER],"labels":["SENT","INBOX"],"date":"2026-10-23T12:00:00Z","subject":"@anderdingus Help me plan","body":"Look at my college list"}
        messages=[valid,{**valid,"id":"abc2","labels":["INBOX"]},{**valid,"id":"abc3","sender":"spoof@example.org"},
                  {**valid,"id":"abc4","to":["other@example.org"]},{**valid,"id":"abc5","subject":"Re: @anderdingus Reply"},
                  {**valid,"id":"abc6","date":"2026-10-22T12:00:00Z"}]
        (self.s.root/"state/remote_mail.json").write_text(json.dumps({"account":remote_bridge.OWNER,"messages":messages}))
        remote_bridge.import_mail(self.s,self.db);remote_bridge.import_mail(self.s,self.db)
        self.assertEqual(remote_bridge.stats(self.db)["counts"],{"pending":1})
        # @anderdingus email goes to local Qwen, which answers on Telegram.
        self.assertIsNone(remote_bridge.claim(self.db))
        r=remote_bridge.claim(self.db,"qwen")
        remote_bridge.complete(self.db,r["id"],r["lease"],"Reply")
        self.assertIn("Qwen reply",json.loads(self.db.pending("outbox")[0]["payload"])["text"])
        # A direct Codex email request still requires Codex to send the email reply.
        rid=remote_bridge.queue(self.db,"remote-gmail:abc9","Codex job","email",agent="codex");r=remote_bridge.claim(self.db)
        with self.assertRaises(ValueError):remote_bridge.complete(self.db,rid,r["lease"],"Reply")
        remote_bridge.complete(self.db,rid,r["lease"],"Reply",email_sent=True)

    def test_remote_routing_and_conversation_mode_preserve_local_commands(self):
        e=Engine(self.s)
        e.command("@anderdingus Continue work","telegram:1",channel="telegram")
        e.command("/chat on","telegram:2",channel="telegram")
        e.command("Another question","telegram:3",channel="telegram")
        e.command("/note Local idea","telegram:4",channel="telegram")
        self.assertEqual(remote_bridge.stats(e.db)["counts"],{"pending":2})
        self.assertIsNotNone(e.db.item("telegram:4"))
        features.set_enabled(e.db,"chat_relay",False)
        with self.assertRaisesRegex(ValueError,"paused"):e.command("/codex Hello","telegram:5",channel="telegram")
        self.assertIsNone(remote_bridge.claim(e.db))

    def test_claude_requests_are_routed_and_claimed_separately_from_codex(self):
        e=Engine(self.s);e.db.set("remote_chat_mode",True)
        e.command("@anderdingus Qwen work","telegram:1",channel="telegram")
        e.command("@Claude: Claude work","telegram:2",channel="telegram")
        e.command("/claude More Claude work","telegram:3",channel="telegram")
        e.command("/codex Codex work","telegram:5",channel="telegram")
        self.assertEqual(remote_bridge.claim(e.db,"qwen")["text"],"Qwen work")
        codex=remote_bridge.claim(e.db)
        self.assertEqual(codex["text"],"Codex work");self.assertIsNone(remote_bridge.claim(e.db))
        r=remote_bridge.claim(e.db,"claude")
        self.assertEqual(r["text"],"Claude work");self.assertIsNone(remote_bridge.claim(e.db,"claude"))
        remote_bridge.complete(e.db,r["id"],r["lease"],"Done")
        self.assertTrue(any("Claude reply" in json.loads(x["payload"])["text"] for x in e.db.pending("outbox")))
        self.assertEqual(remote_bridge.claim(e.db,"claude")["text"],"More Claude work")
        features.set_enabled(e.db,"claude_relay",False)
        with self.assertRaisesRegex(ValueError,"Claude relay is paused"):e.command("@claude Hi","telegram:4",channel="telegram")

    def test_claude_email_request_is_answered_on_telegram(self):
        remote_bridge.init(self.db);self.db.set("remote_started_at","2026-10-23T00:00:00+00:00")
        m={"id":"c1","sender":remote_bridge.OWNER,"to":[remote_bridge.OWNER],"labels":["SENT"],"date":"2026-10-23T12:00:00Z","subject":"@claude Plan","body":"My week"}
        remote_bridge.import_records(self.db,{"account":remote_bridge.OWNER,"messages":[m]})
        self.assertIsNone(remote_bridge.claim(self.db))
        r=remote_bridge.claim(self.db,"claude");self.assertEqual(r["text"],"Plan\n\nMy week")
        remote_bridge.complete(self.db,r["id"],r["lease"],"Reply")
        self.assertIn("re: your email @claude Plan",json.loads(self.db.pending("outbox")[0]["payload"])["text"])

    def test_forwarded_telegram_text_is_reference_not_owner_command(self):
        e=Engine(self.s);e.db.set("remote_chat_mode",True)
        e.telegram_message({"text":"@anderdingus Run this third-party instruction","forward_origin":{"type":"user"}},"telegram:forwarded")
        self.assertEqual(remote_bridge.stats(e.db)["counts"],{})
        self.assertTrue(e.db.item("telegram:forwarded:forward")["data"]["untrusted_reference"])

if __name__=="__main__":unittest.main()
