"""Verify the running local API and queue one /status request to the owner."""
import json
import re
import time
from urllib.error import HTTPError
from urllib.request import Request,urlopen
from settings import Settings
from store import Store

base="http://127.0.0.1:8765"
with urlopen(base+"/") as r:
    page=r.read().decode();assert r.headers["X-Frame-Options"]=="DENY"
csrf=re.search(r"const csrf='([^']+)'",page)[1]
try:
    urlopen(Request(base+"/api/command",data=b'{"text":"/status"}',headers={"Content-Type":"application/json"}))
    raise AssertionError("CSRF check did not block request")
except HTTPError as exc:assert exc.code==403
with urlopen(Request(base+"/api/command",data=b'{"text":"/status"}',headers={"Content-Type":"application/json","X-CSRF-Token":csrf,"Origin":base})) as r:
    assert r.status==202;source=json.load(r)["queued"]
s=Settings();d=Store(s.root/"state/assistant.db")
deadline=time.monotonic()+40
while time.monotonic()<deadline:
    with d.connect() as c:
        job=c.execute("SELECT status FROM jobs WHERE source=?",(source,)).fetchone()
        delivered=c.execute("SELECT count(*) FROM outbox WHERE source LIKE ? AND status='done'",(source+":reply:%",)).fetchone()[0]
    if job and job[0]=="done" and delivered:break
    time.sleep(.5)
else:raise AssertionError("Owner /status reply was not delivered within 40 seconds")
result={"dashboard":True,"csrf":True,"persistent_request_queue":True,"telegram_owner_reply_delivered":True}
(s.root/"state/runtime-verification.json").write_text(json.dumps(result,indent=2))
print(json.dumps(result))
