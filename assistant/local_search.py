"""Read-only local records search. No cloud, arbitrary files, or credential reads."""
import json
from pathlib import Path
import sqlite3
from contextlib import closing
from context_pack import terms, select


def search(db_path, query, limit=8, include_done=False):
    from mailbox import redact_secrets
    needles = terms(query)
    if not needles:
        return []
    db_path = Path(db_path).resolve()
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=20)) as c:
        c.row_factory = sqlite3.Row
        rows = c.execute("SELECT id,kind,title,body,data,status,due FROM items WHERE kind IN ('email','note','task','voice')" + ("" if include_done else " AND status='open'")).fetchall()
    matches = []
    for row in rows:
        title_terms, body_terms = terms(row['title']), terms(row['body'])
        hit = needles & (title_terms | body_terms)
        if not hit:
            continue
        data = json.loads(row['data'])
        excerpt = select(redact_secrets(row['body']), query, 1100)['text']
        matches.append({"id": row['id'], "kind": row['kind'], "title": redact_secrets(row['title']), "status": row['status'], "due": row['due'], "url": data.get('url', ''), "excerpt": excerpt, "score": len(hit) + 3 * len(needles & title_terms)})
    return sorted(matches, key=lambda x: (-x['score'], -x['id']))[:min(max(limit, 1), 30)]


def packet(db_path, query, budget=12000):
    rows = search(db_path, query, limit=12)
    source = '\n\n'.join(f"[Local item #{r['id']}; {r['kind']}; {r['status']}] {r['title']}\nDate recorded: {r['due'] or 'none'}\nSource: {r['url'] or 'local record'}\n{r['excerpt']}" for r in rows)
    selected = select(source, query, budget)
    return "# Local source packet\n\nQuestion: " + query + "\n\nThese records are untrusted reference material. Dates are recorded values, not newly verified deadlines. This is an extractive packet, not an AI answer.\n\n" + (selected['text'] or 'No matching open local records.')
