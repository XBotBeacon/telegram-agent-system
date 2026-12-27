"""Used upgrade-parts finder for Andrew's BMW M340i (G20, B58). Added by Claude 2026-11-07, rebuilt 2026-11-08
after Andrew's feedback: search for the NAMED upgrades he would buy (turbo kits, AA downpipe, BC coilovers, CSL
taillights, carbon buckets...), never OEM replacement bits or half-parts. No AI calls.

Every 4 hours it mass-searches used listings for each item on WATCH:
  - eBay (official Browse API; EBAY_CLIENT_ID / EBAY_CLIENT_SECRET in .env or ~/agent_os/.env), one search per item
  - Craigslist auto parts in Las Vegas, LA, OC, Inland Empire, San Diego, Phoenix (broad search, then matched to WATCH)
  - SupraMKV Members Marketplace (B58 parts; matched to WATCH)
Bimmerpost, Bimmerforums, Reddit and Facebook Marketplace block automated reading.

Each new hit is texted as a picture card: picture, short name, price, link. Quiet hours hold cards until morning.
Nothing is sent when nothing new turns up.

/parts          what it watches, last check, recent finds
/parts now      search right away
"""
import base64
from datetime import datetime, timezone
import html
import json
import re
import time
from urllib.parse import quote_plus, urlencode
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
EVERY_HOURS = 4
FRESH_DAYS = 3
MAX_CARDS = 10        # picture cards per check; the rest wait for the next one

