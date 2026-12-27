"""Read-only connection check. Never prints secrets or raw exception URLs."""
import imaplib
import json
import os
from pathlib import Path
import re
from urllib.request import Request, urlopen

def env_file(path):
    result = {}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", line)
        if m:
            result[m[1]] = m[2].strip().strip("\"'")
    return result

if __name__ == "__main__":
    config = json.loads(Path(__file__).with_name("config.json").read_text())
    env = env_file(config["legacy_env"])
    try:
        with urlopen(config["ollama_url"] + "/api/tags", timeout=10) as r:
            print(json.dumps({"ollama": [m["name"] for m in json.load(r)["models"]]}))
    except Exception as exc:
        print(json.dumps({"ollama": type(exc).__name__}))
    for n in (1, 2):
        address = env.get(f"EMAIL{n}_ADDRESS", "")
        try:
            with imaplib.IMAP4_SSL(env.get(f"EMAIL{n}_IMAP_HOST", "imap.gmail.com"), timeout=20) as c:
                c.login(address, env.get(f"EMAIL{n}_APP_PASSWORD", "").replace(" ", ""))
                status, count = c.select("INBOX", readonly=True)
                print(json.dumps({"account": address, "status": status, "inbox_count": count[0].decode()}))
        except Exception as exc:
            print(json.dumps({"account": address, "status": type(exc).__name__}))
    token = env.get("TELEGRAM_BOT_TOKEN", "")
    for method in ("getMe", "getWebhookInfo"):
        try:
            with urlopen(Request(f"https://api.telegram.org/bot{token}/{method}"), timeout=15) as r:
                data = json.load(r)
            v = data.get("result", {})
            print(json.dumps({"telegram": method, "ok": data.get("ok"), "username": v.get("username"), "webhook_set": bool(v.get("url"))}))
        except Exception as exc:
            print(json.dumps({"telegram": method, "status": type(exc).__name__}))
