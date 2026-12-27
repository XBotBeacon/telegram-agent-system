"""Cheap local readiness check. Does not claim requests, poll Telegram, or start Codex."""
import json
from pathlib import Path
import sqlite3
from contextlib import closing


def snapshot(root):
    path = (Path(root)/'state/assistant.db').resolve()
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=20)) as c:
        # Feature switches have their own persisted keys; use their shared read logic.
        class Reader:
            def get(self,key,default=None):
                r=c.execute('SELECT value FROM kv WHERE key=?',(key,)).fetchone()
                return json.loads(r[0]) if r else default
        from features import enabled
        active=enabled(Reader(),'chat_relay')
        exists=c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='remote_requests'").fetchone()
        counts=dict(c.execute("SELECT status,count(*) FROM remote_requests GROUP BY status")) if exists else {}
    return {'enabled':active,'pending':counts.get('pending',0),'processing':counts.get('processing',0),'needs_codex':bool(active and (counts.get('pending',0) or counts.get('processing',0))),'note':'Python readiness check only; Codex must be open to handle routed requests.'}


if __name__=='__main__':
    print(json.dumps(snapshot(Path(__file__).resolve().parent)))
