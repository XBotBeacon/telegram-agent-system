"""
Wait for the next "@claude" request, then exit.

Telegram, dashboard and personal Gmail requests arrive through the aiWork
assistant's queue (it owns the Telegram bot). School email is read here directly
over IMAP, since the assistant's email relay covers only the personal account.

Run in the background from the Claude chat: when this prints and exits, the chat
wakes up, reads the JSON lines, answers, and starts this again.

  python inbox.py            wait for requests (default)
  python inbox.py --baseline mark all School mail that exists now as already seen
"""
import email
import imaplib
import json
import subprocess
import sys
import time
from datetime import datetime, timedelta
from email.header import decode_header
from email.utils import parseaddr

from common import (email_accounts, is_for_claude, load_env, load_state,
                    save_state, strip_tag, tg_send)

EMAIL_POLL_SECONDS = 60
QUEUE_POLL_SECONDS = 5
# Off: direct IMAP intake trusts the From header, which can be forged, so a
# stranger's email could reach Claude as if the owner sent it. Telegram and the
# assistant's Gmail path have stronger checks. Re-enable only with a real check
# (DKIM/SPF pass or a shared secret).
DIRECT_EMAIL_ENABLED = False
ASSISTANT = r"C:\Users\you\OneDrive\Desktop\aiWork\assistant"
ASSISTANT_PY = ASSISTANT + r"\.venv\Scripts\python.exe"
ASSISTANT_OWNER = "you@example.com"  # its relay already covers this inbox


def _decode(value: str) -> str:
    out = []
    for text, enc in decode_header(value or ""):
        out.append(text.decode(enc or "utf-8", errors="replace") if isinstance(text, bytes) else text)
    return " ".join(out).strip()


def _plain_body(msg) -> str:
    part = next((p for p in msg.walk() if p.get_content_type() == "text/plain"
                 and "attachment" not in str(p.get("Content-Disposition", ""))), None)
    if part is None:
        return ""
    raw = part.get_payload(decode=True) or b""
    text = raw.decode(part.get_content_charset() or "utf-8", errors="replace")
    keep = []
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        # Stop at the quoted history of a reply. Gmail wraps a long
        # "On <date> <address> wrote:" over two or three lines.
        if ln.startswith(">"):
            break
        if ln.startswith("On ") and any(" ".join(lines[i:i + n]).rstrip().endswith("wrote:") for n in (1, 2, 3)):
            break
        keep.append(ln)
    return "\n".join(keep).strip()


def poll_queue() -> list[dict]:
    """Claim the next @claude request from the aiWork assistant's queue."""
    out = subprocess.run([ASSISTANT_PY, "-B", "remote_bridge.py", "claim", "--agent", "claude"],
                         cwd=ASSISTANT, capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise RuntimeError((out.stderr or out.stdout).strip()[-300:])
    req = json.loads(out.stdout).get("request")
    if not req:
        return []
    return [{"source": "queue", "channel": req["channel"], "id": req["id"], "lease": req["lease"],
             "subject": req["metadata"].get("subject", ""), "text": req["text"]}]


def poll_email(acct, state, baseline=False) -> list[dict]:
    seen_key = f"email{acct['n']}_seen"
    seen = set(state.get(seen_key, []))
    found = []
    conn = imaplib.IMAP4_SSL(acct["host"])
    try:
        conn.login(acct["address"], acct["password"])
        conn.select("INBOX", readonly=True)
        since = (datetime.now() - timedelta(days=2)).strftime("%d-%b-%Y")
        ok, data = conn.uid("search", None, "FROM", f'"{acct["address"]}"', "SINCE", since)
        uids = data[0].split() if ok == "OK" and data and data[0] else []
        for uid in (u.decode() for u in uids):
            if uid in seen:
                continue
            seen.add(uid)
            if baseline:
                continue
            ok, msg_data = conn.uid("fetch", uid, "(BODY.PEEK[])")
            if ok != "OK" or not msg_data or msg_data[0] is None:
                continue
            msg = email.message_from_bytes(msg_data[0][1])
            sender = parseaddr(msg.get("From", ""))[1].lower()
            if sender != acct["address"].lower() or msg.get("X-Claude-Bridge"):
                continue  # only mail you sent yourself, never Claude's own replies
            subject = _decode(msg.get("Subject", ""))
            body = _plain_body(msg)
            # A reply in a thread Claude answered counts even without the tag.
            refs = set((msg.get("In-Reply-To", "") + " " + msg.get("References", "")).split())
            in_thread = bool(refs & set(state.get("claude_sent_ids", [])))
            if not (in_thread or is_for_claude(subject) or is_for_claude(body)):
                continue
            found.append({"source": "email", "account": acct["label"], "address": acct["address"],
                          "subject": strip_tag(subject), "text": strip_tag(body),
                          "message_id_header": msg.get("Message-ID", ""),
                          "time": _decode(msg.get("Date", ""))})
    finally:
        try:
            conn.logout()
        except Exception:
            pass
    state[seen_key] = sorted(seen, key=int)[-500:]
    return found


def main():
    baseline = "--baseline" in sys.argv
    env = load_env()
    state = load_state()
    accounts = [a for a in email_accounts(env) if a["address"].lower() != ASSISTANT_OWNER]
    if not DIRECT_EMAIL_ENABLED:
        accounts = []

    if baseline:
        report = {}
        for a in accounts:
            try:
                poll_email(a, state, baseline=True)
                report[a["label"]] = "ok"
            except Exception as e:
                report[a["label"]] = f"{type(e).__name__}: {e}"
        state["email_ok"] = [a["n"] for a in accounts if report[a["label"]] == "ok"]
        save_state(state)
        print(json.dumps({"email": report}))
        return

    accounts = [a for a in accounts if a["n"] in state.get("email_ok", [])]
    errors = {}
    last_email = 0.0
    while True:
        found = []
        try:
            found += poll_queue()
            errors.pop("queue", None)
        except Exception as e:
            errors["queue"] = errors.get("queue", 0) + 1
            if errors["queue"] == 5:
                print(json.dumps({"source": "bridge_error", "where": "assistant queue", "error": str(e)}))
                return
        if time.time() - last_email >= EMAIL_POLL_SECONDS:
            last_email = time.time()
            for a in accounts:
                key = f"email{a['n']}"
                try:
                    found += poll_email(a, state)
                    errors.pop(key, None)
                except Exception as e:
                    errors[key] = errors.get(key, 0) + 1
                    if errors[key] == 5:
                        try:  # the network may be down for Telegram too; never let the alert kill the listener
                            tg_send(env, f"Claude bridge: can't read {a['label']} inbox ({type(e).__name__}). Still retrying.")
                        except Exception:
                            pass
        save_state(state)
        if found:
            for item in found:
                # Queue requests were already acknowledged on Telegram by the assistant.
                if item["source"] == "email":
                    try:
                        tg_send(env, f"📧 Got your @claude email \"{item['subject'] or '(no subject)'}\", "
                                     "passing it to Claude…")
                    except Exception:
                        pass  # the request still reaches Claude below
                print(json.dumps(item, ensure_ascii=False))
            return
        time.sleep(QUEUE_POLL_SECONDS)


if __name__ == "__main__":
    main()
