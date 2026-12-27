"""Read-only targeted school-mail review, with login codes removed from output."""
import imaplib
import json
import sys
from settings import Settings
from mailbox import parse_message

if __name__=="__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    s=Settings();a=next(a for a in s.accounts() if a["label"]=="School")
    query=sys.argv[1]
    with imaplib.IMAP4_SSL(a["host"],timeout=30) as c:
        c.login(a["address"],a["password"]);c.select('"[Gmail]/All Mail"',readonly=True)
        status,data=c.uid("search",None,"X-GM-RAW",'"'+query.replace('\\','\\\\').replace('"','\\"')+'"')
        if status!="OK":raise RuntimeError("Search failed")
        rows=[]
        for uid in reversed(data[0].split()[-25:]):
            ok,data=c.uid("fetch",uid,"(BODY.PEEK[]<0.65536>)")
            raw=next((x[1] for x in data if isinstance(x,tuple)),None)
            if raw:
                m=parse_message(raw);rows.append({"subject":m["subject"],"date":m["date"],"body":m["body"][:2200]})
        print(json.dumps(rows,ensure_ascii=False))
