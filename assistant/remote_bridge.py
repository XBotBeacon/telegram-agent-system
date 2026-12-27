"""Owner-only, durable inbox for continuing the current Codex chat.

The local worker never starts Codex or executes queued text. A Codex heartbeat
claims a request, does the work here and writes a response file for completion.
"""
from datetime import datetime, timezone
from email.utils import parseaddr
import argparse
import hashlib
import json
from pathlib import Path
import re
import time
import uuid
from features import enabled, record
from mail_parser import agent_command

OWNER = "you@example.com"
HANDLE = "@anderdingus"
# Requests are routed to one agent; each agent claims only its own.
# Qwen only writes a reply (its handoffs are idempotent), so a Qwen request may be
# retried. After MAX_ATTEMPTS failures it is marked failed so it can't block the queue.
REPLAYABLE = {"qwen"}
MAX_ATTEMPTS = 3
STALE_SECONDS = 600
AGENTS = {"qwen": ("Qwen", "@anderdingus", "chat_relay"),
          "codex": ("Codex", "/codex", "chat_relay"),
          "claude": ("Claude", "@claude or /claude", "claude_relay")}

def init(db):
    with db.connect() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS remote_requests(
          id TEXT PRIMARY KEY, source TEXT UNIQUE NOT NULL, channel TEXT NOT NULL,
          text TEXT NOT NULL, metadata TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
          created REAL NOT NULL, claimed REAL, lease TEXT, reply TEXT, completed REAL)''')
        if "agent" not in [r[1] for r in c.execute("PRAGMA table_info(remote_requests)")]:
            c.execute("ALTER TABLE remote_requests ADD COLUMN agent TEXT NOT NULL DEFAULT 'codex'")
        if "attempts" not in [r[1] for r in c.execute("PRAGMA table_info(remote_requests)")]:
            c.execute("ALTER TABLE remote_requests ADD COLUMN attempts INTEGER NOT NULL DEFAULT 0")
    if not db.get("remote_started_at"):
        db.set("remote_started_at", datetime.now(timezone.utc).isoformat())

def queue(db, source, text, channel="telegram", metadata=None, agent="codex"):
    init(db)
    if channel not in ("telegram", "email", "dashboard"): raise ValueError("Unsupported remote channel")
    if agent not in AGENTS: raise ValueError("Unknown relay agent")
    name, tags, switch = AGENTS[agent]
    if not enabled(db, switch) or (channel == "email" and not enabled(db, "email_relay")):
        raise ValueError(name+" relay is paused. Enable it on your dashboard.")
    text=text.strip()
    if not text: raise ValueError("Add a request after "+tags+".")
    rid=hashlib.sha256(source.encode()).hexdigest()[:24]
    with db.connect() as c:
        c.execute("INSERT OR IGNORE INTO remote_requests(id,source,channel,text,metadata,created,agent) VALUES(?,?,?,?,?,?,?)",
                  (rid, source, channel, text[:20000], json.dumps(metadata or {}), time.time(), agent))
    return rid

def stats(db):
    init(db)
    with db.connect() as c:
        counts={r["status"]:r["n"] for r in c.execute("SELECT status,count(*) n FROM remote_requests GROUP BY status")}
        recent=[dict(r) for r in c.execute("SELECT id,agent,channel,status,created,claimed,completed,substr(text,1,180) preview,substr(reply,1,300) reply FROM remote_requests ORDER BY created DESC LIMIT 8")]
    return {"counts":counts,"recent":recent,"chat_mode":bool(db.get("remote_chat_mode",False)),
            "heartbeat":db.get("remote_heartbeat"),"email_checked":db.get("remote_email_checked")}

def claim(db, agent="codex"):
    init(db)
    switch=AGENTS[agent][2]
    db.set("remote_heartbeat" if agent=="codex" else agent+"_heartbeat", time.time())
    record(db,switch,"listening")
    if not enabled(db,switch): return None
    with db.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        if agent in REPLAYABLE:
            # A claim left behind by a crash is treated as one failed attempt.
            for old in c.execute("SELECT id FROM remote_requests WHERE status='processing' AND agent=? AND claimed<?",
                                 (agent,time.time()-STALE_SECONDS)).fetchall():
                _fail_attempt(c,old["id"])
        # An unfinished claim blocks that agent's later requests. Never replay possibly applied actions.
        if c.execute("SELECT 1 FROM remote_requests WHERE status='processing' AND agent=?",(agent,)).fetchone(): return None
        r=c.execute("SELECT * FROM remote_requests WHERE status='pending' AND agent=? AND (channel!='email' OR ?=1) ORDER BY created LIMIT 1",(agent,int(enabled(db,"email_relay")))).fetchone()
        if not r:return None
        token=uuid.uuid4().hex
        c.execute("UPDATE remote_requests SET status='processing',claimed=?,lease=? WHERE id=?",(time.time(),token,r["id"]))
        result=dict(r);result.update(status="processing",lease=token);result["metadata"]=json.loads(result["metadata"])
        return result

def complete(db, rid, lease, reply, email_sent=False):
    init(db)
    from mailbox import redact_secrets
    reply=redact_secrets(reply.strip())[:40000]
    if not reply:raise ValueError("A nonempty response is required")
    from telegram_bot import Telegram
    with db.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT * FROM remote_requests WHERE id=?",(rid,)).fetchone()
        if not row or row["lease"]!=lease:raise ValueError("Claim does not match")
        if row["status"]=="completed":return
        # Codex answers email by email. Claude has no send access to personal Gmail,
        # so its email requests are answered on Telegram unless it sent an email itself.
        if row["channel"]=="email" and not email_sent and row["agent"]=="codex":raise ValueError("Send the response email before recording completion")
        if row["channel"]!="email" or not email_sent:
            about=" (re: your email "+json.loads(row["metadata"]).get("subject","")+")" if row["channel"]=="email" else ""
            body=AGENTS[row["agent"]][0]+" reply · "+rid[:8]+about+"\n\n"+reply
            for i in range(0,len(body),3800):
                c.execute("INSERT OR IGNORE INTO outbox(source,payload,created) VALUES(?,?,?)",
                          ("remote:"+rid+":reply:"+str(i),json.dumps({"text":body[i:i+3800]}),time.time()))
        c.execute("UPDATE remote_requests SET status='completed',reply=?,completed=? WHERE id=?",(reply,time.time(),rid))

def _fail_attempt(c, rid):
    """Count one failed attempt. Requeue it, or mark it failed and tell the owner once it has used its attempts."""
    row=c.execute("SELECT agent,attempts FROM remote_requests WHERE id=?",(rid,)).fetchone()
    attempts=row["attempts"]+1
    if attempts>=MAX_ATTEMPTS:
        c.execute("UPDATE remote_requests SET status='failed',attempts=?,claimed=NULL,lease=NULL,completed=? WHERE id=?",(attempts,time.time(),rid))
        text=AGENTS[row["agent"]][0]+" couldn't answer request "+rid[:8]+" after "+str(attempts)+" tries, so I skipped it. Send it again if you still need it."
        c.execute("INSERT OR IGNORE INTO outbox(source,payload,created) VALUES(?,?,?)",("remote:"+rid+":failed",json.dumps({"text":text}),time.time()))
        return "failed"
    # Sent to the back of the line so later requests aren't stuck behind it.
    c.execute("UPDATE remote_requests SET status='pending',attempts=?,claimed=NULL,lease=NULL,created=? WHERE id=?",(attempts,time.time(),rid))
    return "pending"

def release(db, rid, lease):
    """Return a claim to the queue after a failure that applied nothing (e.g. Ollama down).
    Returns the request's new status: 'pending', or 'failed' once it has used MAX_ATTEMPTS."""
    with db.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        if not c.execute("SELECT 1 FROM remote_requests WHERE id=? AND lease=? AND status='processing'",(rid,lease)).fetchone():return None
        return _fail_attempt(c,rid)

def import_records(db, data):
    init(db)
    if not (enabled(db,"chat_relay") or enabled(db,"claude_relay")) or not enabled(db,"email_relay"):return 0
    count=0
    if data.get("account")!=OWNER:raise ValueError("Remote mail account mismatch")
    started=datetime.fromisoformat(db.get("remote_started_at"))
    scanned=[]
    for m in data.get("messages",[])[:100]:
        mid=str(m.get("id",""))
        if not re.fullmatch(r"[0-9a-fA-F]+",mid):continue
        # Gmail message IDs are immutable. Remember examined non-commands too,
        # only after the authenticated scan/import has completed successfully.
        scanned.append(mid)
        # These metadata fields must come from authenticated Gmail transport,
        # never from body text or a message claiming to be Andrew.
        if "SENT" not in m.get("labels",[]):continue
        if parseaddr(m.get("sender",""))[1].casefold()!=OWNER:continue
        if OWNER not in [parseaddr(x)[1].casefold() for x in m.get("to",[])]:continue
        try:received=datetime.fromisoformat(m["date"].replace("Z","+00:00"))
        except (KeyError,TypeError,ValueError):continue
        if received.tzinfo is None:continue
        if received < started:continue
        subject=m.get("subject","").strip()
        agent,text=agent_command(subject,m.get("body",""),m.get("is_reply",False))
        # The @anderdingus handle goes to local Qwen first; it hands big jobs on.
        if agent=="codex":agent="qwen"
        if not text or not enabled(db,AGENTS[agent][2]):continue
        source="remote-gmail:"+mid
        with db.connect() as c:
            if c.execute("SELECT 1 FROM remote_requests WHERE source=?",(source,)).fetchone():continue
        queue(db,source,text,"email",{"message_id":mid,"subject":subject,"owner":OWNER},agent)
        count+=1
    seen=list(dict.fromkeys(db.get("remote_email_seen_ids",[])+scanned))[-5000:]
    db.set("remote_email_seen_ids",seen)
    db.set("remote_email_checked",time.time());record(db,"email_relay","listening")
    return count

def import_mail(settings,db):
    path=settings.root/"state/remote_mail.json"
    if not path.exists():return 0
    data=json.loads(path.read_text(encoding="utf-8-sig"))
    return import_records(db,data)

def envelope(db):
    init(db)
    now=time.time();active=enabled(db,"chat_relay") and enabled(db,"email_relay")
    started=db.get("remote_started_at")
    local=db.get("local_gmail",{})
    local_active=local.get("state")=="connected" and now-local.get("at",0)<600
    with db.connect() as c:
        known=[r[0].split(":",1)[1] for r in c.execute("SELECT source FROM remote_requests WHERE channel='email'")]
    known=list(dict.fromkeys(known+db.get("remote_email_seen_ids",[])))
    return {"account":OWNER,"enabled":enabled(db,"chat_relay"),"email_enabled":active,
            "email_scan_due":active and not local_active and now-db.get("remote_email_checked",0)>=120,
            # Search all new self-sent mail; Python checks the subject and fresh body.
            # Gmail search does not reliably express fresh-body-only matching.
            "email_query":f'in:sent from:{OWNER} to:{OWNER} after:{int(datetime.fromisoformat(started).timestamp())}',
            "known_email_ids":known,"status":stats(db),"local_mail_active":local_active}

if __name__=="__main__":
    from settings import Settings
    from store import Store
    p=argparse.ArgumentParser();p.add_argument("action",choices=["poll","import-mail","claim","complete"])
    p.add_argument("--id");p.add_argument("--lease");p.add_argument("--reply-file");p.add_argument("--email-sent",action="store_true")
    p.add_argument("--agent",choices=list(AGENTS),default="codex")
    a=p.parse_args();s=Settings();db=Store(s.root/"state/assistant.db")
    if a.action=="poll":db.set("remote_heartbeat",time.time());print(json.dumps(envelope(db)))
    elif a.action=="import-mail":print(json.dumps({"imported":import_mail(s,db)}))
    elif a.action=="claim":print(json.dumps({"request":claim(db,a.agent)},ensure_ascii=True))
    else:
        file=Path(a.reply_file).resolve();allowed=(s.root/"state").resolve()
        if not file.is_relative_to(allowed):raise ValueError("Response file must be in assistant/state")
        complete(db,a.id,a.lease,file.read_text(encoding="utf-8-sig"),a.email_sent)
        print(json.dumps({"completed":a.id}))


# Claude-side watchdog (2026-11-17, Andrew travelling ~1.5 weeks). The Claude listener calls claim() every few
# seconds, which stamps claude_heartbeat. If it stops, or a message to Claude sits unanswered, text Andrew once
# so a dead connection is never silent. Resets when Claude is back and nothing is waiting.
def claude_watch(db, tg, now=None):
    init(db)
    now = now or time.time()
    hb = db.get("claude_heartbeat") or 0
    with db.connect() as c:
        waiting = c.execute("SELECT min(created) m FROM remote_requests WHERE agent='claude' AND status='pending'").fetchone()["m"]
        stuck = c.execute("SELECT min(claimed) m FROM remote_requests WHERE agent='claude' AND status='processing'").fetchone()["m"]
    problem = None
    if waiting and now - waiting > 600:
        problem = f"your message from {int((now - waiting) // 60)} min ago hasn't been picked up yet"
    elif stuck and now - stuck > 2700:
        problem = "I picked up your last message but haven't finished it after 45 min"
    elif hb and now - hb > 1800:
        problem = f"the connection to me has been quiet for {int((now - hb) // 60)} min"
    if problem and not db.get("claude_alerted", False):
        tg.queue(f"claude_watch:{int(now)}", "⚠️ Claude check: " + problem + ". Your messages are saved and will be "
                 "answered as soon as I'm back; the assistant itself is still running.")
        db.set("claude_alerted", True)
    elif not problem and db.get("claude_alerted", False):
        tg.queue(f"claude_watch_ok:{int(now)}", "✅ Claude is connected again.")
        db.set("claude_alerted", False)
    return problem
