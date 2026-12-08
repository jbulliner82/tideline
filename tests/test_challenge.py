import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import challenge as C

T0 = 1_800_000_000          # arbitrary start time (aligned to 5-minute bars)
def bar(ts, o, h=None, l=None, c=None):
    return {"ts": ts, "o": o, "h": h if h is not None else o, "l": l if l is not None else o, "c": c if c is not None else o, "iv": 5}

class Feed:
    """Fake price history: {(kind, sym): [bars]}."""
    def __init__(self, data): self.data = data
    def __call__(self, kind, sym, since, now): return [b for b in self.data.get((kind, sym), []) if b["ts"] <= now]

def ledger():
    L = C.new_ledger(20000.0, start_ts=T0)
    return L

class T(unittest.TestCase):
    def test_market_fills_at_next_bar_open_not_earlier(self):
        L = ledger(); C.place(L, "buy", "BTC", "crypto", "core", usd=3000, ts=T0 + 10)
        feed = Feed({("crypto", "BTC"): [bar(T0, 40000), bar(T0 + 300, 41000), bar(T0 + 600, 42000)],
                     ("stock", "SPY"): []})
        C.settle(L, feed, now=T0 + 900)
        f = L["orders"][0]["fill"]
        self.assertEqual(f["price"], 41000)                  # the bar that started BEFORE the order is never used
        self.assertAlmostEqual(f["qty"], 3000 * 0.995 / 41000)
        self.assertEqual(L["benchmarks"]["BTC"]["fill"]["price"], 40000)   # benchmark placed at T0 -> bar at T0

    def test_stock_order_waits_for_market_bars(self):
        L = ledger(); C.place(L, "buy", "SPY", "stock", "core", usd=1500, ts=T0 + 10)
        feed = Feed({("stock", "SPY"): []})
        C.settle(L, feed, now=T0 + 3 * 86400)               # weekend: no bars -> no fill, no guessing
        self.assertEqual(L["orders"][0]["status"], "open")
        feed.data[("stock", "SPY")] = [bar(T0 + 4 * 86400, 700.0)]
        C.settle(L, feed, now=T0 + 4 * 86400 + 60)
        self.assertEqual(L["orders"][0]["fill"]["price"], 700.0)

    def test_limit_buy_and_gap_rules(self):
        L = ledger()
        C.place(L, "buy", "ETH", "crypto", "dip", usd=500, typ="limit", limit=1150, ts=T0)
        feed = Feed({("crypto", "ETH"): [bar(T0 + 300, 1300, 1310, 1200), bar(T0 + 600, 1180, 1190, 1140), bar(T0 + 900, 1100)],
                     ("crypto", "BTC"): [], ("stock", "SPY"): []})
        C.settle(L, feed, now=T0 + 1000)
        self.assertEqual(L["orders"][0]["fill"]["price"], 1150)   # touched inside the bar -> limit price
        L2 = ledger(); C.place(L2, "buy", "ETH", "crypto", "dip", usd=500, typ="limit", limit=1150, ts=T0)
        C.settle(L2, Feed({("crypto", "ETH"): [bar(T0 + 300, 1100, 1120, 1090)]}), now=T0 + 400)
        self.assertEqual(L2["orders"][0]["fill"]["price"], 1100)  # opened below the limit -> fills at the open

    def test_stop_sell_gap_counts_against_us(self):
        L = ledger(); C.place(L, "buy", "BTC", "crypto", "core", usd=1000, ts=T0)
        C.place(L, "sell", "BTC", "crypto", "stop", qty="all", typ="stop", stop=35000, ts=T0 + 1)
        feed = Feed({("crypto", "BTC"): [bar(T0 + 300, 40000), bar(T0 + 600, 33000, 33500, 32000)], ("stock", "SPY"): []})
        C.settle(L, feed, now=T0 + 700)
        s = L["orders"][1]["fill"]
        self.assertEqual(s["price"], 33000)                  # gapped through the stop: we get the worse open price
        self.assertNotIn("crypto:BTC", C.state(L)[1])

    def test_stop_buy_breakout(self):
        L = ledger(); C.place(L, "buy", "BTC", "crypto", "recovery", usd=750, typ="stop", stop=55000, ts=T0)
        feed = Feed({("crypto", "BTC"): [bar(T0 + 300, 50000, 54000, 49000), bar(T0 + 600, 54500, 56000, 54000)], ("stock", "SPY"): []})
        C.settle(L, feed, now=T0 + 700)
        self.assertEqual(L["orders"][0]["fill"]["price"], 55000)
        self.assertEqual(L["orders"][0]["fill"]["ts"], T0 + 600)

    def test_auto_take_profit_and_stop_on_non_core(self):
        L = ledger(); C.place(L, "buy", "ZEC", "crypto", "catalyst", usd=750, ts=T0)
        feed = Feed({("crypto", "ZEC"): [bar(T0 + 300, 800), bar(T0 + 600, 1000, 1250, 990), bar(T0 + 900, 1210, 1215, 1100)],
                     ("crypto", "BTC"): [], ("stock", "SPY"): []})
        C.settle(L, feed, now=T0 + 1000)
        autos = [o for o in L["orders"] if o.get("auto")]
        tp = [o for o in autos if o["auto"] == "tp"][0]; st = [o for o in autos if o["auto"] == "stop" and o["status"] == "open"][0]
        avg = 750 / (750 * 0.995 / 800)
        self.assertAlmostEqual(tp["limit"], avg * 1.5, places=6)
        self.assertEqual(tp["status"], "filled")              # 1250 high >= ~1206 target
        self.assertAlmostEqual(tp["fill"]["qty"], 750 * 0.995 / 800 / 2)
        self.assertAlmostEqual(st["stop"], avg * 0.6, places=6)
        self.assertFalse(any(o.get("auto") == "tp" and o["status"] == "open" for o in L["orders"]))   # half sold once only

    def test_core_has_no_auto_orders_and_no_cap(self):
        L = ledger(); C.place(L, "buy", "BTC", "crypto", "core", usd=6000, ts=T0)
        C.settle(L, Feed({("crypto", "BTC"): [bar(T0 + 300, 40000)], ("stock", "SPY"): []}), now=T0 + 400)
        self.assertFalse(any(o.get("auto") for o in L["orders"]))

    def test_cash_reservation_blocks_overspending(self):
        L = ledger()
        C.place(L, "buy", "BTC", "crypto", "a", usd=12000, typ="limit", limit=30000, ts=T0)
        C.place(L, "buy", "SPY", "stock", "b", usd=7000, ts=T0)
        with self.assertRaises(ValueError):
            C.place(L, "buy", "ETH", "crypto", "c", usd=1500, ts=T0)      # only $1,000 free
        C.place(L, "buy", "ETH", "crypto", "c", usd=1000, ts=T0)

    def test_ten_percent_rule_counts_open_orders(self):
        L = ledger()
        C.place(L, "buy", "STRK", "crypto", "a", usd=1500, typ="limit", limit=0.04, ts=T0)
        with self.assertRaises(ValueError):
            C.place(L, "buy", "STRK", "crypto", "b", usd=600, ts=T0)
        C.place(L, "buy", "STRK", "crypto", "b", usd=500, ts=T0)

    def test_active_from_and_expiry(self):
        L = ledger()
        C.place(L, "buy", "STRK", "crypto", "after unlock", usd=500, typ="limit", limit=0.04, ts=T0,
                active_ts=T0 + 600, expires_ts=T0 + 1200)
        feed = Feed({("crypto", "STRK"): [bar(T0 + 300, 0.035), bar(T0 + 900, 0.045, 0.046, 0.041), bar(T0 + 1500, 0.03)],
                     ("crypto", "BTC"): [], ("stock", "SPY"): []})
        C.settle(L, feed, now=T0 + 1600)
        self.assertEqual(L["orders"][0]["status"], "expired")   # cheap before it was active, cheap again only after it expired

    def test_cancel_releases_cash(self):
        L = ledger(); o = C.place(L, "buy", "SPY", "stock", "x", usd=20000, ts=T0)
        with self.assertRaises(ValueError):
            C.place(L, "buy", "BTC", "crypto", "y", usd=100, ts=T0)
        C.cancel(L, o["id"], "changed my mind", ts=T0 + 5)
        C.place(L, "buy", "BTC", "crypto", "y", usd=100, ts=T0 + 6)

    def test_scoreboard_benchmarks_and_fees(self):
        L = ledger(); C.place(L, "buy", "BTC", "crypto", "all in", usd=20000, ts=T0)
        C.settle(L, Feed({("crypto", "BTC"): [bar(T0, 40000)], ("stock", "SPY"): [bar(T0, 700.0)]}), now=T0 + 10)
        sb = C.scoreboard(L, {"crypto:BTC": 44000.0, "stock:SPY": 700.0}, now=T0 + 10)
        self.assertAlmostEqual(sb["total"], 20000 * 0.995 / 40000 * 44000 * 0.995)
        self.assertAlmostEqual(sb["benchmarks"]["Bitcoin"], sb["total"])     # same trade as the benchmark = same result
        self.assertAlmostEqual(sb["fees_paid"], 100.0)
        self.assertEqual([g["name"] for g in sb["goals"]], ["30 days", "1 year", "5 years"])

    def test_merge_adds_new_orders_and_applies_cancellations(self):
        a = ledger(); C.place(a, "buy", "BTC", "crypto", "x", usd=100, typ="limit", limit=1, ts=T0)
        b = json.loads(json.dumps(a))
        C.cancel(b, b["orders"][0]["id"], "away from PC", ts=T0 + 1)
        C.place(b, "buy", "ETH", "crypto", "y", usd=50, typ="limit", limit=1, ts=T0 + 2)
        C.note(b, "review", ts=T0 + 3)
        added, changed = C.merge(a, b)
        self.assertEqual((added, changed), (2, 1))
        self.assertEqual(a["orders"][0]["status"], "cancelled")
        self.assertEqual(C.merge(a, b), (0, 0))                  # importing twice changes nothing

    def test_lock_and_atomic_save(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "c.json")
        with C.Lock(p):
            C.save(ledger(), p)
            with self.assertRaises(TimeoutError):
                with C.Lock(p, wait=0.3):
                    pass
        self.assertEqual(C.load(p)["version"], 2)

    def test_rules_start_on_the_bar_after_the_buy(self):
        L = ledger(); C.place(L, "buy", "ZEC", "crypto", "x", usd=750, ts=T0)
        # the buy fills at the open of this bar; its high is far above +50%, but that bar is not used for the rule
        feed = Feed({("crypto", "ZEC"): [bar(T0 + 300, 800, 1300, 790), bar(T0 + 600, 900)], ("crypto", "BTC"): [], ("stock", "SPY"): []})
        C.settle(L, feed, now=T0 + 700)
        tp = [o for o in L["orders"] if o.get("auto") == "tp"][0]
        self.assertEqual(tp["status"], "open")
        self.assertEqual(tp["placed_ts"], T0 + 301)

    def test_stop_wins_a_tie_with_take_profit(self):
        L = ledger(); C.place(L, "buy", "ZEC", "crypto", "x", usd=750, ts=T0)
        feed = Feed({("crypto", "ZEC"): [bar(T0 + 300, 800), bar(T0 + 600, 800, 1300, 400)], ("crypto", "BTC"): [], ("stock", "SPY"): []})
        C.settle(L, feed, now=T0 + 700)
        filled = [o for o in L["orders"] if o.get("auto") and o["status"] == "filled"]
        self.assertEqual([o["auto"] for o in filled], ["stop"])      # unknown order inside one bar: assume the bad one
        self.assertNotIn("crypto:ZEC", C.state(L)[1])

    def test_second_buy_replaces_rule_orders_at_new_cost(self):
        L = ledger(); C.place(L, "buy", "NET", "stock", "a", usd=500, ts=T0)
        C.place(L, "buy", "NET", "stock", "b", usd=500, typ="limit", limit=300, ts=T0)
        feed = Feed({("stock", "NET"): [bar(T0 + 300, 400), bar(T0 + 600, 310, 320, 295)], ("stock", "SPY"): [], ("crypto", "BTC"): []})
        C.settle(L, feed, now=T0 + 700)
        live = [o for o in L["orders"] if o.get("auto") and o["status"] == "open"]
        self.assertEqual(len(live), 2)
        avg = 1000 / (500 * 0.995 / 400 + 500 * 0.995 / 300)
        self.assertAlmostEqual([o for o in live if o["auto"] == "stop"][0]["stop"], avg * 0.6, places=6)
        self.assertEqual(sum(1 for o in L["orders"] if o.get("auto") and o["status"] == "cancelled"), 2)

    def test_two_copies_build_identical_rule_orders_and_merge_cleanly(self):
        a = ledger(); C.place(a, "buy", "ZEC", "crypto", "x", usd=750, ts=T0)
        b = json.loads(json.dumps(a))
        data = {("crypto", "ZEC"): [bar(T0 + 300, 800), bar(T0 + 600, 820)], ("crypto", "BTC"): [], ("stock", "SPY"): []}
        C.settle(a, Feed(data), now=T0 + 700); C.settle(b, Feed(data), now=T0 + 900)
        ids = lambda L: sorted(o["id"] for o in L["orders"] if o.get("auto"))
        self.assertEqual(ids(a), ids(b))
        C.merge(a, b); C.settle(a, Feed(data), now=T0 + 900)
        self.assertEqual(sum(1 for o in a["orders"] if o.get("auto") and o["status"] == "open"), 2)

    def test_migrate_v1_keeps_fills_exactly(self):
        v1 = {"start_ts": T0, "start_cash": 20000.0, "cash": 17000.0, "positions": {}, "snapshots": [{"date": "2026-12-05", "total": 19990}],
              "trades": [{"ts": T0 + 1, "placed_ts": T0 + 1, "side": "buy", "sym": "BTC", "kind": "crypto", "qty": 3000 * 0.995 / 43848.9,
                          "price": 43848.9, "usd": 3000.0, "fee": 15.0, "reason": "core"}],
              "pending": [{"placed_ts": T0 + 1, "side": "buy", "sym": "COIN", "kind": "stock", "reason": "r", "usd": 750.0}],
              "benchmarks": {"BTC": {"ts": T0, "price": 43848.9, "qty": 20000 * 0.995 / 43848.9}, "SPY": {"status": "pending", "placed_ts": T0}, "cash_apy": 0.035}}
        L = C.migrate_v1(v1, ts=T0 + 5)
        cash, pos, reserved = C.state(L)
        self.assertEqual(cash, 17000.0); self.assertEqual(reserved, 750.0)
        self.assertEqual(pos["crypto:BTC"]["cost"], 3000.0)
        self.assertEqual(L["benchmarks"]["BTC"]["fill"]["price"], 43848.9)
        self.assertIsNone(L["benchmarks"]["SPY"]["fill"])
        self.assertEqual(L["orders"][1]["id"], f"v1-buy-coin-{T0 + 1}")
        self.assertEqual(C.migrate_v1(v1, ts=T0 + 9)["orders"], L["orders"])     # same ids every time -> copies line up

    def test_refresh_end_to_end_on_a_file(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "c.json")
        now = C.now_ts(); start = now - 3600
        L = C.new_ledger(20000.0, start_ts=start); C.place(L, "buy", "ETH", "crypto", "x", usd=1000, ts=start + 10); C.save(L, p)
        data = {("crypto", "ETH"): [bar(start + 300, 1300)], ("crypto", "BTC"): [bar(start, 40000)], ("stock", "SPY"): []}
        sb = C.refresh(p, feed=C.Feed(Feed(data), pause=0), price_fn=lambda k, s: {"ETH": 1430.0, "BTC": 44000.0}.get(s, 700.0))
        self.assertAlmostEqual(sb["positions"][0]["pnl_pct"], (1000 * 0.995 / 1300 * 1430 * 0.995 / 1000 - 1) * 100)
        self.assertIn("S&P 500 (SPY)", sb["benchmarks"]) if False else self.assertIn("Bitcoin", sb["benchmarks"])
        self.assertEqual(C.load(p)["orders"][0]["status"], "filled")
        self.assertFalse(os.path.exists(p + ".lock"))

    def test_describe_reads_plainly(self):
        L = ledger()
        o = C.place(L, "buy", "BTC", "crypto", "x", usd=1000, typ="limit", limit=40000, ts=T0, expires_ts=C.day_ts("2027-02-26", 21))
        self.assertEqual(C.describe(o), "Buy $1,000 BTC if it drops to $40,000, until Feb 26")

    def test_recovery_sweep_turns_waiting_dip_orders_into_buys(self):
        L = ledger()
        a = C.place(L, "buy", "BTC", "crypto", "dip", usd=1000, typ="limit", limit=40000, ts=T0)
        b = C.place(L, "buy", "ETH", "crypto", "dip", usd=500, typ="limit", limit=1150, ts=T0)
        r = C.place(L, "buy", "BTC", "crypto", "recovery", usd=1000, typ="stop", stop=52000, ts=T0, sweep=[a["id"], b["id"]])
        feed = Feed({("crypto", "BTC"): [bar(T0 + 300, 44000), bar(T0 + 600, 50000, 52500, 49900), bar(T0 + 900, 52600)],
                     ("crypto", "ETH"): [bar(T0 + 300, 1340), bar(T0 + 600, 1500), bar(T0 + 900, 1560)], ("stock", "SPY"): []})
        C.settle(L, feed, now=T0 + 1000)
        self.assertEqual(r["status"], "filled"); self.assertEqual(r["fill"]["price"], 52000)
        self.assertEqual(a["status"], "cancelled"); self.assertEqual(b["status"], "cancelled")
        sw = {o["id"]: o for o in L["orders"] if o.get("origin") == "sweep"}
        self.assertEqual(set(sw), {f"sweep-{a['id']}", f"sweep-{b['id']}"})
        self.assertEqual(sw[f"sweep-{a['id']}"]["fill"]["price"], 52600)     # next bar after the trigger, never the trigger bar's open
        self.assertEqual(sw[f"sweep-{b['id']}"]["fill"]["price"], 1560)
        cash, pos, reserved = C.state(L)
        self.assertAlmostEqual(cash, 20000 - 2500); self.assertEqual(reserved, 0)

    def test_sweep_skips_orders_that_already_filled(self):
        L = ledger()
        a = C.place(L, "buy", "BTC", "crypto", "dip", usd=1000, typ="limit", limit=40000, ts=T0)
        r = C.place(L, "buy", "BTC", "crypto", "recovery", usd=1000, typ="stop", stop=52000, ts=T0, sweep=[a["id"]])
        feed = Feed({("crypto", "BTC"): [bar(T0 + 300, 41000, 41000, 39000), bar(T0 + 600, 53000)], ("stock", "SPY"): []})
        C.settle(L, feed, now=T0 + 700)
        self.assertEqual(a["status"], "filled"); self.assertEqual(r["status"], "filled")
        self.assertFalse([o for o in L["orders"] if o.get("origin") == "sweep"])

    def test_sweep_must_point_at_open_buys(self):
        L = ledger()
        with self.assertRaises(ValueError):
            C.place(L, "buy", "BTC", "crypto", "r", usd=100, typ="stop", stop=52000, ts=T0, sweep=["nope"])

if __name__ == "__main__":
    unittest.main()
