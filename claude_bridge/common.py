"""Shared helpers for the @claude bridge (Telegram + self-email -> this Claude chat)."""
import json
import os
import re
import urllib.parse
import urllib.request

ENV_PATH = r"C:\Users\you\OneDrive\Desktop\agent_os\.env"
HERE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(HERE, "state.json")

# "@claude" as its own word; "@anderdingus" belongs to the assistant (Qwen, or Codex with "codex:") and is left alone.
CLAUDE_TAG = re.compile(r"(?i)(?<![\w@])@claude\b")
CODEX_TAG = re.compile(r"(?i)@anderdingus\b")


def load_env() -> dict:
    env = {}
    with open(ENV_PATH, encoding="utf-8") as f:
        for line in f:
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                env.setdefault(k.strip(), v.strip().strip("\"'"))
    return env


def load_state() -> dict:
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(state: dict) -> None:
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    os.replace(tmp, STATE_PATH)


def is_for_claude(text: str) -> bool:
    return bool(text) and bool(CLAUDE_TAG.search(text))


def strip_tag(text: str) -> str:
    return CLAUDE_TAG.sub("", text).strip(" ,:-\n")


def tg_call(env: dict, method: str, params: dict, timeout: int = 70) -> dict:
    url = f"https://api.telegram.org/bot{env['TELEGRAM_BOT_TOKEN']}/{method}"
    data = urllib.parse.urlencode(params).encode()
    with urllib.request.urlopen(url, data, timeout=timeout) as r:
        return json.load(r)


def tg_send(env: dict, text: str, reply_to: int | None = None) -> bool:
    """Send text to the owner's chat, split under Telegram's 4096-char limit."""
    lines = []
    for ln in text.splitlines(keepends=True):
        lines += [ln[i:i + 3900] for i in range(0, len(ln), 3900)] or [ln]
    chunks, cur = [], ""
    for ln in lines:
        if len(cur) + len(ln) > 3900:
            chunks.append(cur)
            cur = ""
        cur += ln
    if cur.strip():
        chunks.append(cur)
    ok = True
    for i, c in enumerate(chunks):
        p = {"chat_id": env["TELEGRAM_CHAT_ID"], "text": c, "disable_web_page_preview": "true"}
        if reply_to and i == 0:
            p["reply_to_message_id"] = str(reply_to)
            p["allow_sending_without_reply"] = "true"
        ok = tg_call(env, "sendMessage", p, timeout=30).get("ok", False) and ok
    return ok


def email_accounts(env: dict) -> list[dict]:
    out = []
    for n in ("1", "2"):
        addr = env.get(f"EMAIL{n}_ADDRESS", "").strip()
        pw = env.get(f"EMAIL{n}_APP_PASSWORD", "").replace(" ", "").strip()
        if addr and pw:
            host = env.get(f"EMAIL{n}_IMAP_HOST", "").strip() or "imap.gmail.com"
            out.append({"n": n, "address": addr, "password": pw, "host": host,
                        "label": env.get(f"EMAIL{n}_LABEL", "").strip() or addr.split("@")[0]})
    return out
