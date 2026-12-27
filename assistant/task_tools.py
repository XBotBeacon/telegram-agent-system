"""Deterministic checklists and exact-ID completion helpers."""
import re


def checklist(store):
    rows = [r for r in store.items(limit=10000, status='open') if r['kind'] == 'task' or (r['kind'] == 'email' and r['category'] in ('action', 'school') and r['priority'] >= 2)]
    rows.sort(key=lambda r: (r['due'] is None, r['due'] or '', -r['priority'], r['id']))
    lines = ['# Open follow-up checklist', '', 'Recorded dates may need checking against the original source.']
    for r in rows:
        lines.append(f"- [ ] #{r['id']} {r['title']}" + (f" — {r['due']}" if r['due'] else ''))
        url = r['data'].get('url', '')
        if url:
            lines.append('  Source: ' + url)
    return '\n'.join(lines) if rows else 'No open follow-ups.'


def complete_ids(store, argument):
    if not re.fullmatch(r'\s*\d+(?:[\s,]+\d+)*\s*', argument):
        raise ValueError('Use /done ID or /done ID1 ID2 ID3 (exact item numbers).')
    ids = list(dict.fromkeys(map(int, re.findall(r'\d+', argument))))
    # Validate the whole set before changing any records.
    with store.connect() as c:
        c.execute('BEGIN IMMEDIATE')
        rows = [c.execute('SELECT id,status FROM items WHERE id=?', (i,)).fetchone() for i in ids]
        if any(r is None for r in rows):
            raise ValueError('An item number was not found; nothing was changed.')
        import time
        for i in ids:
            c.execute("UPDATE items SET status='done',updated=? WHERE id=?", (time.time(), i))
    return ids