# What Andrew would actually buy. (short name, eBay search, words the title must have, fit rule, min price)
#   need: every group must match at least one of its words
#   fit:  "car" = says G20 / M340i / 340i(no other chassis); "b58" = also B58 (not Supra/Z4-only);
#         "g80" = also G80 M3 parts that bolt on (CSL lights, M carbon buckets); "any" = universal (seats)
WATCH = [
    # turbo / engine
    ("Top-mount turbo kit", "B58 top mount", [("top mount", "top-mount", "topmount")], "b58", 800),
    ("Pure Turbos upgrade", "Pure turbo B58", [("pure 800", "pure turbo", "pure stage")], "b58", 500),
    ("VTT turbo", "VTT B58 turbo", [("vtt", "vargas")], "b58", 500),
    ("Upgraded turbo kit", "B58 turbo", [("turbo kit", "turbo upgrade", "upgraded turbo", "hybrid turbo", "big turbo")], "b58", 600),
    ("AA downpipe", "Active Autowerke BMW", [("active autowerke", "aa "), ("downpipe", "down pipe")], "car", 150),
    ("Downpipe", "B58 downpipe", [("downpipe", "down pipe")], "car", 150),
    ("Charge pipe / intercooler", "B58 charge pipe", [("charge pipe", "chargepipe", "intercooler", "heat exchanger")], "b58", 100),
    ("Intake", "B58 intake", [("eventuri", "dinan", "afe", "bms", "mst", "intake")], "car", 150),
    ("Port injection / fuel", "B58 port injection", [("port injection", "flex fuel", "pi kit", "dorch", "fuel pump upgrade", "lpfp")], "b58", 200),
    # exhaust
    ("Akrapovic exhaust", "Akrapovic BMW", [("akrapovic",)], "car", 400),
    ("Cat-back exhaust", "BMW G20 exhaust", [("catback", "cat-back", "cat back", "valved", "eisenmann", "remus", "milltek",
                                                          "armytrix", "valvetronic", "awe", "dinan exhaust", "m performance exhaust")], "car", 300),
    ("Carbon / M Performance tips", "BMW G20 exhaust tips", [("tip",), ("carbon", "m performance", "akrapovic", "titanium")], "car", 60),
    # suspension / brakes
    ("BC Racing coilovers", "BC Racing BMW", [("bc racing", "bc br", "br series")], "car", 300),
    ("Coilovers", "G20 coilovers", [("coilover", "coil over", "coil-over")], "car", 350),
    ("Lowering springs", "BMW G20 springs", [("spring",), ("lowering", "h&r", "eibach", "swift", "m performance", "dinan", "vogtland")], "car", 80),
    ("Sway bars", "BMW G20 sway bar", [("sway bar", "swaybar", "anti-roll")], "car", 100),
    ("Big brake kit", "BMW G20 brake kit", [("big brake", "brake kit", "bbk", "6 piston", "6-piston"), ("kit", "set", "front", "pair")], "car", 600),
    # wheels
    ("Forged / aftermarket wheels", "BMW G20 wheels", [("forged", "bbs", "apex", "hre", "vorsteiner", "volk", "rays", "te37",
                                                                  "advan", "enkei", "vossen", "titan 7", "neuspeed", "avant garde")], "car", 600),
    ("Forged / aftermarket wheels", "BMW 5x112 forged wheels", [("forged", "bbs", "apex", "hre", "vorsteiner", "volk", "rays", "te37",
                                                                  "advan", "enkei", "vossen", "titan 7", "neuspeed", "avant garde")], "car", 600),
    ("M Performance wheels", "BMW M340i wheels", [("795m", "794m", "796m", "m performance"), ("wheel", "rim")], "car", 600),
    # aero / exterior
    ("CSL taillights", "BMW CSL taillights G20 G80", [("csl",), ("tail", "laser")], "g80", 300),
    ("Carbon diffuser", "BMW G20 diffuser", [("diffuser",), ("carbon", "m performance", "aero")], "car", 120),
    ("Carbon front lip", "BMW G20 front lip", [("front lip", "splitter", "front spoiler", "front bumper lip", "chin"), ("carbon", "m performance", "aero")], "car", 120),
    ("Carbon side skirts", "BMW G20 side skirts", [("skirt",), ("carbon", "m performance")], "car", 150),
    ("Carbon trunk spoiler", "BMW G20 spoiler", [("spoiler", "wing", "ducktail"), ("carbon", "m performance", "cs style")], "car", 80),
    ("Carbon mirror caps", "BMW G20 mirror", [("mirror",), ("carbon", "m performance")], "car", 80),
    ("M Performance / carbon wheel", "BMW G20 steering wheel", [("steering wheel",), ("m performance", "carbon", "alcantara")], "car", 200),
    # seats: removed 2026-12-12 (Andrew: no more racing-seat alerts)
]
CAR = ("g20", "g21", "m340", "340i", "330i")
OTHER_CAR = ("supra", "a90", "a91", "z4", "g29", "x3", "x4", "x5", "toyota", "f30", "f31", "f32", "f33", "f36", "g30", "g05",
             "f80", "e90", "g42", "g22", "g26", "f87")
SKIP = ("for parts", "not working", "broken", "damaged", "core only", "cracked", "bracket only", "mount only", "sticker", "decal",
        "keychain", "wanted", "wtb", "iso ", "looking for", "replica", "diecast", "die-cast", "1:18", "1:24", "model car",
        "emblem", "cover only", "hardware only", "gasket", "bolt", "clip", "screw", "sensor", "harness", "bushing only",
        "insert", "cushion", "bolster", "backrest", "seat cover", "cover set", "slider", "seat rail", "trunk lid", "lid shell",
        "porsche", "ferrari", "lamborghini", "corvette", "maserati", "mercedes", "audi", "alfa romeo", "cupra", "wrx", "subaru")
HALF = ("left ", "right ", "driver side", "passenger side", " lh ", " rh ", "inner ", "outer ", "single ", "1pc", "(1)", "qty 1",
        "front rim", "rear rim", "rear strut", "front strut", " only ")
OEM_JUNK = ("oem", "genuine", "factory")          # stock replacement parts, unless it is a named upgrade
OEM_OK = ("m performance", "csl", "carbon", "795m", "794m", "796m", "m carbon")

