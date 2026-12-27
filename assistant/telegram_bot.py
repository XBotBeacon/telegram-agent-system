import json
import mimetypes
from pathlib import Path
import secrets
from urllib.request import Request,urlopen

class Telegram:
    def __init__(self,settings,store):
        self.settings=settings;self.store=store
        self.token=settings.env.get("TELEGRAM_BOT_TOKEN","")
        self.chat=str(settings.env.get("TELEGRAM_CHAT_ID",""))

    def api(self,method,payload=None,timeout=40):
        if not self.token or not self.chat:raise RuntimeError("Telegram is not configured")
        request=Request(f"https://api.telegram.org/bot{self.token}/{method}",
                        data=json.dumps(payload or {}).encode(),headers={"Content-Type":"application/json"})
        try:
            with urlopen(request,timeout=timeout) as r:data=json.load(r)
        except Exception as exc:
            # Keep the HTTP status (409 = another poller on this token, 429 = rate limit) so outages can be traced.
            code=getattr(exc,"code",None)
            try:why=json.load(exc).get("description","")[:80] if code else ""
            except Exception:why=""
            raise RuntimeError(f"Telegram {method} failed ({type(exc).__name__}{' '+str(code) if code else ''}{': '+why if why else ''})") from None
        if not data.get("ok"):raise RuntimeError(f"Telegram {method}: {str(data.get('description','error'))[:140]}")
        return data.get("result")

    def queue(self,source,text):
        # Plain text avoids HTML errors from subjects containing < or &.
        for i in range(0,len(text),3800):
            self.store.enqueue("outbox",f"{source}:{i}",{"text":text[i:i+3800]})

    def queue_file(self,source,path,caption=""):
        self.store.enqueue("outbox",source,{"file":str(Path(path).resolve()),"caption":caption})

    def send_file(self,path,caption):
        path=Path(path).resolve()
        if not path.is_relative_to(self.settings.root.resolve()):raise ValueError("File is outside assistant workspace")
        if path.stat().st_size>20*1024*1024:raise ValueError("File exceeds local delivery limit")
        boundary="----AndrewAssistant"+secrets.token_hex(12)
        parts=[]
        for key,value in {"chat_id":self.chat,"caption":caption[:900]}.items():
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{path.name}"\r\nContent-Type: {mimetypes.guess_type(path.name)[0] or "application/octet-stream"}\r\n\r\n'.encode()+path.read_bytes()+b"\r\n")
        parts.append(f"--{boundary}--\r\n".encode())
        req=Request(f"https://api.telegram.org/bot{self.token}/sendDocument",data=b"".join(parts),headers={"Content-Type":f"multipart/form-data; boundary={boundary}"})
        try:
            with urlopen(req,timeout=60) as r:data=json.load(r)
        except Exception as exc:raise RuntimeError(f"Telegram file delivery failed ({type(exc).__name__})") from None
        if not data.get("ok"):raise RuntimeError("Telegram rejected file delivery")

    def flush(self):
        for row in self.store.pending("outbox",10):
            try:
                payload=json.loads(row["payload"])
                if "file" in payload:self.send_file(payload["file"],payload.get("caption",""))
                elif "photo" in payload:
                    # Picture card (parts finder). If Telegram can't fetch the picture, send the words alone.
                    try:self.api("sendPhoto",{"chat_id":self.chat,"photo":payload["photo"],"caption":payload.get("caption","")[:1000]})
                    except RuntimeError:self.api("sendMessage",{"chat_id":self.chat,"text":payload.get("caption",""),"link_preview_options":{"is_disabled":True}})
                else:self.api("sendMessage",{"chat_id":self.chat,"text":payload["text"],"link_preview_options":{"is_disabled":True}})
                self.store.finish("outbox",row["id"])
            except Exception as exc:
                self.store.finish("outbox",row["id"],str(exc))

    def poll(self):
        offset=self.store.get("telegram_offset",0)
        updates=self.api("getUpdates",{"offset":offset,"timeout":20,"allowed_updates":["message"]})
        for update in updates:
            msg=update.get("message",{})
            sender=str(msg.get("from",{}).get("id",""))
            owner=self.settings.env.get("TELEGRAM_USER_ID",self.chat if not self.chat.startswith("-") else "")
            if str(msg.get("chat",{}).get("id"))==self.chat and sender==owner and not msg.get("from",{}).get("is_bot"):
                self.store.enqueue("jobs",f"telegram:{update['update_id']}",msg,"telegram")
            # Advance only after durable storage. Unauthorized chats are discarded.
            self.store.set("telegram_offset",update["update_id"]+1)

    def download(self,file_id,target):
        info=self.api("getFile",{"file_id":file_id})
        if info.get("file_size",0)>20*1024*1024:raise ValueError("Attachment is larger than 20 MB")
        try:
            with urlopen(f"https://api.telegram.org/file/bot{self.token}/{info['file_path']}",timeout=60) as r:
                data=r.read(20*1024*1024+1)
        except Exception as exc:raise RuntimeError(f"Telegram download failed ({type(exc).__name__})") from None
        if len(data)>20*1024*1024:raise ValueError("Attachment is larger than 20 MB")
        Path(target).write_bytes(data)
        return Path(target)
