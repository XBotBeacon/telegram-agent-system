"""Direct, read-only Gmail transport. Google auth stays on this PC; no AI parsing."""
from datetime import datetime, timezone
import argparse
import json
import os
from pathlib import Path
import time

from features import enabled, record
from mail_ingest import atomic_json, ingest
from mail_parser import parse_gmail_message
import remote_bridge
import bridge

SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']
# Calendar shares the one browser consent; calendar_link reads its own token copy.
CALENDAR_SCOPES = ['https://www.googleapis.com/auth/calendar.events']


def auth_folder(settings):
    # Keep new Google credentials outside the OneDrive project by default.
    return Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData/Local'))) / 'AndrewAssistant'


def readiness(settings):
    folder = auth_folder(settings)
    return {'client_present': (folder / 'google_client.json').is_file(),
            'token_present': (folder / 'gmail_token.json').is_file(),
            'calendar_token_present': (folder / 'calendar_token.json').is_file(),
            'client_file': str(folder / 'google_client.json'),
            'transport': 'local Python Gmail API', 'scope': 'read-only'}


def service(settings):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    token = auth_folder(settings) / 'gmail_token.json'
    if not token.is_file():
        return None
    credentials = Credentials.from_authorized_user_file(str(token), SCOPES)
    if not credentials.has_scopes(SCOPES):
        raise RuntimeError('Local Gmail authorization needs read-only access')
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
        atomic_json(token, json.loads(credentials.to_json()))
    return build('gmail', 'v1', credentials=credentials, cache_discovery=False)


def verify_account(api):
    address = api.users().getProfile(userId='me').execute()['emailAddress'].casefold()
    if address != remote_bridge.OWNER:
        raise ValueError('Connected Gmail is not Andrew\'s configured personal account')
    return address


def authorize(settings):
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    folder = auth_folder(settings)
    client = folder / 'google_client.json'
    if not client.is_file():
        raise RuntimeError('Save your Google Desktop OAuth client as ' + str(client))
    flow = InstalledAppFlow.from_client_secrets_file(str(client), SCOPES + CALENDAR_SCOPES)
    # Explicit CLI action only. Never open an auth window from the background worker.
    credentials = flow.run_local_server(host='localhost', port=0, access_type='offline', prompt='consent',
                                        authorization_prompt_message='Complete Google sign-in in your browser.', timeout_seconds=180)
    verify_account(build('gmail', 'v1', credentials=credentials, cache_discovery=False))
    folder.mkdir(parents=True, exist_ok=True)
    atomic_json(folder / 'gmail_token.json', json.loads(credentials.to_json()))
    # Google may let the user untick Calendar on the consent screen.
    if credentials.has_scopes(CALENDAR_SCOPES):
        atomic_json(folder / 'calendar_token.json', json.loads(credentials.to_json()))
        return True
    return False


def collect(api, query, known=(), limit=100, labels=None, page_token=None):
    known = set(known)
    result = []
    token = page_token
    visited = set()
    count = 0
    while count < limit:
        args = {'userId': 'me', 'q': query, 'maxResults': min(100, limit - count)}
        if token:
            args['pageToken'] = token
        if labels:
            args['labelIds'] = labels
        page = api.users().messages().list(**args).execute()
        for item in page.get('messages', []):
            count += 1
            if item['id'] in known:
                continue
            message = api.users().messages().get(userId='me', id=item['id'], format='full').execute()
            result.append(message)
            known.add(item['id'])
        token = page.get('nextPageToken')
        if not token:
            break
        if token in visited:
            raise RuntimeError('Repeated Gmail pagination token')
        visited.add(token)
    return result, token


def scan(settings, db, api=None, force=False):
    personal = enabled(db, 'personal_mail')
    remote = (enabled(db, 'chat_relay') or enabled(db, 'claude_relay')) and enabled(db, 'email_relay')
    if not (personal or remote):
        return {'state': 'paused'}
    if not force and time.time() - db.get('local_gmail_attempt', 0) < 120:
        return db.get('local_gmail', {})
    db.set('local_gmail_attempt', time.time())
    api = api or service(settings)
    if api is None:
        state = {'state': 'setup required', 'at': time.time(), **readiness(settings)}
        db.set('local_gmail', state)
        return state
    verify_account(api)
    remote_count = mail_count = 0
    # Personal-mail and relay switches are independent.
    if remote:
        env = remote_bridge.envelope(db)
        # Advance a time cursor only after a complete successful page set. Overlap
        # by five minutes for late indexing; stable message IDs prevent replay.
        cursor = db.get('local_gmail_remote_cursor', int(datetime.fromisoformat(db.get('remote_started_at')).timestamp()))
        page = db.get('local_gmail_remote_page', {})
        query = page.get('query') or f'in:sent from:{remote_bridge.OWNER} to:{remote_bridge.OWNER} after:{max(0, cursor - 300)}'
        known = env['known_email_ids'] + db.get('local_gmail_remote_seen', [])
        raw, more = collect(api, query, known, limit=100, labels=['SENT'], page_token=page.get('token'))
        remote_count = ingest(settings, db, {'account': remote_bridge.OWNER, 'messages': raw}, 'remote')
        dates = [int(int(m.get('internalDate', '0')) / 1000) for m in raw]
        high = max([cursor, page.get('high', cursor)] + dates)
        db.set('local_gmail_remote_page', {'query': query, 'token': more, 'high': high} if more else {})
        if not more:
            db.set('local_gmail_remote_cursor', high)
        db.set('local_gmail_remote_seen', (db.get('local_gmail_remote_seen', []) + [m['id'] for m in raw])[-5000:])
    if personal:
        env = bridge.envelope(settings, db)
        page = db.get('local_gmail_personal_page', {})
        query = page.get('query') or env['mail_query']
        raw, more = collect(api, query, env['known_message_ids'], limit=200, page_token=page.get('token'))
        mail_count = ingest(settings, db, {'account': remote_bridge.OWNER, 'messages': raw}, 'mail')
        db.set('local_gmail_personal_page', {'query': query, 'token': more} if more else {})
    state = {'state': 'connected', 'at': time.time(), 'account': remote_bridge.OWNER,
             'transport': 'local Python Gmail API', 'remote_imported': remote_count, 'mail_imported': mail_count}
    db.set('local_gmail', state)
    if personal:
        db.set('account:' + remote_bridge.OWNER, {'ok': True, 'at': time.time(), 'provider': state['transport']})
        record(db, 'personal_mail', 'listening')
    if remote:
        record(db, 'email_relay', 'listening')
    return state


def main():
    from settings import Settings
    from store import Store
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['status', 'connect', 'scan'])
    a = p.parse_args()
    s = Settings()
    try:
        if a.action == 'status':
            print(json.dumps(readiness(s)))
        elif a.action == 'connect':
            calendar = authorize(s)
            print('Personal Gmail connected locally with read-only access.')
            print('Google Calendar connected locally.' if calendar else
                  'Google Calendar was not granted; run this again and allow Calendar to drop the Codex fallback.')
        else:
            print(json.dumps(scan(s, Store(s.root / 'state/assistant.db'), force=True)))
    except Exception as exc:
        # Google exceptions may embed request/auth details. Keep terminal output bounded.
        print(json.dumps({'state': 'needs attention', 'error': type(exc).__name__,
                          'action': 'Check the local Gmail connection. No credentials were printed.'}))
        raise SystemExit(1)


if __name__ == '__main__':
    main()
