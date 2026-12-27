import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import giveaways as g


def S(title, viewers=5):
    return {"id": "x", "category": "Pokémon", "title": title, "channel": "c", "viewers": viewers}


class GiveawayTests(unittest.TestCase):
    def test_real_collectible_giveaways_kept(self):
        self.assertTrue(g.wanted(S("🔴 Pokémon Rip & Ship LIVE 🔥 Charizard PSA 10 + GIVEAWAYS")))
        self.assertTrue(g.wanted(S("Pokemon TCG Livestream & giveaways New set")))
        self.assertTrue(g.wanted(S("Silver stacking live - 1 oz coin giveaway tonight")))
        self.assertTrue(g.wanted(S("Sports card breaks + giveaway every 50 likes")))

    def test_junk_and_big_crowds_dropped(self):
        for t in ["🔴 FREE 1,000,000 ROBUX GIVEAWAY LIVE!", "STEAL A BRAINROT GIVEAWAY LIVE! (ROBLOX)",
                  "LIVE CrownCards Giving Away FREE Packs! (CrownCards Promo Codes)",
                  "GET POKEMON CHAMPIONS SHINY BATTLE READY | FREE GIVEAWAY TRADES",
                  "FREE FIRE LIVE CUSTOM ROOM GIVEAWAY", "LIVE Gold & Silver 1M Scalping Signals giveaway",
                  "Pokemon pack opening live"]:
            self.assertFalse(g.wanted(S(t)), t)
        self.assertFalse(g.wanted(S("Pokemon cards giveaway live", viewers=5000)))

    def test_parse_and_card(self):
        data = {"contents": [{"videoRenderer": {"videoId": "abc123", "title": {"runs": [{"text": "Pokemon giveaway"}]},
                "viewCountText": {"runs": [{"text": "1,204"}, {"text": " watching"}]},
                "badges": [{"metadataBadgeRenderer": {"label": "LIVE"}}]}},
                {"videoRenderer": {"videoId": "old", "title": {"runs": [{"text": "Pokemon giveaway replay"}]}, "badges": []}}]}
        html = "<script>var ytInitialData = " + json.dumps(data) + ";</script>"
        got = g.parse_youtube(html, "Pokémon")
        self.assertEqual([(s["id"], s["viewers"]) for s in got], [("abc123", 1204)])
        self.assertEqual(g.card({**got[0], "viewers": 12}), "Pokémon giveaway · 12 watching\nPokemon giveaway\nhttps://youtu.be/abc123")


if __name__ == "__main__":
    unittest.main()
