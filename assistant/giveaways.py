"""Live giveaway finder (2026-11-10, Andrew).

Every 10 minutes, searches YouTube for streams that are live right now and running a giveaway of real
collectibles (Pokémon / TCG cards, sports cards, silver and coins, sneakers, Funko). Small crowds first.
Texts a picture card for each new one: category · viewers, title, link. Andrew enters himself; nothing here
joins a stream, chats or enters anything.

Whatnot and TikTok Live don't show live shows without signing in, so they aren't searched.
"""
import json
import re
import time
from datetime import datetime
from urllib.parse import urlencode
from urllib.request import Request, urlopen

EVERY_MINUTES = 10
MAX_VIEWERS = 300           # "low amount of people"
MAX_CARDS = 5               # per check, so a burst doesn't flood Telegram
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"

QUERIES = [
    ("Pokémon", "pokemon cards giveaway live"),
    ("Pokémon", "pokemon pack opening giveaway"),
    ("Cards", "sports cards giveaway live"),
    ("Cards", "card break giveaway live"),
    ("Cards", "one piece lorcana tcg giveaway live"),
    ("Silver", "silver giveaway live"),
    ("Silver", "silver coin stacking giveaway live"),
    ("Sneakers", "sneaker giveaway live"),
    ("Funko", "funko pop giveaway live"),
]

GIVE = re.compile(r"give\s?-?aways?|giving away|freebies?", re.I)
GOODS = re.compile(r"pok[eé]mon|\btcg\b|\bcards?\b|\bpacks?\b|booster|\betb\b|slab|\bpsa\b|one piece|lorcana|\bmtg\b|"
                   r"silver|\bcoins?\b|bullion|\bgold\b|\boz\b|sneakers?|jordans?|yeezy|\bnike\b|funko|\bbreaks?\b|whatnot", re.I)
JUNK = re.compile(r"robux|roblox|brainrot|blox|fortnite|v-?bucks|minecraft|\bgta\b|skins?\b|\bcs2\b|csgo|steam|"
                  r"gift ?cards?|nitro|crypto|bitcoin|usdt|airdrop|casino|\bstake\b|promo ?codes?|crowncards|"
                  r"\bcodes?\b|shiny|link trades?|\btrades?\b|\bdlc\b|24/7|\bbot\b|clash|brawl|genshin|"
                  r"pokemon go|pok[eé]mon (scarlet|violet|sword|shield|legends|emerald|champions|home)|nintendo switch|switch 2|free ?fire|\bff\b|valorant|veve|signals|forex|trading|scalp", re.I)


def _get(url):
    req = Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    with urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


def _videos(data):
    stack = [data]
    while stack:
        o = stack.pop()
        if isinstance(o, dict):
            if "videoRenderer" in o:
                yield o["videoRenderer"]
            stack.extend(o.values())
        elif isinstance(o, list):
            stack.extend(o)


def _text(node):
    node = node or {}
    return node.get("simpleText") or "".join(r.get("text", "") for r in node.get("runs", []))


def parse_youtube(html, category):
    m = re.search(r"var ytInitialData = (\{.*?\});</script>", html, re.S)
    if not m:
        return []
    out = []
    for v in _videos(json.loads(m.group(1))):
        if not any("LIVE" in json.dumps(b) for b in v.get("badges", []) + v.get("thumbnailOverlays", [])):
            continue
        watching = _text(v.get("viewCountText"))
        n = re.search(r"([\d,]+)\s+watching", watching)
        out.append({"id": v["videoId"], "category": category, "title": _text(v.get("title")).strip(),
                    "channel": _text(v.get("ownerText")).strip(), "viewers": int(n.group(1).replace(",", "")) if n else 0})
    return out


def wanted(stream):
    t = stream["title"]
    return bool(GIVE.search(t) and GOODS.search(t) and not JUNK.search(t)) and stream["viewers"] <= MAX_VIEWERS


def search(log=None):
    found = {}
    for category, q in QUERIES:
        try:
            html = _get("https://www.youtube.com/results?" + urlencode({"search_query": q, "sp": "EgJAAQ=="}))
        except Exception as exc:
            if log:
                log(f"YouTube search failed for {q!r} ({type(exc).__name__})")
            continue
        for s in parse_youtube(html, category):
            if wanted(s) and s["id"] not in found:
                found[s["id"]] = s
        time.sleep(1)
    return sorted(found.values(), key=lambda s: s["viewers"])


def card(s):
    crowd = f"{s['viewers']} watching" if s["viewers"] else "just started"
    return f"{s['category']} giveaway · {crowd}\n{s['title'][:100]}\nhttps://youtu.be/{s['id']}"


def _quiet(settings):
    try:
        start, end = settings["quiet_hours"]
    except Exception:
        return False
    h = datetime.now(settings.zone).hour
    return h >= start or h < end if start > end else start <= h < end


def collect(settings, store, force=False):
    """Run from the sources loop every couple of seconds; does real work every EVERY_MINUTES."""
    if store.get("giveaways_paused", False) and not force:
        return 0
    last = store.get("giveaways_checked_at", 0) or 0
    if not force and (time.time() - last < EVERY_MINUTES * 60 or _quiet(settings)):
        return 0
    store.set("giveaways_checked_at", time.time())
    store.set("giveaways_checked", datetime.now(settings.zone).strftime("%a %b %d %I:%M %p"))
    streams = search(lambda m: store.log("giveaways", m))
    seen = store.get("giveaways_seen", {}) or {}
    now = time.time()
    new = [s for s in streams if s["id"] not in seen]
    for s in new[:MAX_CARDS]:
        seen[s["id"]] = now
        store.enqueue("outbox", f"giveaway:{s['id']}",
                      {"photo": f"https://i.ytimg.com/vi/{s['id']}/hqdefault.jpg", "caption": card(s)})
    store.set("giveaways_seen", {k: v for k, v in seen.items() if now - v < 3 * 86400})
    store.set("giveaways_last", {"live": len(streams), "sent": min(len(new), MAX_CARDS)})
    return min(len(new), MAX_CARDS)


def command(engine, arg):
    db, arg = engine.db, (arg or "").strip().lower()
    if arg in ("off", "stop", "pause"):
        db.set("giveaways_paused", True)
        return "Giveaway alerts paused. /giveaways on to turn them back on."
    if arg in ("on", "start", "resume"):
        db.set("giveaways_paused", False)
        return f"Giveaway alerts on. I check YouTube live every {EVERY_MINUTES} min."
    if arg == "now":
        sent = collect(engine.s, db, force=True)
        last = db.get("giveaways_last", {}) or {}
        return f"Checked now: {last.get('live', 0)} live giveaways with ≤{MAX_VIEWERS} watching, {sent} new sent."
    last = db.get("giveaways_last", {}) or {}
    state = "paused" if db.get("giveaways_paused", False) else f"on, every {EVERY_MINUTES} min (not during quiet hours)"
    return (f"Giveaway alerts: {state}.\nLast check: {db.get('giveaways_checked', 'never')}, "
            f"{last.get('live', 0)} live, {last.get('sent', 0)} new sent.\n"
            "Searches YouTube live for Pokémon/TCG, sports cards, silver, sneakers and Funko giveaways.\n"
            "/giveaways now · /giveaways off · /giveaways on")
