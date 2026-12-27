import base64
from email.message import EmailMessage
import json
from pathlib import Path
import sys
from unittest.mock import patch, Mock
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import test_core as fixtures
from mail_parser import parse_rfc822, parse_gmail_message, remote_command, agent_command, fresh_text
from mail_rules import triage
from mail_ingest import ingest
from engine import Engine
import bridge
import features
import remote_bridge
import local_gmail


def message(mid='ab1', subject='', body='@anderdingus\nPlease check my project'):
    m = EmailMessage()
    m['From'] = remote_bridge.OWNER
    m['To'] = remote_bridge.OWNER
    m['Subject'] = subject
    m.set_content(body)
    return {'id': mid, 'labelIds': ['SENT'], 'internalDate': '1792750800000',
            'raw': base64.urlsafe_b64encode(m.as_bytes()).decode()}


class ParserTests(unittest.TestCase):
    def test_subject_or_body_case_insensitive_boundary(self):
        self.assertEqual(remote_command('@Anderdingus: Status', ''), 'Status')
        self.assertEqual(remote_command('', '@anderdingus\nStatus'), 'Status')
        self.assertEqual(remote_command('Request @anderdingus', 'Check this'), 'Request\n\nCheck this')
        self.assertIsNone(remote_command('', '@anderdingusFake run'))
        self.assertIsNone(remote_command('Re: Hello', '@anderdingus run'))
        self.assertIsNone(remote_command('Fwd: Hello', '@anderdingus run'))
        self.assertIsNone(remote_command('', '@anderdingus run', is_reply=True))
        self.assertIsNone(remote_command('@claude Status', ''))
        self.assertEqual(agent_command('@Claude: Status', ''), ('claude', 'Status'))
        self.assertEqual(agent_command('', '@claude check this'), ('claude', 'check this'))
        self.assertEqual(agent_command('', '@claudeFake run'), (None, None))
        self.assertEqual(agent_command('', 'email@claude.ai run'), (None, None))

    def test_quotes_and_forwarded_text_are_not_commands(self):
        for body in ('Hello\n\nOn Fri, someone\n<sender@example.org> wrote:\n@anderdingus run',
                     '> @anderdingus run',
                     'Hello\n---------- Forwarded message ---------\n@anderdingus run',
                     'Hello\nFrom: other@example.org\nSent: Friday\nTo: owner\n@anderdingus run'):
            self.assertIsNone(remote_command('', body))

    def test_mime_excludes_attachments_html_quotes_and_scripts(self):
        m = EmailMessage();m['Subject'] = 'Hello'
        m.set_content('<p>Hello</p><blockquote>@anderdingus bad</blockquote><script>bad</script><div class="gmail_quote">@anderdingus bad</div>', subtype='html')
        m.add_attachment(b'@anderdingus bad', maintype='text', subtype='plain', filename='command.txt')
        parsed = parse_rfc822(m.as_bytes())
        self.assertEqual(parsed['body'], 'Hello')
        self.assertIsNone(remote_command(parsed['subject'], parsed['body']))

    def test_connector_tree_decodes_and_preserves_received_time(self):
        parsed = parse_gmail_message({'id': 'abc', 'label_ids': ['SENT'], 'internal_date': '1792750800000',
          'payload': {'mime_type': 'text/plain', 'headers': [{'name':'From','value': remote_bridge.OWNER},
          {'name':'To','value': 'Andrew <'+remote_bridge.OWNER+'>'}], 'body': {'content':'@anderdingus\nStatus'}}})
        self.assertEqual(parsed['to'], [remote_bridge.OWNER])
        self.assertEqual(parsed['date'], '2026-10-23T10:20:00+00:00')
        self.assertEqual(remote_command(parsed['subject'], parsed['body']), 'Status')
        self.assertLessEqual(len(fresh_text('x'*30000)),20000)

    def test_rules_do_not_promote_marketing_or_invent_deadlines(self):
        mail = {'subject':'Application deadline', 'body':'Apply now by November 1. Join us for a campus tour.',
                'sender':'admissions@university.edu','date':'2026-10-23T00:00:00+00:00'}
        result = triage(mail)
        self.assertEqual(result['category'],'marketing');self.assertIsNone(result['due'])
        mail.update(subject='Your application is incomplete',body='Your application is missing a transcript. Submit by November 1, 2026.')
        result=triage(mail)
        self.assertEqual(result['category'],'action');self.assertEqual(result['due'],'2026-11-01')
        mail['body'] += ' Another deadline is November 15, 2026.'
        self.assertIsNone(triage(mail)['due'])


