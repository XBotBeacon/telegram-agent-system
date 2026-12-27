"""Persistent feature switches shared by worker, dashboard and Codex bridges."""
import time

FEATURES = {
    "telegram_inbox": ("Telegram inbox", "Listen for your private messages and attachments."),
    "notifications": ("Telegram notifications", "Deliver queued replies, documents and alerts."),
    "chat_relay": ("@anderdingus assistant", "Local Qwen answers @anderdingus and hands big jobs to Codex or Claude. /codex goes straight to Codex."),
    "email_relay": ("Email requests", "Python recognizes @anderdingus or @claude in your new self-sent email subject or fresh body."),
    "claude_relay": ("Talk to Claude here", "@claude or /claude on Telegram or in a self-sent email queues your request for the open Claude chat."),
    "personal_mail": ("Personal college email", "Local Gmail connection preferred; connected-app fallback while local sign-in is pending."),
    "school_mail": ("School email", "Check your school inbox every ten minutes."),
    "mail_review": ("Local email sorting", "Python rules sort mail and extract evidence and dates without AI."),
    "morning": ("Morning briefing", "One briefing at 7:00 AM Pacific."),
    "followup": ("Evening follow-ups", "One follow-up digest at 5:00 PM Pacific."),
    "reminders": ("Due task reminders", "Daily reminders during daytime hours."),
    "news": ("News monitoring", "Refresh configured RSS feeds hourly."),
    "calendar": ("Google Calendar", "Read your agenda and process your explicit /calendar requests."),
    "voice": ("Voice notes", "Transcribe your Telegram audio on this PC."),
    "documents": ("Document creation", "Create Markdown, Word and PDF when requested."),
    "roblox": ("Roblox tools", "Run diagnostics or make plans when requested; playtest only on command."),
}

def enabled(db, key):
    if key not in FEATURES: raise ValueError("Unknown feature")
    return db.get("feature:" + key, True) is True

def set_enabled(db, key, value):
    if key not in FEATURES or type(value) is not bool: raise ValueError("Invalid feature switch")
    db.set("feature:" + key, value)
    db.log("switch", key + (" enabled" if value else " paused"))

def record(db, key, state="ready", error=None):
    db.set("feature_health:" + key, {"state": state, "at": time.time(), "error": error})

def snapshot(db):
    return [{"key": k, "title": title, "description": description, "enabled": enabled(db, k),
             "health": db.get("feature_health:" + k, {})} for k, (title, description) in FEATURES.items()]
