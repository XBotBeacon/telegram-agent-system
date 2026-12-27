import io
import json
from datetime import date
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from capture_rules import classify
from context_pack import select
from local_search import search, packet
from log_digest import digest
from model import Model
from model_usage import Usage
from store import Store
from task_tools import complete_ids, checklist
from relay_status import snapshot


class ToolsTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        (self.root/'state').mkdir()
        self.db=Store(self.root/'state/assistant.db')

    def tearDown(self):
        self.tmp.cleanup()

    def test_capture_does_not_infer_tasks_from_ideas_or_dates(self):
        today=date(2026,12,31)
        self.assertEqual(classify('Remind me tomorrow to review aid',today)['due'],'2027-01-01')
        self.assertEqual(classify('Remind me in 2 days to review aid',today)['title'],'review aid')
        for text in ['Maybe review aid tomorrow','Remember to review aid next week','Remind me tomorrow at noon to review','Remind me 2026-02-30 to review','Remind me tomorrow or 2027-01-02 to review']:
            self.assertEqual(classify(text,today)['intent'],'note',text)

    def test_context_finds_relevant_tail_and_preserves_source_label(self):
        source='[Page 1] '+('irrelevant text '*1600)+'\n[Page 2] '+('filler '*300)+'UNLV scholarship evidence at end.'
        r=select(source,'UNLV scholarship',1800)
        self.assertLessEqual(len(r['text']),1800)
        self.assertIn('UNLV scholarship evidence',r['text'])
        self.assertIn('[Page 2]',r['text'])
        self.assertTrue(r['omitted'])
        self.assertIn('UNLV scholarship evidence',select(source,'UNLV scholarship',1100)['text'])
        self.assertEqual(select('short source','x')['text'],'short source')

    def test_search_excludes_completed_and_redacts_and_never_writes(self):
        i=self.db.put('a','email','UNLV award','UNLV award review. Temporary PIN: 12345678',{'url':'https://example.org/original'},'action',2)
        j=self.db.put('b','task','UNLV old','Old',priority=3)
        self.db.complete(j)
        rows=search(self.db.path,'UNLV')
        self.assertEqual([r['id'] for r in rows],[i])
        self.assertNotIn('12345678',json.dumps(rows))
        self.assertEqual(len(search(self.db.path,'UNLV',include_done=True)),2)
        self.assertIn(f'#{i}',packet(self.db.path,'UNLV'))
        self.assertEqual(self.db.by_id(i)['status'],'open')

    def test_batch_complete_is_atomic_for_unknown_ids(self):
        i=self.db.put('a','task','One')
        with self.assertRaises(ValueError):complete_ids(self.db,f'{i} 999999')
        self.assertEqual(self.db.by_id(i)['status'],'open')
        self.assertEqual(complete_ids(self.db,f'{i}, {i}'),[i])
        self.assertEqual(checklist(self.db),'No open follow-ups.')

    def test_default_studio_report_never_calls_model(self):
        import roblox_link
        async def capture(*args):return {'state':'Edit','console':'Error: failed\nError: failed\nhello'}
        with patch.object(roblox_link,'call',capture):
            data,text=roblox_link.report(None,None)
        self.assertIn('2x: Error: failed',text)
        self.assertIn('no gameplay pass/fail',text)

    def settings(self):
        class Config(dict):pass
        s=Config(model='test-model',ollama_url='http://127.0.0.1:11434');s.root=self.root
        return s

    def test_exact_cache_avoids_network_and_model_change_invalidates(self):
        s=self.settings();m=Model(s)
        def response(*args,**kwargs):return io.BytesIO(json.dumps({'message':{'content':'draft'},'prompt_eval_count':8,'eval_count':3}).encode())
        with patch('model.urlopen',side_effect=response) as network:
            self.assertEqual(m.chat('sys','private request',cache_ttl=60),'draft')
            self.assertEqual(Model(s).chat('sys','private request',cache_ttl=60),'draft')
            s['model']='changed'
            m.chat('sys','private request',cache_ttl=60)
            self.assertEqual(network.call_count,2)
        usage=m.usage.summary()['outcomes']
        self.assertEqual(usage['cache_hit']['count'],1)
        self.assertEqual(usage['generated']['input_tokens'],16)
        with m.usage.connect() as c:
            values=c.execute('SELECT * FROM calls').fetchall()
        self.assertNotIn('private request',str(values))

    def test_invalid_schema_is_not_cached_and_expiry_works(self):
        m=Model(self.settings())
        schema={'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok']}
        with patch('model.urlopen',return_value=io.BytesIO(b'{"message":{"content":"{}"}}')):
            with self.assertRaises(Exception):m.chat('s','u',schema,cache_ttl=60)
        with m.usage.connect() as c:self.assertEqual(c.execute('SELECT count(*) FROM cache').fetchone()[0],0)
        m.usage.put('expired','x',-1)
        self.assertIsNone(m.usage.get('expired'))

    def test_plain_capture_and_find_work_without_model(self):
        from engine import Engine
        # Core fixtures use real Settings; this lightweight engine needs only its command dependencies.
        from types import SimpleNamespace
        from zoneinfo import ZoneInfo
        e=Engine.__new__(Engine);e.s=SimpleNamespace(root=self.root,zone=ZoneInfo('America/Los_Angeles'))
        e.db=self.db;e.model=None
        class Sink:
            def queue(self,*args):pass
        e.tg=Sink()
        e.command('An idea for my science project','capture')
        self.assertIn('science project',e.command('/find science','search'))
        self.assertEqual(self.db.item('capture')['kind'],'note')

    def test_readiness_does_not_claim_or_open_secrets(self):
        import remote_bridge, features
        remote_bridge.queue(self.db,'test','Please help')
        self.assertTrue(snapshot(self.root)['needs_codex'])
        self.assertEqual(remote_bridge.stats(self.db)['counts'],{'pending':1})
        features.set_enabled(self.db,'chat_relay',False)
        self.assertFalse(snapshot(self.root)['needs_codex'])

    def test_remote_scan_remembers_rejected_ids_only_after_valid_account(self):
        import remote_bridge
        remote_bridge.init(self.db)
        rejected={'id':'abc123','labels':['SENT'],'sender':remote_bridge.OWNER,'to':[remote_bridge.OWNER],'subject':'Re: @anderdingus old reply','body':'quoted reference','date':'2026-10-24T00:00:00Z','is_reply':True}
        with self.assertRaises(ValueError):remote_bridge.import_records(self.db,{'account':'wrong@example.org','messages':[rejected]})
        self.assertIsNone(self.db.get('remote_email_checked'))
        self.assertIsNone(self.db.get('remote_email_seen_ids'))
        self.assertEqual(remote_bridge.import_records(self.db,{'account':remote_bridge.OWNER,'messages':[rejected]}),0)
        self.assertIn('abc123',remote_bridge.envelope(self.db)['known_email_ids'])
        self.assertEqual(remote_bridge.stats(self.db)['counts'],{})


if __name__=='__main__':unittest.main()
