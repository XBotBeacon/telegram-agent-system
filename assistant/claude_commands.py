"""Business and planning commands (added by Claude, 2026-10-24). No AI calls.

/deals            run saved car searches (Auto.dev, one API call per search)
/deals add Make Model [2005-2011] [max 12000] [under 12]   save a search
/deals list | /deals remove N
/resell           reselling pipeline from agent_os: incoming, listed, profit
/pool             today's pool route, MRR, and who hasn't paid this month
/pool paid Name   mark a customer paid for the current month
/deadlines        everything due in the next 30 days, with days left
/scholarship      Andrew's emailed tracker (state/scholarship_tracker.xlsx), read-only
Also feeds the morning brief: sectioned news (World, Greece, Las Vegas),
deadlines, scholarships and today's pool stops.
"""
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import statistics
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET

COMMANDS = ("/deals", "/resell", "/pool", "/deadlines", "/scholarship", "/scholarships", "/parts", "/giveaways")
HELP_LINES = """/deals - run saved car searches (/deals add Lexus GS 300 2005-2011 max 9000)
/parts - used M340i parts deals on eBay (/parts now to search right away)
/giveaways - live collectible giveaways with small crowds (/giveaways now, off, on)
/resell - reselling: incoming, listed, profit so far
/pool - today's pool route and who hasn't paid (/pool paid Maria)
/deadlines - everything due in the next 30 days, with days left
/scholarship - your scholarship tracker by deadline (/scholarship easy, /scholarship find word)"""

# Brief news, by section. Checked 2026-10-24; greekreporter and ekathimerini block bots (403).
NEWS_SECTIONS = {
    "World": ["https://feeds.bbci.co.uk/news/world/rss.xml", "https://feeds.npr.org/1004/rss.xml"],
    "Greece": ["https://www.keeptalkinggreece.com/feed/", "https://www.tovima.com/category/politics/feed/",
               "https://www.tovima.com/category/society/feed/"],
    "Las Vegas": ["https://www.reviewjournal.com/feed/", "https://news3lv.com/news/local.rss",
                  "https://lasvegassun.com/feeds/headlines/all/"],
}
AGENT_OS_DB = Path("C:/Users/you/OneDrive/Desktop/agent_os/data/agent_os.db")
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def run(engine, cmd, arg):
    cmd = "/scholarship" if cmd == "/scholarships" else cmd
    if cmd == "/parts":
        import parts
        return parts.command(engine, arg)
    if cmd == "/giveaways":
        import giveaways
        return giveaways.command(engine, arg)
    return {"/deals": deals, "/resell": resell, "/pool": pool, "/deadlines": deadlines,
            "/scholarship": scholarship}[cmd](engine, arg.strip())


