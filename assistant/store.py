"""Durable work and notification queues; successful delivery is recorded separately."""
import json
import sqlite3
import time
from contextlib import contextmanager

class Store:
    def __init__(self, path):
        self.path = str(path)
        with self.connect() as c:
            c.executescript('''
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY,value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY, source TEXT UNIQUE NOT NULL,
              kind TEXT NOT NULL,title TEXT NOT NULL,body TEXT NOT NULL DEFAULT '',data TEXT NOT NULL DEFAULT '{}',
              category TEXT NOT NULL DEFAULT 'review',priority INTEGER NOT NULL DEFAULT 0,
              status TEXT NOT NULL DEFAULT 'open',due TEXT,created REAL NOT NULL,updated REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY,source TEXT UNIQUE NOT NULL,
              kind TEXT NOT NULL,payload TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',attempts INTEGER NOT NULL DEFAULT 0,
              next_try REAL NOT NULL DEFAULT 0,error TEXT,created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY,source TEXT UNIQUE NOT NULL,
              payload TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',attempts INTEGER NOT NULL DEFAULT 0,
              next_try REAL NOT NULL DEFAULT 0,error TEXT,created REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY,at REAL NOT NULL,component TEXT NOT NULL,message TEXT NOT NULL);
            ''')

    @contextmanager
    def connect(self):
        c = sqlite3.connect(self.path, timeout=20)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    def get(self, key, default=None):
        with self.connect() as c:
            row = c.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
            return json.loads(row[0]) if row else default

    def set(self, key, value):
        with self.connect() as c:
            c.execute("INSERT INTO kv VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))

    def log(self, component, message):
        with self.connect() as c:
            c.execute("INSERT INTO logs(at,component,message) VALUES(?,?,?)", (time.time(), component, str(message)[:1000]))

    def item(self, source):
        with self.connect() as c:
            r = c.execute("SELECT * FROM items WHERE source=?", (source,)).fetchone()
            return self.unpack(r) if r else None

    @staticmethod
    def unpack(row):
        row = dict(row)
        row["data"] = json.loads(row["data"])
        return row

    def put(self, source, kind, title, body="", data=None, category="review", priority=0, due=None):
        with self.connect() as c:
            c.execute('''INSERT INTO items(source,kind,title,body,data,category,priority,due,created,updated)
              VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET title=excluded.title,body=excluded.body,
              data=excluded.data,category=excluded.category,priority=excluded.priority,due=excluded.due,updated=excluded.updated''',
              (source,kind,title,body,json.dumps(data or {}),category,priority,due,time.time(),time.time()))
            return c.execute("SELECT id FROM items WHERE source=?", (source,)).fetchone()[0]

    def items(self, kind=None, limit=200, status=None):
        where, args = [], []
        if kind:
            where.append("kind=?"); args.append(kind)
        if status:
            where.append("status=?"); args.append(status)
        sql = "SELECT * FROM items" + (" WHERE " + " AND ".join(where) if where else "")
        with self.connect() as c:
            return [self.unpack(r) for r in c.execute(sql + " ORDER BY priority DESC,updated DESC LIMIT ?", (*args, limit))]

    def by_id(self, item_id):
        with self.connect() as c:
            r=c.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
            return self.unpack(r) if r else None

    def complete(self, item_id):
        with self.connect() as c:
            return c.execute("UPDATE items SET status='done',updated=? WHERE id=?", (time.time(),item_id)).rowcount

    def enqueue(self, table, source, payload, kind=None):
        assert table in ("jobs", "outbox")
        with self.connect() as c:
            if table == "jobs":
                c.execute("INSERT OR IGNORE INTO jobs(source,kind,payload,created) VALUES(?,?,?,?)",(source,kind,json.dumps(payload),time.time()))
            else:
                c.execute("INSERT OR IGNORE INTO outbox(source,payload,created) VALUES(?,?,?)",(source,json.dumps(payload),time.time()))

    def pending(self, table, limit=10):
        assert table in ("jobs", "outbox")
        with self.connect() as c:
            return [dict(r) for r in c.execute(f"SELECT * FROM {table} WHERE status='pending' AND next_try<=? ORDER BY id LIMIT ?",(time.time(),limit))]

    def finish(self, table, row_id, error=None):
        assert table in ("jobs", "outbox")
        with self.connect() as c:
            if error:
                row=c.execute(f"SELECT attempts FROM {table} WHERE id=?",(row_id,)).fetchone()
                delay=min(3600,15*2**min(row[0],8))
                c.execute(f"UPDATE {table} SET attempts=attempts+1,next_try=?,error=? WHERE id=?",(time.time()+delay,str(error)[:200],row_id))
            else:
                c.execute(f"UPDATE {table} SET status='done',error=NULL WHERE id=?",(row_id,))

    def stats(self):
        with self.connect() as c:
            return {t:[dict(r) for r in c.execute(f"SELECT status,count(*) AS count FROM {t} GROUP BY status")] for t in ("jobs","outbox")}
