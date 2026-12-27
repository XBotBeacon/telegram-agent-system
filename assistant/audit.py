"""Initial read-only inbox review, independently of the running bot."""
import json
import argparse
import sys
from settings import Settings
from store import Store
from model import Model
from mailbox import fetch_mail,triage

def main():
    sys.stdout.reconfigure(encoding="utf-8")
    p=argparse.ArgumentParser();p.add_argument("--fetch",action="store_true");p.add_argument("--limit",type=int,default=100)
    p.add_argument("--classify",action="store_true");a=p.parse_args()
    s=Settings();db=Store(s.root/"state/assistant.db");model=Model(s)
    if a.fetch:
        for account in s.accounts():
            try:
                mails,stats=fetch_mail(account,db,days=60,limit=a.limit,audit=True)
                file=s.root/"state"/(account["label"].lower()+"_audit_raw.json")
                file.write_text(json.dumps(mails,ensure_ascii=False,indent=2),encoding="utf-8")
                db.set("account:"+account["address"],{"ok":True,**stats})
                print(json.dumps({"account":account["label"],**stats}),flush=True)
                print(json.dumps([{"index":i,"date":m["date"],"subject":m["subject"],"sender":m["sender"]} for i,m in enumerate(mails)],ensure_ascii=False),flush=True)
            except Exception as exc:
                db.set("account:"+account["address"],{"ok":False,"error":type(exc).__name__})
                print(json.dumps({"account":account["label"],"error":type(exc).__name__}),flush=True)
    if a.classify:
        mails=[]
        for file in (s.root/"state").glob("*_audit_raw.json"):
            mails.extend(json.loads(file.read_text(encoding="utf-8")))
        for m in mails[:a.limit]:
            if db.item(m["source"]):continue
            try:
                result=triage(m,model)
                db.put(m["source"],"email",m["subject"],m["body"],{**m,**result},result["category"],result["priority"],result["due"])
                print(json.dumps({"account":m["label"],"subject":m["subject"],**result},ensure_ascii=False),flush=True)
            except Exception as exc:
                print(json.dumps({"subject":m["subject"],"error":type(exc).__name__}),flush=True)

if __name__=="__main__":main()
