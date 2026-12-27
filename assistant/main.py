import argparse
import ctypes
from datetime import datetime
import json
import os
import sys
import time
from settings import Settings,ROOT
from engine import Engine

def lock_worker(settings):
    import msvcrt
    path=settings.root/"state/worker.lock"
    f=open(path,"a+b");f.seek(0)
    if path.stat().st_size==0:f.write(b"0");f.flush()
    f.seek(0)
    try:msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:raise RuntimeError("The assistant is already running") from None
    return f

def main():
    if sys.stdout is None:sys.stdout=open(ROOT/"logs/worker.out.log","a",encoding="utf-8")
    if sys.stderr is None:sys.stderr=open(ROOT/"logs/worker.err.log","a",encoding="utf-8")
    if sys.stdout:sys.stdout.reconfigure(encoding="utf-8")
    if sys.stderr:sys.stderr.reconfigure(encoding="utf-8")
    p=argparse.ArgumentParser(description="Andrew's local assistant")
    p.add_argument("command",choices=["run","status","brief","import-audit","prepare-voice","calendar-connect","command"])
    p.add_argument("text",nargs="?");p.add_argument("--port",type=int,default=8765)
    a=p.parse_args();s=Settings();engine=Engine(s)
    if a.command=="status":print(json.dumps(engine.status(),indent=2));return
    if a.command=="brief":print(engine.briefing());return
    if a.command=="command":print(engine.command(a.text or "/help","cli:"+str(time.time_ns())));return
    if a.command=="calendar-connect":
        import calendar_link
        calendar_link.authorize(s);print("Calendar connected locally.");return
    if a.command=="prepare-voice":engine.voice.load();print("Local voice model ready.");return
    if a.command=="import-audit":
        count=0
        for path in (s.root/"state").glob("*_audit_raw.json"):
            for m in json.loads(path.read_text(encoding="utf-8")):
                if engine.db.item(m["source"]):continue
                engine.db.put(m["source"],"email",m["subject"],m["body"],m,"pending",0)
                engine.db.enqueue("jobs","triage:"+m["source"],m,"triage");count+=1
        print(f"Queued {count} messages for local review.");return
    if a.command=="run":
        try:lock=lock_worker(s)
        except RuntimeError as exc:print(str(exc));return
        (s.root/"state/worker.pid").write_text(str(os.getpid()))
        from server import server
        http=server(engine,a.port)
        # Keep the computer awake while this worker runs; the display can still turn off.
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000001)
        engine.start();engine.db.log("worker","Started")
        print(f"Assistant running at http://127.0.0.1:{a.port}",flush=True)
        try:http.serve_forever(poll_interval=.5)
        except KeyboardInterrupt:pass
        finally:
            engine.stop.set();http.server_close();lock.close()
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)

if __name__=="__main__":main()