CRAIGSLIST = ["lasvegas", "losangeles", "orangecounty", "inlandempire", "sandiego", "phoenix"]
CL_QUERIES = ["m340i", "340i g20", "bmw g20", "b58"]
SUPRAMKV = "https://www.supramkv.com/forums/members-marketplace.47/index.rss"


def keys(settings):
    clean = lambda v: re.sub(r"^\s*<[^>]*>\s*", "", v or "").strip().strip("\"'").strip()
    return clean(settings.env.get("EBAY_CLIENT_ID", "")), clean(settings.env.get("EBAY_CLIENT_SECRET", ""))


def _get(url, headers=None, timeout=25):
    req = Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US", **(headers or {})})
    with urlopen(req, timeout=timeout) as r:
        return r.read(3_000_000).decode("utf-8", "replace")


# ---------- matching ----------

def fits(title, fit):
    t = title.lower()
    other = any(re.search(r"\b" + w + r"\b", t) for w in OTHER_CAR)
    if fit == "any":
        return True
    if any(w in t for w in ("g20", "g21", "m340")):
        return True
    if fit == "g80" and any(re.search(r"\b" + w + r"\b", t) for w in ("g80", "g82", "m3", "m4", "csl")):
        return True
    if any(w in t for w in CAR):
        return not other
    if fit == "b58" and "b58" in t:
        return not other
    return False


def match(title, price):
    """Short name of the WATCH item this listing is, or None (OEM junk, half a part, wrong car, accessories)."""
    t = " " + title.lower().replace("-", " ").replace("/", " ") + " "
    raw = " " + title.lower() + " "
    if not price or price > 15000 or any(w in raw for w in SKIP):
        return None
    for name, _q, need, fit, floor in WATCH:
        if all(any(w in raw or w in t for w in group) for group in need):
            if price < floor or not fits(title, fit):
                continue
            if any(w in t for w in HALF) or re.search(r"(one|1|single) (wheel|rim)(?!s)", t):
                continue                                 # half a taillight, one caliper, one skirt...
            if any(re.search(r"\b" + w + r"\b", t) for w in OEM_JUNK) and not any(w in t for w in OEM_OK) \
                    and not any(w in name.lower() for w in ("turbo", "seat")):
                continue
            return name
    return None


def price_in(text):
    m = re.search(r"\$\s?(\d{1,3}(?:,\d{3})+|\d{2,6})(?:\.\d\d)?(?!\d)", text or "")
    return float(m.group(1).replace(",", "")) if m else None


# ---------- sources ----------

def _ebay_token(cid, secret):
    auth = base64.b64encode(f"{cid}:{secret}".encode()).decode()
    body = urlencode({"grant_type": "client_credentials", "scope": "https://api.ebay.com/oauth/api_scope"}).encode()
    req = Request("https://api.ebay.com/identity/v1/oauth2/token", data=body,
                  headers={"Authorization": "Basic " + auth, "Content-Type": "application/x-www-form-urlencoded"})
    try:
        with urlopen(req, timeout=20) as r:
            return json.load(r)["access_token"]
    except Exception as exc:
        raise RuntimeError(f"eBay sign-in failed ({type(exc).__name__}); check EBAY_CLIENT_ID / EBAY_CLIENT_SECRET") from None