def _agent_os():
    if not AGENT_OS_DB.exists():
        raise ValueError("agent_os database not found")
    c = sqlite3.connect(f"file:{AGENT_OS_DB.as_posix()}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    return c


def _today(engine):
    return datetime.now(engine.s.zone).date()


# ---------------- /deals ----------------

def _parse_search(text):
    s = {}
    m = re.search(r"\b(19|20)(\d\d)\s*-\s*((?:19|20)\d\d)\b", text)
    if m:
        s["year_min"], s["year_max"] = int(m[1] + m[2]), int(m[3])
        text = text.replace(m[0], " ")
    for key, pat in (("max_price", r"\bmax\s*\$?([\d,]+)"), ("under_pct", r"\bunder\s*(\d+)\s*%?"),
                     ("max_mileage", r"\bmiles?\s*([\d,]+)")):
        m = re.search(pat, text, re.I)
        if m:
            s[key] = int(m[1].replace(",", ""))
            text = text.replace(m[0], " ")
    words = text.split()
    if len(words) < 2:
        raise ValueError("Use /deals add Make Model [2005-2011] [max 9000] [under 12]")
    s["make"], s["model"] = words[0], " ".join(words[1:])
    return s


def _search(key, s):
    q = {"apikey": key, "limit": 60, "make": s["make"], "model": s["model"]}
    for a, b in (("year_min", "year_min"), ("year_max", "year_max"), ("max_price", "price_max"), ("max_mileage", "mileage_max")):
        if s.get(a):
            q[b] = s[a]
    try:
        with urlopen(Request("https://auto.dev/api/listings?" + urlencode(q), headers={"User-Agent": "AndrewAssistant/1.0"}), timeout=25) as r:
            data = json.load(r)
    except Exception as exc:
        raise RuntimeError(f"Auto.dev request failed ({type(exc).__name__})") from None  # never echo the URL (has the key)
    cars = [r for r in data.get("records") or [] if isinstance(r.get("priceUnformatted"), (int, float)) and r["priceUnformatted"] > 500]
    market = statistics.median(r["priceUnformatted"] for r in cars) if len(cars) >= 4 else None
    under = (s.get("under_pct") or 12) / 100
    hits = [r for r in cars if market and r["priceUnformatted"] <= market * (1 - under)]
    hits.sort(key=lambda r: r["priceUnformatted"] - market if market else 0)
    return market, cars, hits


def deals(engine, arg):
    saved = engine.db.get("car_searches", [])
    head, _, rest = arg.partition(" ")
    if head == "add":
        s = _parse_search(rest)
        saved.append(s)
        engine.db.set("car_searches", saved)
        return f"Saved search #{len(saved)}: {_describe(s)}. Run /deals to check it (1 Auto.dev call per search; free tier is 1,000/month)."
    if head == "remove":
        n = int(rest) - 1
        if not 0 <= n < len(saved):
            raise ValueError("No saved search with that number. /deals list shows them.")
        gone = saved.pop(n)
        engine.db.set("car_searches", saved)
        return "Removed: " + _describe(gone)
    if head == "list" or not saved:
        if not saved:
            return "No saved searches yet. Add one: /deals add Lexus GS 300 2005-2011 max 9000"
        return "Saved car searches\n" + "\n".join(f"{i}. {_describe(s)}" for i, s in enumerate(saved, 1))
    key = engine.s.env.get("AUTODEV_API_KEY", "")
    if not key:
        raise ValueError("AUTODEV_API_KEY is not set in agent_os/.env")
    out = ["Under-market cars (Auto.dev)"]
    for i, s in enumerate(saved, 1):
        try:
            market, cars, hits = _search(key, s)
        except RuntimeError as exc:
            out.append(f"\n{i}. {_describe(s)}: {exc}")
            continue
        if market is None:
            out.append(f"\n{i}. {_describe(s)}: only {len(cars)} listing(s), too few for a market price. Widen it (sibling models, years).")
            continue
        out.append(f"\n{i}. {_describe(s)}: market ~${market:,.0f} from {len(cars)} listings, {len(hits)} under by {s.get('under_pct') or 12}%+")
        for r in hits[:4]:
            url = r.get("clickoffUrl") or ("https://www.auto.dev" + r["vdpUrl"] if r.get("vdpUrl") else "")
            out.append(f"• {r.get('year')} {r.get('make')} {r.get('model')} {r.get('trim') or ''} ${r['priceUnformatted']:,.0f} "
                       f"(-${market - r['priceUnformatted']:,.0f}), {r.get('mileageUnformatted') or '?'} mi, {r.get('city', '')} {r.get('state', '')}\n  {url}")
    return "\n".join(out)


def _describe(s):
    bits = [s["make"], s["model"]]
    if s.get("year_min"):
        bits.append(f"{s['year_min']}-{s.get('year_max', '')}")
    if s.get("max_price"):
        bits.append(f"max ${s['max_price']:,}")
    return " ".join(str(b) for b in bits)


# ---------------- /resell ----------------

def _fees(platform, price):
    rates = {"depop": (0.033, 0.45), "tiktok_shop": (0.08, 0.0), "etsy": (0.095, 0.45), "local": (0.0, 0.0)}
    pct, fixed = rates.get(platform or "", (0.0, 0.0))
    return round(price * pct + fixed, 2) if price else 0.0


def resell(engine, arg):
    with _agent_os() as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(resell_items)")}
        rows = [dict(r) for r in c.execute("SELECT * FROM resell_items ORDER BY updated_at DESC")]
    if not rows:
        return "Reselling tracker is empty. Add items on the agent_os dashboard (Reselling tab)."
    g = lambda r, k: r.get(k) if k in cols else None
    incoming = [r for r in rows if r["order_status"] in ("ordered", "warehouse", "shipped")]
    listed = [r for r in rows if r["order_status"] in ("received", "listed")]
    sold = [r for r in rows if r["order_status"] == "sold"]
    profit = 0.0
    for r in sold:
        qty = r["qty"] or 1
        landed = (r["cost"] or 0) * qty + (g(r, "ship_in") or 0)
        price = g(r, "sold_price") or 0
        profit += qty * (price - _fees(g(r, "platform"), price) - (g(r, "ship_out") or 0)) - landed
    out = [f"Reselling: {len(incoming)} incoming, {len(listed)} in hand/listed, {len(sold)} sold, profit so far ${profit:,.2f}"]
    if incoming:
        out.append("\nIncoming")
        out += [f"• {r['item']} ({r['order_status']})" + (f" {g(r, 'carrier') or ''} {r['tracking'] or ''}".rstrip() if r["tracking"] else "")
                + (f", ETA {g(r, 'eta')}" if g(r, "eta") else "") for r in incoming[:8]]
    if listed:
        out.append("\nIn hand / listed")
        out += [f"• {r['item']}" + (f" at ${r['resell_target']:,.0f}" if r["resell_target"] else "") for r in listed[:8]]
    return "\n".join(out)


# ---------------- /pool ----------------

def pool(engine, arg):
    month = _today(engine).strftime("%Y-%m")
    paid = engine.db.get("pool_paid", {})
    with _agent_os() as c:
        active = [dict(r) for r in c.execute("SELECT * FROM pool_customers WHERE status='active' ORDER BY name")]
    if arg.lower().startswith("paid "):
        name = arg[5:].strip().lower()
        match = [r for r in active if name in r["name"].lower()]
        if len(match) != 1:
            raise ValueError(f"{'No' if not match else 'More than one'} active customer matches '{arg[5:].strip()}'.")
        paid.setdefault(month, [])
        if match[0]["name"] not in paid[month]:
            paid[month].append(match[0]["name"])
        engine.db.set("pool_paid", paid)
        return f"{match[0]['name']} marked paid for {month}."
    if not active:
        return "No active pool customers. Add them on the agent_os dashboard (Pool Ops)."
    today = DAYS[_today(engine).weekday()]
    stops = [r for r in active if r["day_of_week"] == today]
    mrr = sum(r["monthly_price"] or 0 for r in active)
    owed = [r for r in active if r["name"] not in paid.get(month, [])]
    out = [f"Pool, {today}: {len(stops)} stop(s) · {len(active)} active · ${mrr:,.0f}/mo"]
    out += [f"• {r['name']}, {r['address'] or 'no address'} (${r['monthly_price'] or 0:,.0f}/mo)" for r in stops] or ["No stops today."]
    if owed:
        out.append(f"\nNot marked paid for {month} (${sum(r['monthly_price'] or 0 for r in owed):,.0f}):")
        out += [f"• {r['name']} ${r['monthly_price'] or 0:,.0f}" for r in owed]
        out.append("Mark one: /pool paid Name")
    return "\n".join(out)


# ---------------- /deadlines + /scholarship ----------------

def _dated(engine, horizon=30):
    today = _today(engine)
    out = []
    try:
        for s in tracker_rows(today):
            if s["due"] and _open(s) and -3 <= (s["due"] - today).days <= horizon:
                out.append(((s["due"] - today).days, "scholarship",
                            {"id": "", "title": f"{s['name']} ({s['award']})" if s["award"] else s["name"], "due": s["due"].isoformat()}))
    except Exception:
        pass  # a malformed sheet must not break /deadlines or the brief
    for kind in ("task", "email"):
        for r in engine.db.items(kind, limit=3000, status="open"):
            if not r.get("due"):
                continue
            try:
                due = date.fromisoformat(r["due"][:10])
            except ValueError:
                continue
            left = (due - today).days
            if -3 <= left <= horizon:
                out.append((left, kind, r))
    return sorted(out, key=lambda x: x[0])


def _left(n):
    return "OVERDUE" if n < 0 else "today" if n == 0 else "tomorrow" if n == 1 else f"{n} days"


def deadlines(engine, arg):
    rows = _dated(engine, int(arg) if arg.isdigit() else 30)
    if not rows:
        return "Nothing dated in the next 30 days. Add one: /task 2026-11-01 Title"
    tag = {"task": "", "email": " (email)", "scholarship": " 💰"}
    return "Deadlines\n" + "\n".join(f"{_left(n):>9} · {r['due'][:10]} · {'#' + str(r['id']) + ' ' if r['id'] else ''}{r['title']}{tag[k]}"
                                     for n, k, r in rows)


TRACKER = Path(__file__).resolve().parent / "state" / "scholarship_tracker.xlsx"
DONE_STATUSES = ("submitted", "applied", "won", "awarded", "not eligible", "skip", "skipped", "lost", "rejected", "declined")


def _deadline(text, today):
    """'Nov 15, 2026' / '~Jan 31, 2027 (verify)' / 'Sept 30, 2026' -> date; rolling/unknown -> None."""
    t = re.sub(r"\(.*?\)|~|approx\.?", "", str(text or ""), flags=re.I).strip().replace("Sept", "Sep")
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%b %d %Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(t, fmt).date()
        except ValueError:
            continue
    return None


def tracker_rows(today=None):
    """Andrew's own tracker (emailed .xlsx): every sheet whose header row has 'Scholarship'."""
    if not TRACKER.exists():
        return []
    import openpyxl
    today = today or date.today()
    rows = []
    for ws in openpyxl.load_workbook(TRACKER, data_only=True, read_only=True).worksheets:
        header = None
        for vals in ws.iter_rows(values_only=True):
            vals = [str(v).strip() if v is not None else "" for v in vals]
            if header is None:
                if "Scholarship" in vals and any(v.startswith("Deadline") for v in vals):
                    header = {name.split(" (")[0]: i for i, name in enumerate(vals) if name}
                continue
            name = vals[header["Scholarship"]] if header["Scholarship"] < len(vals) else ""
            if not name or "EXAMPLE" in name.upper():
                continue
            get = lambda k: vals[header[k]] if k in header and header[k] < len(vals) else ""
            rows.append({"sheet": ws.title, "name": name, "award": get("Max Award"), "deadline_text": get("Deadline"),
                         "due": _deadline(get("Deadline"), today), "rigor": get("Rigor 1-5"), "status": get("Status"),
                         "link": get("Link"), "requires": get("What It Requires"), "fit": get("Fit")})
    return rows


def _open(r):
    return r["status"].strip().lower() not in DONE_STATUSES


def scholarship(engine, arg):
    rows = tracker_rows(_today(engine))
    if not rows:
        return "No scholarship tracker yet. Email me the .xlsx and I'll load it."
    today = _today(engine)
    word = arg.lower()
    open_rows = [r for r in rows if _open(r)]
    if word.startswith("find "):
        q = word[5:].strip()
        hits = [r for r in rows if q in (r["name"] + " " + r["requires"]).lower()]
        return "\n".join(_line(r, today) for r in hits[:12]) or "No scholarship matches that."
    if word == "easy":
        easy = [r for r in open_rows if r["rigor"][:1] in ("1", "2")]
        return f"Quick wins (rigor 1-2), {len(easy)} open\n" + "\n".join(_line(r, today) for r in easy[:15])
    dated = sorted([r for r in open_rows if r["due"] and (r["due"] - today).days >= -3], key=lambda r: r["due"])
    rolling = [r for r in open_rows if not r["due"]]
    out = [f"Scholarships: {len(open_rows)} open of {len(rows)} ({len(rolling)} rolling/monthly)"]
    out += [_line(r, today) for r in dated[:12]] or ["No dated deadlines ahead."]
    out.append("\n/scholarship easy · /scholarship find word · update Status in the sheet and email it to me to refresh")
    return "\n".join(out)


def _line(r, today):
    when = f"{_left((r['due'] - today).days)} ({r['due']:%b %d})" if r["due"] else (r["deadline_text"] or "rolling")
    return (f"• {r['name']} · {r['award'] or '?'} · {when} · rigor {r['rigor'] or '?'}"
            + (f" · {r['status']}" if r["status"] else "") + (f"\n  {r['link']}" if r["link"].startswith("http") else ""))


# ---------------- news + brief ----------------

def collect_sections(settings, store):
    """Fetch the brief's news sections; items are kind 'news' with data.section."""
    from email.utils import parsedate_to_datetime
    from datetime import timezone
    from mailbox import clean
    sections = settings.config.get("news_sections") or NEWS_SECTIONS
    count = 0
    for section, urls in sections.items():
        for url in urls[:4]:
            try:
                with urlopen(Request(url, headers={"User-Agent": "AndrewAssistant/1.0"}), timeout=15) as r:
                    root = ET.fromstring(r.read(2_000_000))
            except Exception as exc:
                store.log("news", f"{section} feed failed ({type(exc).__name__})")
                continue
            for e in (root.findall(".//item") or [])[:12]:
                title, link = e.findtext("title") or "", (e.findtext("link") or "").strip()
                if not link.startswith("https://"):
                    continue
                source = "news:" + hashlib.sha256(link.encode()).hexdigest()
                if store.item(source):
                    continue
                try:
                    published = parsedate_to_datetime(e.findtext("pubDate") or "")
                except (TypeError, ValueError):
                    continue
                if published.tzinfo is None:
                    published = published.replace(tzinfo=timezone.utc)
                if (datetime.now(timezone.utc) - published).total_seconds() > 2 * 86400:
                    continue
                store.put(source, "news", clean(title), clean(e.findtext("description") or "")[:600],
                          {"url": link, "published": published.isoformat(), "section": section}, "news", 0)
                count += 1
    try:
        import parts
        parts.collect(settings, store)                                   # every 4 h; texts new deals
    except Exception as exc:
        store.log("parts", f"Parts search failed ({type(exc).__name__})")
    return count


def brief_extras(engine):
    """Lines for the morning brief: deadlines, scholarships, pool, and news by section."""
    import time
    lines = []
    # Claude's overnight report: a note written to state/ by the Claude session, shown if under 18 h old
    note = Path(__file__).parent / "state" / "claude_overnight.md"
    try:
        if time.time() - note.stat().st_mtime < 18 * 3600:
            lines.append("\nOvernight (Claude)")
            lines += [ln for ln in note.read_text(encoding="utf-8").strip().splitlines() if ln.strip()]
    except OSError:
        pass
    soon = _dated(engine, 14)
    if soon:
        lines.append("\nDeadlines (next 14 days)")
        lines += [f"{_left(n)} · {r['title']}" for n, _k, r in soon[:6]]
    try:
        with _agent_os() as c:
            today = DAYS[_today(engine).weekday()]
            stops = [r["name"] for r in c.execute("SELECT name FROM pool_customers WHERE status='active' AND day_of_week=?", (today,))]
        if stops:
            lines.append(f"\nPool today: {', '.join(stops)}")
    except Exception:
        pass
    news = [r for r in engine.db.items("news", limit=300) if time.time() - r["created"] < 36 * 3600]
    for section in (engine.s.config.get("news_sections") or NEWS_SECTIONS):
        picked = pick_news([r for r in news if r["data"].get("section") == section], section)
        if picked:
            lines.append(f"\n{section}")
            for r in picked:
                lines.append(f"• {r['title']}")
                gist = _gist(r["body"], r["title"])
                if gist:
                    lines.append(f"  {gist}")
                lines.append(f"  {r['data']['url']}")
    try:
        import parts
        lines += parts.brief_lines(engine.db)
    except Exception:
        pass
    return lines


# Picking the 3 stories (2026-11-07): the Sun also runs Spanish translations and national wire stories,
# and the first 3 items were often the least important. English only; rank by local relevance,
# big news over crime briefs, and how many outlets carry the same story; at most 2 per outlet.
LOCAL_WORDS = ("las vegas", "nevada", "henderson", "clark county", "summerlin", "boulder city", "the strip",
               "ccsd", "unlv", "lvmpd", "metro police", "reno", "carson city", "north las vegas", "harry reid",
               "lake mead", "raiders", "golden knights", "aces")
MAJOR_WORDS = ("election", "vote", "ballot", "law", "bill", "legislat", "governor", "court", "minister", "government",
               "parliament", "president", "war", "ceasefire", "russia", "ukraine", "missile", "attack", "earthquake",
               "flood", "storm", "wildfire", "evacuat", "economy", "inflation", "budget", "tax", "jobs", "layoff",
               "rent", "housing", "water", "drought", "school", "ccsd", "strike", "protest", "turkey", "cyprus", "eu ")
MINOR_WORDS = ("police", "shooting", "killed", "dead", "death", "crash", "fire", "heat", "closed", "closure", "outage",
               "student", "teacher", "airport", "freeway", "traffic", "construction", "casino", "resort", "f1")
SOFT_WORDS = ("concert", "announce", "tickets", "recipe", "horoscope", "giveaway", "best places", "things to do",
              "ranking", "photos:", "gallery", "quiz", "small talk", "review:", "brunch")
SPANISH = {"el", "los", "las", "del", "que", "para", "por", "con", "una", "un", "se", "su", "sus", "al", "es",
           "como", "más", "sobre", "entre", "elecciones", "estudiantes", "derecho", "programa", "también", "y"}


def is_english(text):
    t = (text or "").lower().replace("las vegas", " ").replace("los angeles", " ")
    letters = [c for c in t if c.isalpha()]
    if letters and sum(c.isascii() or c in "éèáíóúñ" for c in letters) / len(letters) < 0.8:
        return False                                                 # Greek, Cyrillic...
    words = re.findall(r"[a-záéíóúñ]+", t)
    return not words or sum(w in SPANISH for w in words) / len(words) < 0.12


def _words(title):
    return {w[:6] for w in re.findall(r"[a-z]{4,}", title.lower())             # 6-letter stems: substitute(s)
            if w not in ("vegas", "with", "that", "from", "after", "will", "says", "their", "this", "have", "over")}


def pick_news(items, section, n=3):
    items = [r for r in items if is_english(r["title"] + " " + (r["body"] or "")[:300])]
    if section == "Las Vegas":                                          # only stories with a Nevada angle
        items = [r for r in items if any(re.search(r"\b" + w + r"\b", (r["title"] + " " + (r["body"] or "")[:300]).lower())
                                         for w in LOCAL_WORDS)]
    def score(r):
        text = (r["title"] + " " + (r["body"] or "")[:300]).lower()
        s = 0.0
        s += 3 * min(2, sum(w in text for w in MAJOR_WORDS)) + 1.5 * min(2, sum(w in text for w in MINOR_WORDS))
        s -= 3 * any(w in text for w in SOFT_WORDS)
        mine = _words(r["title"])
        s += 1.5 * sum(1 for o in items if o is not r and len(mine & _words(o["title"])) >= 2
                       and o["data"].get("url", "").split("/")[2:3] != r["data"].get("url", "").split("/")[2:3])
        return s + r["created"] / 1e12                                  # ties: newest
    out, per_site = [], {}
    for r in sorted(items, key=score, reverse=True):
        site = (r["data"].get("url", "").split("/") + ["", "", ""])[2]
        if per_site.get(site, 0) >= 2 or any(len(_words(r["title"]) & _words(o["title"])) >= 3 for o in out):
            continue                                                    # same outlet twice, or same story
        per_site[site] = per_site.get(site, 0) + 1
        out.append(r)
        if len(out) == n:
            break
    return out


def _gist(text, title=""):
    """What the article says: the publisher's own summary, cut to 1–2 whole sentences."""
    text = re.sub(r"\s+", " ", text or "").strip()
    text = re.sub(r"([a-z0-9][.!?])([A-Z])", r"\1 \2", text)       # "Saturday.STEM" -> "Saturday. STEM"
    if not text or text.lower().startswith(title.lower()[:40]) and len(text) <= len(title) + 5:
        return ""                                                    # a feed that only repeats the headline
    sentences = re.split(r"(?<=[.!?])\s+", text)
    out = ""
    for s in sentences:
        if len(out) + len(s) > 300 and out:
            break
        out = (out + " " + s).strip()
        if len(out) >= 140:
            break
    if len(out) > 300:                                               # one very long sentence
        out = out[:297].rsplit(" ", 1)[0] + "…"
    elif not re.search(r"[.!?…\"”’)]$", out):                        # the feed cut the text mid-sentence
        out += "…"
    return out
