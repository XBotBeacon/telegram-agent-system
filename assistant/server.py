from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from pathlib import Path
import re
import secrets
import time
from urllib.parse import urlparse,unquote

def server(engine,port=8765):
    csrf=secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def valid_host(self):return self.headers.get("Host","") in (f"127.0.0.1:{port}",f"localhost:{port}")
        def send(self,status,body,content_type="application/json"):
            data=body.encode("utf-8") if isinstance(body,str) else body
            self.send_response(status);self.send_header("Content-Type",content_type)
            self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff");self.send_header("X-Frame-Options","DENY")
            self.send_header("Referrer-Policy","no-referrer");self.end_headers();self.wfile.write(data)
        def do_GET(self):
            if not self.valid_host():return self.send(403,'{}')
            path=urlparse(self.path).path
            if path=="/":
                return self.send(200,(engine.s.root/"ui.html").read_text(encoding="utf-8").replace("__CSRF__",csrf),"text/html; charset=utf-8")
            if path=="/api/health":return self.send(200,json.dumps({"ok":True,"heartbeat":engine.db.get("heartbeat")}))
            if path=="/controls.js":return self.send(200,(engine.s.root/"controls.js").read_bytes(),"text/javascript; charset=utf-8")
            if path=="/api/state":
                items=[]
                for r in engine.db.items(limit=500):
                    d=r["data"]
                    items.append({k:r[k] for k in ("id","kind","title","category","priority","status","due")} | {"summary":d.get("summary",r["body"][:500]),"next_action":d.get("next_action",""),"url":d.get("url",""),"label":d.get("label","")})
                files=[p.name for p in sorted((engine.s.root/"output").iterdir(),key=lambda p:p.stat().st_mtime,reverse=True) if p.is_file()][:80]
                with engine.db.connect() as c:logs=[dict(r) for r in c.execute("SELECT * FROM logs ORDER BY id DESC LIMIT 15")]
                return self.send(200,json.dumps({"status":engine.status(),"items":items,"files":files,"logs":logs}))
            if path.startswith("/files/"):
                output=(engine.s.root/"output").resolve();file=(output/unquote(path[len("/files/"):])).resolve()
                if not file.is_relative_to(output) or not file.is_file():return self.send(404,'{}')
                import mimetypes
                return self.send(200,file.read_bytes(),mimetypes.guess_type(file.name)[0] or "application/octet-stream")
            return self.send(404,'{}')
        def do_POST(self):
            if not self.valid_host() or self.headers.get("X-CSRF-Token")!=csrf:return self.send(403,'{}')
            origin=self.headers.get("Origin","")
            if origin and origin not in (f"http://localhost:{port}",f"http://127.0.0.1:{port}"):return self.send(403,'{}')
            try:
                length=int(self.headers.get("Content-Length",0))
                if length<1 or length>32000:return self.send(400,'{}')
                data=json.loads(self.rfile.read(length))
                if self.path=="/api/command":
                    source=engine.queue(str(data["text"])[:12000]);return self.send(202,json.dumps({"queued":source}))
                if self.path=="/api/feature":
                    import features
                    features.set_enabled(engine.db,data["key"],data["enabled"])
                    return self.send(200,json.dumps({"features":features.snapshot(engine.db)}))
                if self.path=="/api/complete":
                    engine.db.complete(int(data["id"]));return self.send(200,'{"ok":true}')
                if self.path=="/api/password":
                    number=int(data["account"]);password=str(data["password"]).replace(" ","")
                    if number not in (1,2) or not re.fullmatch(r"[A-Za-z0-9]{16}",password):return self.send(400,'{"error":"Use a 16-character Gmail app password"}')
                    key=f"EMAIL{number}_APP_PASSWORD";file=engine.s.root/".env"
                    from probe import env_file
                    values=env_file(file) if file.exists() else {};values[key]=password
                    file.write_text("\n".join(f"{k}={v}" for k,v in values.items())+"\n",encoding="utf-8")
                    engine.s.env[key]=password
                    engine.db.enqueue("jobs","reconnect:"+str(time.time_ns()),{},"scan")
                    return self.send(200,'{"ok":true}')
                return self.send(404,'{}')
            except (ValueError,KeyError,TypeError):return self.send(400,'{"error":"Invalid request"}')
    return ThreadingHTTPServer(("127.0.0.1",port),Handler)
