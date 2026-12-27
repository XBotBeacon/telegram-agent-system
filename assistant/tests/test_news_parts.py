import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import claude_commands as cc
import parts


def item(title, url, body="", created=1.0):
    return {"title": title, "body": body, "data": {"url": url}, "created": created}


class NewsPickTests(unittest.TestCase):
    def test_spanish_and_greek_dropped(self):
        self.assertFalse(cc.is_english("Los defensores del derecho al voto elogian las elecciones en Nevada"))
        self.assertFalse(cc.is_english("Νέα μέτρα για την ακρίβεια"))
        self.assertTrue(cc.is_english("Las Vegas Boulevard closed between Searles and Washington"))

    def test_las_vegas_needs_nevada_angle(self):
        got = cc.pick_news([
            item("Trump replaces Susie Wiles as chief of staff", "https://lasvegassun.com/a", "President Trump said Friday"),
            item("CCSD moves to comply with state law", "https://news3lv.com/b"),
            item("Un programa de ropa para los estudiantes de Las Vegas", "https://lasvegassun.com/c"),
        ], "Las Vegas")
        self.assertEqual([r["title"] for r in got], ["CCSD moves to comply with state law"])

    def test_big_news_first_and_no_duplicate_story(self):
        got = cc.pick_news([
            item("Celebrity concert announced for the weekend", "https://a.com/1", created=3),
            item("CCSD substitute teachers face income loss under state law", "https://b.com/1", created=2),
            item("CCSD says state law left substitutes short", "https://a.com/2", created=1),
            item("Parliament passes new housing budget", "https://c.com/1", created=1),
        ], "World")
        titles = [r["title"] for r in got]
        self.assertNotEqual(titles[0], "Celebrity concert announced for the weekend")
        self.assertEqual(sum("CCSD" in t for t in titles), 1)


class PartsFinderTests(unittest.TestCase):
    def test_named_upgrades_match(self):
        m = parts.match
        self.assertEqual(m("Active Autowerke G20 M340i catless downpipe", 450), "AA downpipe")
        self.assertEqual(m("Doc Race B58 top mount turbo kit BMW", 2500), "Top-mount turbo kit")
        self.assertEqual(m("BC Racing BR Series coilovers BMW G20 M340i", 700), "BC Racing coilovers")
        self.assertEqual(m("BMW M3 G80 CSL laser taillights pair", 1800), "CSL taillights")
        self.assertEqual(m("G20 M340i carbon fiber rear diffuser", 250), "Carbon diffuser")
        self.assertIsNone(m("Recaro Pro Racer carbon bucket seat pair", 1500))  # seats no longer watched
        self.assertEqual(m("Forged One wheels, BMW M240I M340i G42 G20 staggered 19x9.5 19x8.5 w/TPMS", 1200), "Forged / aftermarket wheels")
        self.assertIsNone(m("BMW G20 M340i BBS forged one wheel 19x8.5", 400))

    def test_oem_junk_half_parts_and_wrong_car_dropped(self):
        m = parts.match
        self.assertIsNone(m("22-26 BMW G23 430i M340i M440i Front Left Red Brake Caliper 34108844345", 250))
        self.assertIsNone(m("BMW 330i M340i OEM LED Left Inner Tail Light Backup Lamp", 125))
        self.assertIsNone(m("2019 BMW 3 Series 330i M340i OEM Kidney Bumper Grille G20", 48))
        self.assertIsNone(m("Toyota Supra A90 B58 top mount turbo kit", 2500))
        self.assertIsNone(m("BMW F30 340i downpipe", 300))
        self.assertIsNone(m("WTB G20 M340i coilovers", 500))

    def test_only_recent_hits(self):
        now = datetime(2026, 11, 8, tzinfo=timezone.utc)
        iso = lambda d: (now - timedelta(days=d)).isoformat()
        L = lambda i, t, p, d: {"id": i, "site": "eBay", "title": t, "price": p, "url": "u", "photo": "", "posted": iso(d), "where": ""}
        hits = parts.find_hits([L("a", "BC Racing coilovers G20 M340i", 700, 1), L("b", "BC Racing coilovers G20 M340i", 650, 9),
                                L("c", "BMW G20 OEM grille", 60, 0)], now)
        self.assertEqual([h["id"] for h in hits], ["a"])

    def test_card_is_short(self):
        r = {"data": {"name": "AA downpipe", "price": 450.0, "url": "https://ebay.com/itm/1", "site": "eBay", "where": "Reno, NV"}}
        self.assertEqual(parts.card(r), "AA downpipe · $450\nFair price (usually ~$450 used)\nhttps://ebay.com/itm/1")
        self.assertTrue(parts.verdict("M carbon bucket seats", 10000).startswith("Not worth it"))
        self.assertTrue(parts.verdict("Port injection / fuel", 600).startswith("Good deal"))

    def test_craigslist_and_forum_parsing(self):
        page = ('<li class="cl-static-search-result" title="G20 M340i rear diffuser">\n<a href="https://x.craigslist.org/view/d/a/AbC123">'
                '<div class="title">t</div><div class="details"><div class="price">$1,150</div><div class="location">\n Henderson\n</div></div></a></li>')
        got = parts.parse_craigslist(page, "lasvegas")
        self.assertEqual((got[0]["id"], got[0]["price"], got[0]["where"]), ("cl:AbC123", 1150.0, "Henderson"))
        self.assertEqual(parts.price_in("FS: Dragy box $65 shipped"), 65.0)


if __name__ == "__main__":
    unittest.main()