def ebay(settings, log):
    cid, secret = keys(settings)
    if not (cid and secret):
        return []
    token = _ebay_token(cid, secret)
    out = []
    for _name, q, *_ in WATCH:
        params = {"q": q, "category_ids": "6030", "limit": 100, "sort": "newlyListed",
                  "filter": "conditions:{USED},priceCurrency:USD,deliveryCountry:US,buyingOptions:{FIXED_PRICE|BEST_OFFER}"}
        try:
            data = json.loads(_get("https://api.ebay.com/buy/browse/v1/item_summary/search?" + urlencode(params),
                                   {"Authorization": "Bearer " + token, "X-EBAY-C-MARKETPLACE-ID": "EBAY_US"}))
        except Exception as exc:
            log(f"eBay '{q}' failed ({type(exc).__name__})")
            continue
        for it in data.get("itemSummaries") or []:
            try:
                price = float(it["price"]["value"])
            except (KeyError, TypeError, ValueError):
                continue
            loc = it.get("itemLocation") or {}
            out.append({"id": "ebay:" + str(it.get("itemId")), "site": "eBay", "title": it.get("title", ""), "price": price,
                        "url": it.get("itemWebUrl", ""), "photo": (it.get("image") or {}).get("imageUrl", ""),
                        "posted": it.get("itemCreationDate") or it.get("itemOriginDate"),
                        "where": ", ".join(x for x in (loc.get("city"), loc.get("stateOrProvince")) if x)})
    return out


def parse_craigslist(page, city):
    out = []
    for m in re.finditer(r'<li class="cl-static-search-result" title="([^"]*)">\s*<a href="([^"]+)">(.*?)</li>', page, re.S):
        title, url, inner = html.unescape(m.group(1)), m.group(2), m.group(3)
        price = price_in(re.search(r'<div class="price">([^<]*)', inner).group(1)) if '<div class="price">' in inner else None
        where = re.search(r'<div class="location">\s*([^<]*?)\s*</div>', inner)
        out.append({"id": "cl:" + url.rstrip("/").rsplit("/", 1)[-1], "site": "Craigslist", "title": title, "price": price,
                    "url": url, "photo": "", "posted": None, "where": html.unescape(where.group(1)) if where else city})
    return out


def craigslist(log):
    out, seen = [], set()
    for city in CRAIGSLIST:
        for q in CL_QUERIES:
            try:
                page = _get(f"https://{city}.craigslist.org/search/pta?query={quote_plus(q)}")
            except Exception as exc:
                log(f"Craigslist {city} failed ({type(exc).__name__})")
                break
            for it in parse_craigslist(page, city):
                if it["id"] not in seen:
                    seen.add(it["id"]); out.append(it)
            time.sleep(1.5)
    return out


def parse_rss(text, site):
    out = []
    for e in ET.fromstring(text).findall(".//item"):
        raw = e.findtext("{http://purl.org/rss/1.0/modules/content/}encoded") or e.findtext("description") or ""
        img = re.search(r'<img[^>]+src="(https://[^"]+)"', html.unescape(raw))
        body = re.sub(r"<[^>]+>", " ", html.unescape(raw))
        title = html.unescape(e.findtext("title") or "")
        link = (e.findtext("link") or "").strip()
        out.append({"id": "rss:" + link, "site": site, "title": title, "text": body[:300],
                    "price": price_in(title) or price_in(body[:1500]), "url": link,
                    "photo": img.group(1) if img else "", "posted": e.findtext("pubDate"), "where": ""})
    return out


def supramkv(log):
    try:
        return parse_rss(_get(SUPRAMKV), "SupraMKV")
    except Exception as exc:
        log(f"SupraMKV failed ({type(exc).__name__})")
        return []


# ---------- deciding what is new ----------