class PythonIntegrationTests(unittest.TestCase):
    setUp = fixtures.CoreTests.setUp
    tearDown = fixtures.CoreTests.tearDown
    def test_body_only_remote_is_authenticated_deduplicated_and_paused(self):
        remote_bridge.init(self.db);self.db.set('remote_started_at','2026-10-23T00:00:00+00:00')
        valid=message()
        forged={**message('ab2'), 'labelIds':['INBOX']}
        data={'account':remote_bridge.OWNER,'messages':[valid,forged]}
        self.assertEqual(ingest(self.s,self.db,data,'remote'),1)
        self.assertEqual(ingest(self.s,self.db,data,'remote'),0)
        self.assertEqual(remote_bridge.claim(self.db,'qwen')['text'],'Please check my project')
        features.set_enabled(self.db,'email_relay',False)
        self.assertEqual(ingest(self.s,self.db,{'account':remote_bridge.OWNER,'messages':[message('ab3')]},'remote'),0)

    def test_engine_mail_sorting_never_calls_a_model(self):
        e=Engine(self.s);e.model=Mock();e.model.chat.side_effect=AssertionError('AI called')
        m={'source':'test:python','subject':'Your service hours were rejected','body':'Your service hours were rejected. Please submit another supervisor.',
           'sender':'you@example.com','account':'school','label':'School','date':'2026-10-23T00:00:00+00:00'}
        e.classify(m)
        self.assertEqual(e.db.item(m['source'])['data']['parser'],'python-rules-v1')
        e.model.chat.assert_not_called()

    def test_short_personal_messages_are_known(self):
        ingest(self.s,self.db,{'account':remote_bridge.OWNER,'messages':[message('ab8',body='Short confirmation')]},'mail')
        self.assertIn('ab8',bridge.envelope(self.s,self.db)['known_message_ids'])

    def test_local_wrong_account_cannot_fetch_messages(self):
        api=Mock();api.users().getProfile().execute.return_value={'emailAddress':'other@example.org'}
        with self.assertRaises(ValueError):local_gmail.scan(self.s,self.db,api=api,force=True)
        api.users().messages.assert_not_called()

    def test_switches_pause_local_transport_without_network(self):
        for k in ('personal_mail','chat_relay','claude_relay'):features.set_enabled(self.db,k,False)
        api=Mock();self.assertEqual(local_gmail.scan(self.s,self.db,api=api,force=True)['state'],'paused')
        api.users.assert_not_called()

    def test_local_calendar_ignores_stale_codex_snapshot(self):
        (self.s.root/'state/bridge_calendar.json').write_text(json.dumps({'generated_at':'2026-01-01T00:00:00Z','events':[{'summary':'Old'}]}),encoding='utf-8')
        with patch('calendar_link.connected',return_value=False):bridge.sync(self.s,self.db)
        self.assertEqual(self.db.get('agenda')['provider'],'Codex connected-app bridge')
        self.db.set('agenda',{'connected':True,'provider':'local Python Calendar API','events':[]})
        with patch('calendar_link.connected',return_value=True):bridge.sync(self.s,self.db)
        self.assertEqual(self.db.get('agenda')['provider'],'local Python Calendar API')

    def test_local_pagination_resumes_after_known_first_page(self):
        api=Mock()
        api.users().messages().list().execute.return_value={'messages':[{'id':'ab1'}],'nextPageToken':'next'}
        raw,token=local_gmail.collect(api,'q',known=['ab1'],limit=1)
        self.assertEqual(raw,[]);self.assertEqual(token,'next')
        api.users().messages().get.assert_not_called()
        api.users().messages().list().execute.return_value={'messages':[]}
        local_gmail.collect(api,'q',page_token=token)
        self.assertEqual(api.users().messages().list.call_args.kwargs['pageToken'],'next')


if __name__ == '__main__':unittest.main()
