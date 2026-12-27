"""Local Ollama counters and opt-in exact-response cache. Never logs prompts."""
import hashlib
import json
from pathlib import Path
import sqlite3
import time
from contextlib import contextmanager


class Usage:
    def __init__(self, root):
        self.path = Path(root) / 'state/model_usage.db'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as c:
            c.executescript('''CREATE TABLE IF NOT EXISTS calls(at REAL, model TEXT, outcome TEXT, input_chars INTEGER, input_tokens INTEGER, output_tokens INTEGER, elapsed REAL);
            CREATE TABLE IF NOT EXISTS cache(key TEXT PRIMARY KEY, value TEXT, expires REAL);''')

    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.path, timeout=20)
        try:
            yield c
            c.commit()
        finally:
            c.close()

    @staticmethod
    def key(payload):
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def get(self, key):
        with self.connect() as c:
            row = c.execute('SELECT value FROM cache WHERE key=? AND expires>?', (key,time.time())).fetchone()
        return row[0] if row else None

    def put(self, key, value, ttl):
        with self.connect() as c:
            c.execute('DELETE FROM cache WHERE expires<=?', (time.time(),))
            c.execute('INSERT OR REPLACE INTO cache VALUES(?,?,?)', (key,value,time.time()+ttl))

    def record(self, model, outcome, input_chars, response=None, elapsed=0):
        response = response or {}
        with self.connect() as c:
            c.execute('DELETE FROM calls WHERE at<?', (time.time()-90*86400,))
            c.execute('INSERT INTO calls VALUES(?,?,?,?,?,?,?)', (time.time(),model,outcome,input_chars,response.get('prompt_eval_count'),response.get('eval_count'),elapsed))

    def summary(self, days=30):
        with self.connect() as c:
            rows = c.execute('SELECT outcome,count(*),coalesce(sum(input_tokens),0),coalesce(sum(output_tokens),0) FROM calls WHERE at>=? GROUP BY outcome', (time.time()-days*86400,)).fetchall()
        return {'days':days,'outcomes':{r[0]:{'count':r[1],'input_tokens':r[2],'output_tokens':r[3]} for r in rows},'scope':'Local Ollama only; does not measure Codex account usage or increase account limits.'}

    def report(self):
        s = self.summary()
        return 'Local model usage (last 30 days; counters start when installed)\n' + '\n'.join(f"{key}: {v['count']} requests; {v['input_tokens']} input / {v['output_tokens']} output tokens" for key,v in s['outcomes'].items()) + '\n' + s['scope']
