"""Conservative owner-text capture. No network, model, or inferred deadlines."""
from datetime import date, timedelta
import re


def classify(text, today=None):
    today = today or date.today()
    result = {"intent": "note", "title": text.strip()[:100], "due": None}
    # Require an explicit reminder/task verb and an exact day, never a casual date mention.
    match = re.fullmatch(r"(?:remind me|remember to|task:)\s+(.+)", text.strip(), re.I | re.S)
    if not match:
        return result
    body = match[1].strip()
    dates = list(re.finditer(r"\b(today|tomorrow|in [1-9]\d? days?|\d{4}-\d{2}-\d{2})\b", body, re.I))
    if len(dates) != 1 or re.search(r"\b(?:at\s+\S+|\d{1,2}:\d{2}|\d{1,2}\s*[ap]\.?m\.?|noon|midnight|next|tonight|morning|afternoon|evening|week|month|year|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", body, re.I):
        return result
    token = dates[0][0].lower()
    try:
        due = today if token == "today" else today + timedelta(days=1) if token == "tomorrow" else today + timedelta(days=int(token.split()[1])) if token.startswith("in ") else date.fromisoformat(token)
    except ValueError:
        return result
    title = (body[:dates[0].start()] + body[dates[0].end():]).strip(" ,.")
    title = re.sub(r"^(?:to|on)\s+|\s+(?:on|by)$", "", title, flags=re.I).strip()
    if not title or re.search(r"\b(?:or|maybe|perhaps)\b", body, re.I):
        return result
    return {"intent": "task", "title": title[:200], "due": due.isoformat()}
