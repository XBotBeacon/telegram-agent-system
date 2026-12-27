"""Parse unchanged Gmail MIME records locally and feed existing durable queues."""
import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
import tempfile

from mail_parser import parse_gmail_message
import features
import remote_bridge
import bridge


def atomic_json(path, data):
    path = Path(path)
    fd, name = tempfile.mkstemp(prefix=path.name + '.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def ingest(settings, db, data, kind):
    if data.get('account') != remote_bridge.OWNER:
        raise ValueError('Gmail account mismatch')
    if kind == 'remote':
        if not (features.enabled(db, 'chat_relay') or features.enabled(db, 'claude_relay')) or not features.enabled(db, 'email_relay'):
            return 0
    elif kind == 'mail':
        if not features.enabled(db, 'personal_mail'):
            return 0
    else:
        raise ValueError('Unknown mailbox import kind')
    records = [parse_gmail_message(m) for m in data.get('messages', [])[:200]]
    if kind == 'remote':
        return remote_bridge.import_records(db, {'account': data['account'], 'messages': records})
    snapshot = {'generated_at': datetime.now(timezone.utc).isoformat(), 'messages': records}
    atomic_json(settings.root / 'state/bridge_mail.json', snapshot)
    bridge.sync(settings, db)
    return len(records)


def main():
    from settings import Settings
    from store import Store
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('kind', choices=['remote', 'mail'])
    p.add_argument('--input', required=True)
    a = p.parse_args()
    s = Settings()
    path = Path(a.input).resolve()
    if not path.is_relative_to((s.root / 'state').resolve()):
        raise ValueError('Import file must be in assistant/state')
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    count = ingest(s, Store(s.root / 'state/assistant.db'), data, a.kind)
    print(json.dumps({'imported': count, 'parser': 'local Python MIME parser'}))


if __name__ == '__main__':
    main()
