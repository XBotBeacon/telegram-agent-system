"""
Send Claude's answer back.

  python reply.py queue <file> --id ID --lease LEASE   (requests claimed from the assistant)
  python reply.py telegram <file> [--reply-to MESSAGE_ID]
  python reply.py email <file> --account-address ADDR --subject SUBJ [--in-reply-to MSGID]

Email replies go from your own inbox to itself, threaded under the original,
and a short heads-up also goes to Telegram.
"""
import os
import smtplib
import subprocess
import sys
from email.message import EmailMessage
from email.utils import make_msgid

from common import email_accounts, load_env, load_state, save_state, tg_send

ASSISTANT = r"C:\Users\you\OneDrive\Desktop\aiWork\assistant"


def arg(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


def main():
    channel, path = sys.argv[1], sys.argv[2]
    with open(path, encoding="utf-8") as f:
        body = f.read().strip()
    env = load_env()

    if channel == "queue":
        # Telegram/dashboard/personal-Gmail requests: the assistant delivers the reply.
        rid, lease = arg("--id"), arg("--lease")
        target = os.path.join(ASSISTANT, "state", f"claude-reply-{rid}.txt")
        with open(target, "w", encoding="utf-8") as f:
            f.write(body)
        out = subprocess.run([ASSISTANT + r"\.venv\Scripts\python.exe", "-B", "remote_bridge.py", "complete",
                              "--id", rid, "--lease", lease, "--reply-file", target],
                             cwd=ASSISTANT, capture_output=True, text=True, timeout=60)
        print(out.stdout.strip() or out.stderr.strip()[-300:])
        return

    if channel == "telegram":
        reply_to = arg("--reply-to")
        ok = tg_send(env, "🤖 " + body, reply_to=int(reply_to) if reply_to else None)
        print("ok" if ok else "telegram send failed")
        return

    addr = arg("--account-address")
    acct = next(a for a in email_accounts(env) if a["address"].lower() == addr.lower())
    subject = arg("--subject", "") or "your message"
    msg = EmailMessage()
    msg["From"] = msg["To"] = acct["address"]
    msg["Subject"] = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    if arg("--in-reply-to"):
        msg["In-Reply-To"] = msg["References"] = arg("--in-reply-to")
    msg["X-Claude-Bridge"] = "reply"  # inbox.py skips these so replies never loop
    # Remember our Message-ID so a reply to this email reaches Claude untagged.
    msg["Message-ID"] = make_msgid(domain=acct["address"].split("@")[1])
    state = load_state()
    state["claude_sent_ids"] = (state.get("claude_sent_ids", []) + [msg["Message-ID"]])[-200:]
    save_state(state)
    msg.set_content(body + "\n\n— Claude (reply to this and tag me again to keep going)")
    for path in [a for i, a in enumerate(sys.argv) if i and sys.argv[i - 1] == "--attach"]:
        import mimetypes
        ctype = (mimetypes.guess_type(path)[0] or "application/octet-stream").split("/", 1)
        with open(path, "rb") as f:
            msg.add_attachment(f.read(), maintype=ctype[0], subtype=ctype[1], filename=os.path.basename(path))
    smtp_host = acct["host"].replace("imap.", "smtp.", 1)
    with smtplib.SMTP_SSL(smtp_host, 465, timeout=30) as s:
        s.login(acct["address"], acct["password"])
        s.send_message(msg)
    tg_send(env, f"📧 Replied to your email \"{subject}\" in {acct['label']}.")
    print("ok")


if __name__ == "__main__":
    main()
