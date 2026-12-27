"""Exchange bounded data with the user's connected Gmail and Calendar in Codex."""
from datetime import datetime,timedelta,timezone
import hashlib
import json
import time
from settings import Settings
from store import Store
from mailbox import clean,redact_secrets
from calendar_link import event_data
from features import enabled

PERSONAL="you@example.com"

def queue_calendar(settings,store,item):
    request_id=hashlib.sha256(item["source"].encode()).hexdigest()
    key="calendar-request:"+request_id
    existing=store.get(key)
    if existing:return existing
    request={"request_id":request_id,"authorization":"explicit_calendar_command","event":event_data(item),"created":time.time(),"status":"pending"}
    store.set(key,request)
    return request

def requests(store):
    with store.connect() as c:
        return [json.loads(r[0]) for r in c.execute("SELECT value FROM kv WHERE key LIKE 'calendar-request:%'") if json.loads(r[0]).get("status")=="pending"]

def sync(settings,store):
    folder=settings.root/"state"
    mail=folder/"bridge_mail.json"
    if enabled(store,"personal_mail") and mail.exists():
        version=mail.stat().st_mtime_ns
        if store.get("bridge_mail_version")!=version:
            data=json.loads(mail.read_text(encoding="utf-8-sig"))
            if not isinstance(data.get("messages"),list):raise ValueError("Invalid bridge mailbox snapshot")
            for m in data["messages"][:300]:
                mid=str(m.get("id",""))
                if not mid or any(c not in "0123456789abcdef" for c in mid.lower()):continue
                source=f"gmail:{PERSONAL}:{mid}"
                existing=store.item(source)
                if existing and (existing["data"].get("reviewed_by")=="source review" or len(existing["body"])>=len(str(m.get("body","")))):continue
                item={"source":source,"subject":str(m.get("subject","(no subject)"))[:300],"sender":str(m.get("sender",""))[:500],
                      "date":str(m.get("date",data["generated_at"])),"body":redact_secrets(clean(str(m.get("body",""))))[:20000],
                      "account":PERSONAL,"label":"Personal","url":f"https://mail.google.com/mail/u/?authuser=you@example.com#all/{mid}"}
                store.put(source,"email",item["subject"],item["body"],item,"pending",0)
                store.enqueue("jobs","triage:"+source,item,"triage")
                if existing:
                    with store.connect() as c:c.execute("UPDATE jobs SET status='pending',next_try=0 WHERE source=?",("triage:"+source,))
            store.set("bridge_mail_version",version)
            store.set("personal_bridge",{"ok":True,"at":data["generated_at"],"received":time.time(),"messages":len(data["messages"])})
    calendar=folder/"bridge_calendar.json"
    from calendar_link import connected
    if enabled(store,"calendar") and calendar.exists() and not connected(settings):
        data=json.loads(calendar.read_text(encoding="utf-8-sig"))
        if isinstance(data.get("events"),list):
            generated=datetime.fromisoformat(data["generated_at"].replace("Z","+00:00"))
            age=(datetime.now(timezone.utc)-generated.astimezone(timezone.utc)).total_seconds()
            fresh=0<=age<7200
            store.set("agenda",{"connected":fresh,"provider":"Codex connected-app bridge","at":data["generated_at"],"events":data["events"][:200]})
    results=folder/"bridge_results.json"
    if enabled(store,"calendar") and results.exists():
        for result in json.loads(results.read_text(encoding="utf-8-sig")).get("results",[]):
            key="calendar-request:"+str(result.get("request_id",""));request=store.get(key)
            from urllib.parse import urlparse
            url=urlparse(str(result.get("event_url","")))
            if request and request.get("status")=="pending" and url.scheme=="https" and url.netloc in ("www.google.com","google.com","calendar.google.com"):
                request.update(status="done",event_url=result["event_url"]);store.set(key,request)
                store.enqueue("outbox",key+":reply:0",{"text":"Added to Google Calendar: "+result["event_url"]})

def envelope(settings,store):
    now=datetime.now(timezone.utc)
    # A short message is still completely imported. Body length is not a cursor.
    known=[r["source"].rsplit(":",1)[-1] for r in store.items("email",limit=5000) if r["source"].startswith("gmail:"+PERSONAL+":")]
    local=store.get("local_gmail",{})
    return {"account":PERSONAL,"generated_at":now.isoformat(),"mail_query":'newer_than:2d -in:sent -in:trash -in:spam {from:.edu from:studentaid.gov from:collegeboard.org from:commonapp.org from:scoir.com scholarship admission admissions application "fee waiver" "financial aid" "CSS Profile"}',
            "known_message_ids":known,"calendar_time_min":now.isoformat(),"calendar_time_max":(now+timedelta(days=30)).isoformat(),
            "calendar_requests":requests(store) if enabled(store,"calendar") else [],
            "mail_enabled":enabled(store,"personal_mail"),"calendar_enabled":enabled(store,"calendar"),
            "local_mail_active":local.get("state")=="connected" and time.time()-local.get("at",0)<600}

if __name__=="__main__":
    import sys
    s=Settings();d=Store(s.root/"state/assistant.db")
    if len(sys.argv)>1 and sys.argv[1]=="sync":sync(s,d);print("Bridge data imported")
    else:print(json.dumps(envelope(s,d),ensure_ascii=True))
