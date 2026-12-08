import datetime as dt, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import radar

class T(unittest.TestCase):
    def test_guards_block_new_thin_delisted(self):
        r = radar.guard_reasons("UAI", "online", 370000, 400)
        self.assertIn("scheduled for delisting", r)
        self.assertTrue(any("new listing" in x for x in radar.guard_reasons("NEWX", "online", 5e6, 20)))
        self.assertTrue(any("thin volume" in x for x in radar.guard_reasons("TINY", "online", 20000, 500)))
        self.assertIn("Kraken status cancel_only", radar.guard_reasons("OLD", "cancel_only", 1e6, 500))
        self.assertEqual(radar.guard_reasons("ETH", "online", 7e7, 720), [])
    def test_unlock_blackout(self):
        self.assertIn("token unlock blackout", radar.guard_reasons("STRK", "online", 6e5, 720, on=dt.date(2026, 12, 15)))
        self.assertNotIn("token unlock blackout", radar.guard_reasons("STRK", "online", 6e5, 720, on=dt.date(2026, 12, 20)))
    def test_mentions_whole_word(self):
        m = radar.count_mentions(["Solana ETF inflows rise", "Unsolanalike token", "Bitcoin and Ethereum slide"], {"SOL": ["solana"], "XBT": ["bitcoin"], "ETH": ["ethereum"]})
        self.assertEqual(m, {"SOL": 1, "XBT": 1, "ETH": 1})
    def test_spike(self):
        hist = [{"mentions": {"ALGO": 1}} for _ in range(10)]
        self.assertTrue(radar.attention_spike(hist, "ALGO", 6)[0])
        self.assertFalse(radar.attention_spike(hist, "ALGO", 2)[0])
        self.assertFalse(radar.attention_spike(hist[:3], "ALGO", 9)[0])  # not enough history
    def test_return_includes_costs(self):
        self.assertAlmostEqual(radar.trade_return(100, 110), 9.0)
        self.assertAlmostEqual(radar.trade_return(100, 100), -1.0)
    def test_theme_heat(self):
        h = radar.theme_heat(["NSA urges post-quantum move", "Quantum fears hit bitcoin", "ETF launch today"], radar.CFG["themes"])
        self.assertEqual(h["quantum"], 2); self.assertEqual(h["etf"], 1)

if __name__ == "__main__":
    unittest.main()
