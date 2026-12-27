"""Bounded, extractive source selection; never generates facts or executes text."""
import re

STOP = frozenset("a an and are as at be by for from i in is it me my of on or that the this to with".split())


def terms(text):
    return set(re.findall(r"[\w-]{2,}", text.casefold())) - STOP


def select(text, query="", budget=12000):
    if budget < 200:
        raise ValueError("Source budget must be at least 200 characters")
    if len(text) <= budget:
        return {"text": text, "original_chars": len(text), "selected_chars": len(text), "omitted": False}
    # Preserve original source order after lexical ranking. Chunk long paragraphs too.
    chunks = []
    chunk_size=max(64,min(1000,budget-200))
    for paragraph in re.split(r"\n(?=\[Page \d+\])|\n\s*\n", text):
        page = re.match(r"\[Page \d+\]", paragraph)
        for start in range(0, len(paragraph), chunk_size):
            part = paragraph[start:start + chunk_size].strip()
            if page and start:
                part = page[0] + ' ' + part
            if part:
                chunks.append(part)
    needles = terms(query)
    ranked = sorted(range(len(chunks)), key=lambda i: (-len(needles & terms(chunks[i])), i))
    chosen, seen, used = [], set(), 0
    allowance = budget - 110
    for i in ranked:
        key = " ".join(chunks[i].casefold().split())
        if key in seen:
            continue
        seen.add(key)
        if used + len(chunks[i]) + 2 <= allowance:
            chosen.append(i)
            used += len(chunks[i]) + 2
    if not chosen:
        content = text[:allowance]
    else:
        content = "\n\n".join(chunks[i] for i in sorted(chosen))
    content = "[Extractive selection: some source text omitted; consult originals for full context.]\n\n" + content
    return {"text": content, "original_chars": len(text), "selected_chars": len(content), "omitted": True}
