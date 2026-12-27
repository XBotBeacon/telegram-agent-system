import json
import threading
import time
from urllib.request import Request,urlopen
from urllib.error import HTTPError,URLError

class Model:
    def __init__(self, settings):
        self.settings=settings
        self.lock=threading.Lock()
        from model_usage import Usage
        self.usage=Usage(settings.root)

    def chat(self, system, user, schema=None, images=None, tokens=1800, cache_ttl=0):
        message={"role":"user","content":user}
        if images: message["images"]=images
        payload={"model":self.settings["model"],"messages":[{"role":"system","content":system},message],
                 "stream":False,"think":False,"keep_alive":"2m","options":{"num_ctx":8192,"num_predict":tokens,"temperature":0.15}}
        if schema: payload["format"]=schema
        key=self.usage.key({"endpoint":self.settings["ollama_url"],"payload":payload})
        input_chars=len(system)+len(user)
        def decode(content):
            if not content:raise RuntimeError("Local model returned an empty response")
            if schema:
                from jsonschema import validate
                data=json.loads(content);validate(data,schema);return data
            return content
        started=time.monotonic()
        try:
            with self.lock:
                if cache_ttl and not images:
                    cached=self.usage.get(key)
                    if cached is not None:
                        result=decode(cached)
                        self.usage.record(self.settings["model"],"cache_hit",input_chars)
                        return result
                request=Request(self.settings["ollama_url"]+"/api/chat",data=json.dumps(payload).encode(),headers={"Content-Type":"application/json"})
                with urlopen(request,timeout=240) as r: response=json.load(r)
                content=response["message"]["content"].strip()
                result=decode(content)
                if cache_ttl and not images:self.usage.put(key,content,min(cache_ttl,86400))
        except (HTTPError,URLError,TimeoutError) as exc:
            self.usage.record(self.settings["model"],"unavailable",input_chars,elapsed=time.monotonic()-started)
            raise RuntimeError("Local model unavailable; check Ollama and the installed model") from exc
        except Exception:
            self.usage.record(self.settings["model"],"invalid_or_failed",input_chars,elapsed=time.monotonic()-started)
            raise
        self.usage.record(self.settings["model"],"generated",input_chars,response,time.monotonic()-started)
        return result