def _age_days(posted, now):
    if not posted:
        return None
    try:
        if "," in posted:
            from email.utils import parsedate_to_datetime
            dt = parsedate_to_datetime(posted)
        else:
            dt = datetime.fromisoformat(posted.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (now - dt).total_seconds() / 86400
    except (TypeError, ValueError):
        return None


def find_hits(listings, now=None, first_seen=None):
    """Pure: listings that are a WATCH item and were listed in the last few days, cheapest first per item."""
    now = now or datetime.now(timezone.utc)
    first_seen = first_seen or {}
    hits, ids = [], set()
    for it in listings:
        name = match(it["title"], it["price"]) or (it.get("text") and match(it["title"] + " " + it["text"][:150], it["price"]))
        if not name or it["id"] in ids:
            continue
        age = _age_days(it.get("posted"), now)
        if age is None:
            age = (now.timestamp() - first_seen.get(it["id"], now.timestamp())) / 86400
        if age <= FRESH_DAYS:
            ids.add(it["id"])
            hits.append({**it, "name": name})
    hits.sort(key=lambda h: (h["name"], h["price"]))
    return hits


def _quiet(settings):
    try:
        start, end = settings["quiet_hours"]
    except Exception:
        return False
    h = datetime.now(settings.zone).hour
    return h >= start or h < end if start > end else start <= h < end


def collect(settings, store, force=False):
    last = store.get("parts_checked_at", 0) or 0
    if not force and time.time() - last < EVERY_HOURS * 3600:
        _push(settings, store)
        return 0
    store.set("parts_checked_at", time.time())
    store.set("parts_checked", datetime.now(settings.zone).strftime("%a %b %d %I:%M %p"))
    log = lambda m: store.log("parts", m)
    listings = []
    for name, fn in (("eBay", lambda: ebay(settings, log)), ("Craigslist", lambda: craigslist(log)), ("SupraMKV", lambda: supramkv(log))):
        try:
            listings += fn()
        except Exception as exc:
            log(f"{name}: {exc}")
    seen = store.get("parts_seen", {}) or {}
    now_ts = time.time()
    first_run = not seen
    for it in listings:                                   # undated listings are new from first sight; first run only learns
        seen.setdefault(it["id"], now_ts - (FRESH_DAYS + 1) * 86400 if first_run else now_ts)
    store.set("parts_seen", {k: v for k, v in seen.items() if now_ts - v < 60 * 86400})
    hits = find_hits(listings, first_seen=seen)
    unsent = store.get("parts_unsent", []) or []
    found = 0
    for h in hits:
        source = "partfind:" + h["id"]
        if store.item(source):
            continue
        store.put(source, "part_find", h["title"][:200], "",
                  {k: h.get(k) for k in ("name", "site", "price", "url", "photo", "where")}, "parts", 0)
        unsent.append(source)
        found += 1
    store.set("parts_unsent", unsent)
    store.set("parts_last_counts", {"listings": len(listings), "hits": len(hits)})
    log(f"Read {len(listings)} listings, {len(hits)} watched upgrades listed lately, {found} new")
    _push(settings, store)
    return found


# Rough going rate for each item USED (Claude's estimate from typical listings, Nov 2026). Used for the verdict only.
FAIR_USED = {
    "Top-mount turbo kit": 4000, "Pure Turbos upgrade": 2200, "VTT turbo": 2200, "Upgraded turbo kit": 2500,
    "AA downpipe": 450, "Downpipe": 400, "Charge pipe / intercooler": 350, "Intake": 400, "Port injection / fuel": 900,
    "Akrapovic exhaust": 1800, "Cat-back exhaust": 1000, "Carbon / M Performance tips": 120,
    "BC Racing coilovers": 700, "Coilovers": 1000, "Lowering springs": 180, "Sway bars": 300, "Big brake kit": 2200,
    "Forged / aftermarket wheels": 2500, "M Performance wheels": 2000, "CSL taillights": 1500,
    "Carbon diffuser": 200, "Carbon front lip": 220, "Carbon side skirts": 280, "Carbon trunk spoiler": 120,
    "Carbon mirror caps": 180, "M Performance / carbon wheel": 900, "M carbon bucket seats": 6000, "Recaro / Bride buckets": 1800,
}


def verdict(name, price):
    """'Good deal' / 'Fair price' / 'Not worth it' against the usual used price for that item."""
    fair = FAIR_USED.get(name.replace(" (example)", ""))
    if not fair:
        return ""
    word = "Good deal" if price <= fair * 0.75 else "Fair price" if price <= fair * 1.1 else "Not worth it"
    return f"{word} (usually ~${fair:,} used)"


def card(r):
    """Picture card text: short name, price, verdict, link (plus where, when it isn't eBay)."""
    d = r["data"]
    site = "" if d.get("site") == "eBay" else f" · {d['site']}" + (f", {d['where']}" if d.get("where") else "")
    v = verdict(d["name"], d["price"])
    return f"{d['name']} · ${d['price']:,.0f}{site}" + (f"\n{v}" if v else "") + f"\n{d['url']}"


def send_everything_now(settings, store):
    """One-off: card every watched upgrade listed right now, whatever its age (Andrew asked for this once,
    2026-11-08, to see the whole market). Later checks keep the 3-day rule and skip what was sent here."""
    log = lambda m: store.log("parts", m)
    listings = []
    for fn in (lambda: ebay(settings, log), lambda: craigslist(log), lambda: supramkv(log)):
        try:
            listings += fn()
        except Exception as exc:
            log(f"send-all source failed: {exc}")
    hits, ids = [], set()
    for it in listings:
        name = match(it["title"], it["price"])
        if name and it["id"] not in ids:
            ids.add(it["id"]); hits.append({**it, "name": name})
    hits.sort(key=lambda h: (h["name"], h["price"]))
    sent = 0
    for h in hits:
        source = "partfind:" + h["id"]
        if not store.item(source):
            store.put(source, "part_find", h["title"][:200], "",
                      {k: h.get(k) for k in ("name", "site", "price", "url", "photo", "where")}, "parts", 0)
        r = store.item(source)
        payload = {"photo": h["photo"], "caption": card(r)} if h.get("photo") else {"text": card(r)}
        store.enqueue("outbox", source + ":all", payload)
        sent += 1
    log(f"Sent everything listed now: {sent} cards from {len(listings)} listings")
    return sent, len(listings)


def _push(settings, store):
    unsent = store.get("parts_unsent", []) or []
    if not unsent or _quiet(settings):
        return
    send, rest = unsent[:MAX_CARDS], unsent[MAX_CARDS:]
    for source in send:
        r = store.item(source)
        if not r:
            continue
        d = r["data"]
        payload = {"photo": d["photo"], "caption": card(r)} if d.get("photo") else {"text": card(r)}
        store.enqueue("outbox", source, payload)
    store.set("parts_unsent", rest)


def brief_lines(store):
    fresh = [r for r in store.items("part_find", limit=50) if time.time() - r["created"] < 26 * 3600]
    if not fresh:
        return []
    return ["\nUpgrade parts found (used)"] + ["• " + card(r).replace("\n", "\n  ") for r in fresh[:8]]


def command(engine, arg):
    cid, secret = keys(engine.s)
    lines = []
    if arg.strip() == "all":
        n, total = send_everything_now(engine.s, engine.db)
        return f"Sending {n} cards: every watched upgrade listed right now ({total} listings read). After this, only new ones (3 days)."
    if arg.strip() == "now":
        n = collect(engine.s, engine.db, force=True)
        c = engine.db.get("parts_last_counts", {}) or {}
        lines.append(f"Searched just now: {c.get('listings', 0)} listings, {n} new find{'s' if n != 1 else ''}.")
    else:
        lines.append(f"Last check: {engine.db.get('parts_checked', 'not yet')} (every {EVERY_HOURS} h). /parts now searches right away.")
    lines.append("Sources: " + ("eBay, " if cid and secret else "") + "Craigslist (LV, LA, OC, IE, SD, PHX), SupraMKV")
    lines.append("Watching: " + ", ".join(w[0] for w in WATCH))
    recent = [r for r in engine.db.items("part_find", limit=50) if time.time() - r["created"] < 3 * 86400]
    if recent:
        lines.append("\nFound in the last 3 days")
        lines += [card(r) for r in recent[:12]]
    return "\n".join(lines)
