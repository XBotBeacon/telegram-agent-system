"""Repeat-counted console summaries. Observations only; no model or Studio calls."""
from collections import Counter
import json


def digest(data):
    lines = [line.strip() for line in str(data.get('console', '')).splitlines() if line.strip()]
    counts = Counter(lines)
    output = ['# Roblox Studio observations', '', 'This report lists captured output. Historical messages and deliberate test errors may appear; no gameplay pass/fail is inferred.', '', '## Captured state', str(data.get('state') or data.get('message') or 'State not supplied.'), '', '## Console']
    if not lines:
        output.append('No console text was returned by this capture.')
    for line, count in counts.most_common(60):
        output.append(f'- {count}x: {line[:700]}')
    if len(counts) > 60:
        output.append(f'{len(counts)-60} additional distinct lines omitted.')
    output += ['', 'For AI debugging hypotheses, explicitly request /roblox explain.']
    if data.get('studios'):
        output += ['', '## Studios', json.dumps(data['studios'], ensure_ascii=False)]
    return '\n'.join(output)
