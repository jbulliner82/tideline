import base64, io, json, os, sys, tempfile, time, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, HERE)
import challenge as C
import live
import autopilot as A
from fake_kraken import FakeKraken
os.environ.setdefault("TIDELINE_TEST", "1")       # test-only key storage, and errors raise instead of being logged

PRICES = {"BTC": 43800.0, "ETH": 1340.0, "SOL": 57.0, "ZEC": 860.0, "HYPE": 60.0, "STRK": 0.0526, "ALGO": 0.135,
          "NEAR": 2.85, "TAO": 145.0}
SECRET = base64.b64encode(b"s" * 64).decode()
DAY = 86400


def bar(ts, o, h=None, l=None):
    return {"ts": ts, "o": o, "h": h if h is not None else o, "l": l if l is not None else o, "c": o, "iv": 5}


def no_unlocks():
    return {}


THEMES = {"quantum": {"keywords": ["quantum", "post-quantum"], "coins": ["ALGO", "STRK", "ZEC", "TAO", "NEAR"]},
          "ai": {"keywords": ["ai agent", "artificial intelligence", "nvidia", "agentic"], "coins": ["TAO", "NEAR", "RENDER", "FET"]},
          "privacy": {"keywords": ["privacy coin", "shielded"], "coins": ["ZEC", "XMR", "NIGHT"]},
          "etf": {"keywords": ["spot etf"], "coins": []}}


class Env:
    """A temporary data folder with a sample paper plan and a fake Kraken."""
    def __init__(self, usd=20000.0, holdings=None, settings=None):
        live._BARS.clear(); live._PAIRS_CACHE.update(ts=0.0, all=None)
        os.environ["TIDELINE_TEST"] = "1"                 # unexpected errors raise in tests instead of being logged
        self.dir = tempfile.mkdtemp()
        self.paper = os.path.join(self.dir, "challenge.json")
        self.livep = os.path.join(self.dir, "live.json")
        self.now = live.now_ts()
        T0 = self.now - 3600
        L = C.new_ledger(20000.0, start_ts=T0)
        for sym, usd_ in (("BTC", 3000), ("ETH", 1200), ("ZEC", 750)):
            C.place(L, "buy", sym, "crypto", "opening buy", usd=usd_, ts=T0 + 1)
        feed = {("crypto", s): [bar(T0 + 300, PRICES[s])] for s in ("BTC", "ETH", "ZEC")}
        C.settle(L, lambda k, s, since, now: feed.get((k, s), []), now=T0 + 400)
        self.dip = C.place(L, "buy", "BTC", "crypto", "dip", usd=1000, typ="limit", limit=40000, ts=T0 + 500)
        self.eth_dip = C.place(L, "buy", "ETH", "crypto", "dip", usd=500, typ="limit", limit=1150, ts=T0 + 500)
        self.rec = C.place(L, "buy", "BTC", "crypto", "recovery", usd=1000, typ="stop", stop=52000, ts=T0 + 500,
                           sweep=[self.dip["id"], self.eth_dip["id"]])
        self.strk = C.place(L, "buy", "STRK", "crypto", "pullback", usd=500, typ="limit", limit=0.042, ts=T0 + 500,
                            active_ts=self.now + 10 * 86400)
        self.coin = C.place(L, "buy", "COIN", "stock", "stock pick", usd=750, ts=T0 + 500)
        C.save(L, self.paper)
        self.k = FakeKraken(PRICES, usd=usd, holdings=holdings)
        for sym, px in PRICES.items():                   # 60 quiet days: daily range 8%, so each coin's room is 24%
            self.k.set_bars(sym, [px] * 60, end_ts=self.now, ranges=0.08)
        self.s = dict(live.settings()); self.s.update(settings or {})
        self._patches = [mock.patch.object(live, "settings", lambda: self.s), mock.patch.object(live, "_unlocks", no_unlocks),
                         mock.patch.object(live, "_themes", lambda: THEMES)]       # the same on every PC, whatever its config says
        for p in self._patches:
            p.start()

    def close(self):
        for p in self._patches:
            p.stop()

    def paper_ledger(self):
        return C.load(self.paper)

    def sync(self, now=None):
        return live.sync(self.livep, self.paper, client=self.k, now=now or self.now, opener=lambda *a, **k: io.BytesIO(b""))

    def started(self, auto=False):
        t = live.test_order(self.livep, client=self.k)
        assert t["ok"], t
        L = live.start(self.livep, self.paper)
        if auto:
            live.set_mode("auto", "AUTO", self.livep)
        return L

    def fill_and_sync(self, n=2, now=None):
        for _ in range(n):
            self.k.fill_resting()
            self.sync(now)

    def ledger(self):
        return live.load_live(self.livep)

    def pos(self):
        return live.positions(self.ledger())

    def get(self, rid):
        return next(r for r in self.ledger()["orders"] if r["id"] == rid)

    def edit(self, fn):
        with C.Lock(self.livep):
            L = self.ledger(); out = fn(L); live.save_live(L, self.livep)
        return out

    def add(self, **kw):
        kw.setdefault("status", "approved"); kw.setdefault("approved_ts", live.now_ts()); kw.setdefault("approved_by", "test")
        kw.setdefault("reason", "test")
        return self.edit(lambda L: live.new_rec(L, **kw)["id"])

    def write(self, name, obj):
        C.save(obj, os.path.join(self.dir, name))


class Base(unittest.TestCase):
    settings = None

    def setUp(self):
        self.e = Env(settings=self.settings)
        self.addCleanup(self.e.close)


class Signing(unittest.TestCase):
    def test_matches_the_example_in_krakens_docs(self):
        sig = live.sign("/0/private/AddOrder", "nonce=1616492376594&ordertype=limit&pair=XBTUSD&price=37500&type=buy&volume=1.25",
                        1616492376594, "kQH5HW/8p1uGOVjbgWA7FunAmGO8lsSUXNsu3eow76sz84Q18fWxnyRzBHCd3pd5nE9qa99HAZtuZuj6F1huXg==")
        self.assertEqual(sig, "4/dpxb3iT4tp/ZCVEwSnEsLxx0bqyhLpdfOpc6fn7OR8+UClSV5n9E6aSS8MPtnRfp32bAb0nmbRn6H8ndwLUQ==")

    def test_private_calls_are_signed_form_posts(self):
        d = tempfile.mkdtemp()
        k = live.Kraken("PUBKEY", SECRET, nonce_path=os.path.join(d, "n.txt"), pause=0)
        seen = {}

        def fake_urlopen(req, timeout):
            seen["req"] = req
            return io.BytesIO(b'{"error":[],"result":{"ZUSD":{"balance":"5.5","hold_trade":"1.5"}}}')
        with mock.patch.object(live.urllib.request, "urlopen", fake_urlopen):
            bal = k.balances()
        req = seen["req"]; body = req.data.decode()
        nonce = int(dict(x.split("=") for x in body.split("&"))["nonce"])
        self.assertEqual(req.get_header("Api-key"), "PUBKEY")
        self.assertEqual(req.get_header("Api-sign"), live.sign("/0/private/BalanceEx", body, nonce, SECRET))
        self.assertEqual(bal["ZUSD"], {"balance": 5.5, "hold": 1.5})

    def test_nonce_always_increases(self):
        d = tempfile.mkdtemp()
        k = live.Kraken("a", SECRET, nonce_path=os.path.join(d, "n.txt"), pause=0)
        with mock.patch.object(live.time, "time", lambda: 1000.0):
            a, b, c = k._nonce(), k._nonce(), k._nonce()
        self.assertTrue(a < b < c)

    def test_kraken_errors_are_raised(self):
        k = live.Kraken("a", SECRET, nonce_path=os.path.join(tempfile.mkdtemp(), "n.txt"), pause=0)
        with mock.patch.object(live.urllib.request, "urlopen", lambda req, timeout: io.BytesIO(b'{"error":["EGeneral:Permission denied"]}')):
            with self.assertRaises(live.KrakenError) as cm:
                k.balances()
        self.assertTrue(cm.exception.has("permission denied"))


class KeyChecks(unittest.TestCase):
    def test_accepts_a_key_that_cannot_withdraw(self):
        out = []
        live.check_key(FakeKraken(PRICES), out=out.append)
        self.assertTrue(any("cannot withdraw" in x for x in out))

    def test_refuses_a_key_that_can_withdraw(self):
        with self.assertRaises(live.SetupError) as cm:
            live.check_key(FakeKraken(PRICES, withdraw=True), out=lambda x: None)
        self.assertIn("CAN withdraw", str(cm.exception))

    def test_names_the_missing_permission(self):
        for method, words in (("BalanceEx", "Query Funds"), ("AddOrder", "Create & Modify Orders"), ("OpenOrders", "Query Open Orders")):
            k = FakeKraken(PRICES); k.permission_denied = {method}
            with self.assertRaises(live.SetupError) as cm:
                live.check_key(k, out=lambda x: None)
            self.assertIn(words, str(cm.exception))

    def test_the_trading_check_never_places_an_order(self):
        k = FakeKraken(PRICES)
        live.check_key(k, out=lambda x: None)
        self.assertEqual(k.orders, {})
        self.assertTrue(all(c[1].get("validate") for c in k.calls if c[0] == "AddOrder"))

    def test_setup_saves_the_key_only_after_the_checks_pass(self):
        d = tempfile.mkdtemp(); path = os.path.join(d, "k.json")
        answers = iter(["PUBKEY", SECRET])
        live.setup(client_factory=lambda a, b: FakeKraken(PRICES), secret_read=lambda prompt: next(answers), out=lambda x: None, key_path=path)
        self.assertEqual(live.load_key(path), ("PUBKEY", SECRET))
        answers = iter(["PUBKEY", SECRET]); path2 = os.path.join(d, "k2.json")
        with self.assertRaises(live.SetupError):
            live.setup(client_factory=lambda a, b: FakeKraken(PRICES, withdraw=True), secret_read=lambda p: next(answers),
                       out=lambda x: None, key_path=path2)
        self.assertFalse(os.path.exists(path2))

    def test_setup_rejects_a_mangled_private_key(self):
        answers = iter(["PUBKEY", "not base64!!"])
        with self.assertRaises(live.SetupError):
            live.setup(client_factory=lambda a, b: FakeKraken(PRICES), secret_read=lambda p: next(answers), out=lambda x: None,
                       key_path=os.path.join(tempfile.mkdtemp(), "k.json"))

    def test_setup_from_a_pasted_file_deletes_the_file(self):
        d = tempfile.mkdtemp(); paste = os.path.join(d, "paste_here.txt")
        with open(paste, "w") as f:
            f.write("PUBKEY\n" + SECRET + "\n")
        with mock.patch.object(live, "PASTE_PATH", paste):
            live.setup(client_factory=lambda a, b: FakeKraken(PRICES), out=lambda x: None, key_path=os.path.join(d, "k.json"), from_file=True)
        self.assertFalse(os.path.exists(paste))

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_windows_locks_the_saved_key(self):
        d = tempfile.mkdtemp(); path = os.path.join(d, "k.json")
        live.save_key("PUBKEY", SECRET, path)
        with open(path) as f:
            raw = f.read()
        self.assertNotIn(SECRET, raw); self.assertIn('"windows"', raw)
        self.assertEqual(live.load_key(path), ("PUBKEY", SECRET))


class Flow(Base):
    def test_start_needs_the_test_order_first(self):
        with self.assertRaises(live.SetupError):
            live.start(self.e.livep, self.e.paper)

    def test_test_order_buys_about_ten_dollars_at_once(self):
        t = live.test_order(self.e.livep, client=self.e.k)
        self.assertTrue(t["ok"])
        self.assertTrue(9.0 < live.spent(self.e.ledger()) <= 10.0)
        self.assertEqual([c[1].get("timeinforce") for c in self.e.k.calls if c[0] == "AddOrder"], ["IOC"])

    def test_no_buy_is_sent_without_your_ok(self):
        e = self.e; e.started()
        e.sync()
        self.assertFalse([o for o in e.k.orders.values() if o["type"] == "buy" and o["opentm"] and o.get("post")])
        self.assertEqual(sum(1 for c in e.k.calls if c[0] == "AddOrder" and c[1]["type"] == "buy"), 1)   # just the test order
        st = live.status(e.livep)
        waiting = sorted((x["sym"], x["how"], round(x["usd"])) for x in st["awaiting"])
        self.assertEqual(waiting, [("BTC", "limit", 1000), ("BTC", "now", 2990), ("BTC", "stop", 1000), ("ETH", "limit", 500),
                                   ("ETH", "now", 1200), ("STRK", "limit", 500), ("ZEC", "now", 750)])
        self.assertEqual([(x["sym"], x["desc"]) for x in st["manual"]], [("COIN", "Buy $750 COIN at market at your broker")])

    def test_after_your_ok_buys_wait_on_the_order_book_then_fill(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync()
        makers = [c[1] for c in e.k.calls if c[0] == "AddOrder" and "post" in c[1].get("oflags", "")]
        self.assertEqual(sorted(m["pair"] for m in makers), ["ETHUSD", "XBTUSD", "ZECUSD"])
        for m in makers:                                   # just above the best bid: maker fee, no paying across the spread
            self.assertLess(float(m["price"]), e.k.ask(m["pair"]))
            self.assertGreaterEqual(float(m["price"]), e.k.bid(m["pair"]))
        self.assertNotIn("ZEC", e.pos())
        e.fill_and_sync()
        pos = e.pos()
        self.assertAlmostEqual(pos["BTC"]["cost"], 3000, delta=20)
        self.assertAlmostEqual(pos["ETH"]["cost"], 1200, delta=10)
        self.assertAlmostEqual(pos["ZEC"]["cost"], 750, delta=8)
        stops = {o["pair"]: o for o in e.k.open_list() if o["ordertype"] == "stop-loss" and o["type"] == "sell"}
        zec_avg = pos["ZEC"]["cost"] / pos["ZEC"]["qty"]
        self.assertAlmostEqual(stops["ZECUSD"]["price"], zec_avg * (1 - 1.6 * 0.24), delta=zec_avg * 0.01)
        self.assertAlmostEqual(stops["ZECUSD"]["vol"], pos["ZEC"]["qty"], places=7)
        btc_avg = pos["BTC"]["cost"] / pos["BTC"]["qty"]
        self.assertAlmostEqual(stops["XBTUSD"]["price"], btc_avg * 0.55, delta=btc_avg * 0.005)    # core coin: disaster stop only
        self.assertFalse(e.k.open_list("STRK"))                                                  # starts later
        armed = [x for x in live.status(e.livep)["approved"] if x["armed"]]
        self.assertEqual(sorted((x["sym"], x["how"]) for x in armed), [("BTC", "limit"), ("BTC", "stop"), ("ETH", "limit")])

    def test_the_plan_never_spends_more_than_each_orders_dollars(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        for r in e.ledger()["orders"]:
            if r["side"] == "buy" and r["filled_qty"]:
                self.assertLessEqual(r["filled_cost"] + r["fee"], r["usd"] + 0.01, r["id"])

    def test_waits_for_money_then_buys(self):
        e = Env(usd=500.0); self.addCleanup(e.close)
        e.started(); live.approve("all", e.livep); e.sync()
        self.assertTrue(any("waiting for money" in x["note"] for x in live.status(e.livep)["approved"]))
        e.k.bal["ZUSD"] += 20000
        e.sync(); e.fill_and_sync()
        self.assertAlmostEqual(e.pos()["BTC"]["cost"], 3000, delta=20)

    def test_recovery_sweep_follows_the_plan(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        P = e.paper_ledger(); T = live.now_ts()
        feed = {("crypto", "BTC"): [bar(T + 60, 50000, 52500, 49900), bar(T + 360, 52600)], ("crypto", "ETH"): [bar(T + 360, 1500)]}
        C.settle(P, lambda k, s, since, now: feed.get((k, s), []), now=T + 400)
        self.assertTrue([o for o in P["orders"] if o.get("origin") == "sweep"])
        C.save(P, e.paper)
        e.k.move("BTC", 52600); e.k.move("ETH", 1500)
        e.sync(); e.fill_and_sync()
        pos = e.pos()
        self.assertAlmostEqual(pos["BTC"]["cost"], 5000, delta=60)      # catch-up + recovery buy + the swept dip order
        self.assertAlmostEqual(pos["ETH"]["cost"], 1700, delta=25)
        swept = [r for r in e.ledger()["orders"] if (r.get("paper_id") or "").startswith("sweep-")]
        self.assertTrue(swept and all(r["approved_by"].startswith("rule: recovery") for r in swept))

    def test_an_order_cancelled_in_the_plan_is_cancelled_on_kraken(self):
        e = self.e; e.started(); live.approve("all", e.livep)
        e.k.last["XBTUSD"] = 42500.0; e.sync()                        # within 8% of 40,000: the dip order goes to Kraken
        self.assertIn(("XBTUSD", "40000"), {(o["pair"], o["price_s"]) for o in e.k.open_list()})
        P = e.paper_ledger(); C.cancel(P, e.dip["id"], "changed my mind"); C.save(P, e.paper)
        e.sync()
        self.assertNotIn(("XBTUSD", "40000"), {(o["pair"], o["price_s"]) for o in e.k.open_list()})

    def test_new_orders_from_claude_wait_for_your_ok(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync()
        P = e.paper_ledger(); C.place(P, "buy", "SOL", "crypto", "new idea", usd=400, typ="limit", limit=55); C.save(P, e.paper)
        e.sync()
        self.assertFalse(e.k.open_list("SOL"))
        self.assertEqual([x["sym"] for x in live.status(e.livep)["awaiting"]], ["SOL"])

    def test_pause_takes_resting_buys_off_and_puts_them_back_on_resume(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync()
        buys = lambda: [o for o in e.k.open_list() if o["type"] == "buy"]
        n = len(buys()); self.assertGreater(n, 0)
        live.pause(e.livep, client=e.k)                                   # no buy can fill while paused (D-025)
        self.assertEqual(buys(), [])
        P = e.paper_ledger(); C.place(P, "buy", "SOL", "crypto", "x", usd=400, typ="limit", limit=55); C.save(P, e.paper)
        e.sync(); live.approve("all", e.livep); e.sync()
        self.assertEqual(buys(), [])
        self.assertTrue([o for o in e.k.open_list() if o["ordertype"] == "stop-loss"] or not e.pos())
        live.resume(e.livep); e.sync()
        self.assertEqual(len(buys()), n + 1)

    def test_a_dropped_connection_never_doubles_an_order(self):
        e = self.e; e.started(); live.approve("all", e.livep)
        e.k.drop_after_add = True
        e.sync(); e.sync()
        btc = [o for o in e.k.orders.values() if o["pair"] == "XBTUSD" and o["type"] == "buy" and o.get("post")]
        self.assertEqual(len(btc), 1)
        e.fill_and_sync()
        self.assertAlmostEqual(e.pos()["BTC"]["cost"], 3000, delta=20)

    def test_never_sells_coins_it_did_not_buy(self):
        e = Env(holdings={"BTC": 1.0}); self.addCleanup(e.close)
        e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        mine = e.pos()["BTC"]["qty"]
        P = e.paper_ledger(); C.place(P, "sell", "BTC", "crypto", "take profits", qty="all"); C.save(P, e.paper)
        e.sync(); live.approve("all", e.livep)
        for _ in range(3):
            e.sync(); e.k.fill_resting()
        e.sync()
        self.assertNotIn("BTC", e.pos())
        self.assertAlmostEqual(e.k.bal["XXBT"], 1.0, places=6)            # your own Bitcoin is untouched
        self.assertFalse([o for o in e.k.open_list("BTC") if o["type"] == "sell"])
        self.assertGreater(mine, 0)

    def test_a_stop_and_a_sale_are_never_on_kraken_together(self):
        e = Env(holdings={"ZEC": 5.0}); self.addCleanup(e.close)
        e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        P = e.paper_ledger(); C.place(P, "sell", "ZEC", "crypto", "trim", qty="all"); C.save(P, e.paper)
        e.sync(); live.approve("all", e.livep)
        for _ in range(4):
            e.sync()
            sells = [o for o in e.k.open_list("ZEC") if o["type"] == "sell"]
            self.assertLessEqual(len(sells), 1, sells)
            e.k.fill_resting(side="sell")
        self.assertNotIn("ZEC", e.pos())
        self.assertAlmostEqual(e.k.bal["XZEC"], 5.0, places=6)

    def test_expired_orders_come_off_kraken(self):
        e = self.e; e.started()
        P = e.paper_ledger(); now = e.now
        C.place(P, "buy", "SOL", "crypto", "short-lived", usd=300, typ="limit", limit=55, expires_ts=now + 600); C.save(P, e.paper)
        e.sync(); live.approve("all", e.livep); e.sync()
        self.assertTrue(e.k.open_list("SOL"))
        e.sync(now=now + 700)
        self.assertFalse(e.k.open_list("SOL"))
        r = next(r for r in e.ledger()["orders"] if r["sym"] == "SOL")
        self.assertEqual(r["status"], "expired")

    def test_kraken_busy_is_checked_not_refused(self):
        e = self.e; e.started(); live.approve("all", e.livep)
        real = e.k.add_order; state = {"n": 0}

        def busy_once(**p):
            state["n"] += 1
            if state["n"] == 1:
                raise live.KrakenError(["EService:Unavailable"])
            return real(**p)
        e.k.add_order = busy_once
        e.sync()
        self.assertFalse([r for r in e.ledger()["orders"] if r["status"] == "rejected"])
        for t in (300, 600, 960):                       # re-sent only on evidence it never landed (D-021)
            e.sync(now=e.now + t)
        e.fill_and_sync(now=e.now + 1000)
        self.assertAlmostEqual(e.pos()["BTC"]["cost"], 3000, delta=20)

    def test_one_balance_check_per_pass_not_per_order(self):
        e = self.e; e.started(); live.approve("all", e.livep)
        calls = {"n": 0}; real = e.k.balances

        def counting():
            calls["n"] += 1
            return real()
        e.k.balances = counting
        e.sync()
        self.assertLessEqual(calls["n"], 4)


class Maker(Base):
    def zec(self):
        return next(r for r in self.e.ledger()["orders"] if r["sym"] == "ZEC" and r.get("kind") == "catchup")

    def test_a_waiting_order_follows_the_price_up(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync()
        first = [o for o in e.k.open_list("ZEC") if o["type"] == "buy"][0]
        e.k.last["ZECUSD"] = 870.0                                     # the best bid moved up past ours
        e.sync(now=e.now + 100)
        cur = [o for o in e.k.open_list("ZEC") if o["type"] == "buy"]
        self.assertEqual(len(cur), 1)
        self.assertGreater(cur[0]["price"], first["price"])
        self.assertEqual(e.k.orders[first["txid"]]["status"], "canceled")
        self.assertIn("post", next(c[1]["oflags"] for c in reversed(e.k.calls) if c[0] == "AddOrder" and c[1]["pair"] == "ZECUSD"))

    def test_after_its_patience_the_rest_goes_as_a_capped_quick_order(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync()
        e.k.fill_resting("ZEC", fraction=0.4)                          # 40% filled while it waited
        e.sync(now=e.now + 700)                                         # 10 minutes of patience are over
        r = self.zec()
        self.assertEqual(r["status"], "filled")
        self.assertAlmostEqual(r["filled_cost"] + r["fee"], 750, delta=10)
        iocs = [c[1] for c in e.k.calls if c[0] == "AddOrder" and c[1]["pair"] == "ZECUSD" and c[1].get("timeinforce") == "IOC"]
        self.assertEqual(len(iocs), 1)
        self.assertLessEqual(float(iocs[0]["price"]), e.k.ask("ZECUSD") * 1.005 + 0.01)

    def test_a_post_only_bounce_is_posted_again(self):
        e = self.e; e.started(); live.approve("all", e.livep)
        real_add = e.k.add_order; state = {"n": 0}

        def jumpy(**p):                                                # the market drops while our order travels
            if "post" in p.get("oflags", "") and p["pair"] == "ZECUSD" and state["n"] == 0:
                state["n"] += 1; e.k.last["ZECUSD"] *= 0.99
            return real_add(**p)
        e.k.add_order = jumpy
        e.sync(); e.sync(now=e.now + 5)
        self.assertEqual(e.k.post_only_cancels, 1)
        self.assertEqual(len([o for o in e.k.open_list("ZEC") if o["type"] == "buy"]), 1)
        self.assertEqual(self.zec()["post_bounces"], 1)

    def test_fills_are_counted_across_every_order_it_took(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync()
        for i in range(3):                                             # fill a bit, the price moves up, it follows
            e.k.fill_resting("ZEC", fraction=0.25)
            e.k.last["ZECUSD"] = 860.0 + 5 * (i + 1)
            e.sync(now=e.now + 100 * (i + 1))
        r = self.zec()
        fills = [f for f in e.ledger()["fill_log"] if f["id"] == r["id"]]
        self.assertAlmostEqual(sum(f["cost"] for f in fills), r["filled_cost"], places=6)
        self.assertAlmostEqual(sum(f["qty"] for f in fills), r["filled_qty"], places=10)
        self.assertLessEqual(r["filled_cost"] + r["fee"], 750 + 0.01)


class Armed(Base):
    def test_far_dip_orders_stay_on_this_pc_and_hold_no_cash(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync()
        self.assertNotIn(("XBTUSD", "40000"), {(o["pair"], o["price_s"]) for o in e.k.open_list()})
        r = next(r for r in e.ledger()["orders"] if r.get("paper_id") == e.dip["id"])
        self.assertEqual(r["status"], "approved"); self.assertTrue(r["note"].startswith("armed"))

    def test_a_dip_order_goes_to_kraken_within_8_percent_and_fills_there(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        before = e.pos()["BTC"]["cost"]
        e.k.last["XBTUSD"] = 42800.0; e.sync()
        self.assertIn(("XBTUSD", "40000"), {(o["pair"], o["price_s"]) for o in e.k.open_list()})
        e.k.move("BTC", 39900); e.sync()
        self.assertAlmostEqual(e.pos()["BTC"]["cost"] - before, 1000, delta=5)

    def test_a_dip_order_comes_back_off_kraken_if_the_price_runs_away(self):
        e = self.e; e.started(); live.approve("all", e.livep)
        e.k.last["XBTUSD"] = 42800.0; e.sync()
        e.k.last["XBTUSD"] = 47000.0; e.sync(now=e.now + 60)
        self.assertNotIn(("XBTUSD", "40000"), {(o["pair"], o["price_s"]) for o in e.k.open_list()})
        r = next(r for r in e.ledger()["orders"] if r.get("paper_id") == e.dip["id"])
        self.assertEqual(r["status"], "approved")
        e.k.last["XBTUSD"] = 42800.0; e.sync(now=e.now + 120)          # and goes back when it's near again
        self.assertIn(("XBTUSD", "40000"), {(o["pair"], o["price_s"]) for o in e.k.open_list()})

    def test_a_recovery_buy_fires_when_the_price_gets_there(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        before = e.pos()["BTC"]["cost"]
        e.k.move("BTC", 51000); e.sync()
        self.assertAlmostEqual(e.pos()["BTC"]["cost"], before, delta=1)
        e.k.move("BTC", 52100); e.sync()
        self.assertAlmostEqual(e.pos()["BTC"]["cost"] - before, 1000, delta=10)
        self.assertTrue([c for c in e.k.calls if c[0] == "AddOrder" and c[1]["pair"] == "XBTUSD" and c[1].get("timeinforce") == "IOC"
                         and c[1]["type"] == "buy" and float(c[1]["price"]) > 52000])


class Modes(Base):
    def test_auto_needs_you_to_type_AUTO(self):
        e = self.e; e.started()
        for typed in (None, "", "auto", "yes"):
            with self.assertRaises(live.SetupError):
                live.set_mode("auto", typed, e.livep)
        self.assertEqual(e.ledger()["mode"], "approve")

    def test_auto_approves_whats_waiting_but_new_ideas_still_wait(self):
        e = self.e; e.started(); live.set_mode("auto", "AUTO", e.livep)
        L = e.ledger()
        self.assertFalse([r for r in L["orders"] if r["status"] == "awaiting_approval"])
        self.assertEqual(len([r for r in L["orders"] if r["status"] == "manual"]), 1)      # stock steps stay with you
        P = e.paper_ledger(); C.place(P, "buy", "SOL", "crypto", "new idea", usd=400, typ="limit", limit=55); C.save(P, e.paper)
        e.sync()
        self.assertFalse(e.k.open_list("SOL"))                                          # a NEW idea from Claude waits for the owner
        self.assertEqual([x["sym"] for x in live.status(e.livep)["awaiting"]], ["SOL"])
        self.assertTrue(any("needs your OK" in x["text"] or "waiting for your OK" in x["text"] for x in e.ledger()["events"]))

    def test_new_ideas_can_go_out_in_auto_if_the_owner_allows_it(self):
        e = self.e; e.s["auto_new_plan_orders"] = True
        e.started(); live.set_mode("auto", "AUTO", e.livep)
        P = e.paper_ledger(); C.place(P, "buy", "SOL", "crypto", "new idea", usd=400, typ="limit", limit=55); C.save(P, e.paper)
        e.sync()
        self.assertTrue(e.k.open_list("SOL"))

    def test_stop_button_cancels_everything_and_goes_back_to_approve(self):
        e = self.e; e.started(auto=True); e.sync(); e.fill_and_sync()
        self.assertTrue(e.k.open_list())
        live.kill(e.livep, client=e.k)
        self.assertFalse(e.k.open_list())
        L = e.ledger()
        self.assertFalse(L["enabled"]); self.assertEqual(L["mode"], "approve")
        self.assertIn("BTC", live.positions(L))                         # coins stay in the account
        e.sync()
        self.assertFalse(e.k.open_list())


class Exits(Base):
    def opened(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        return e.pos()

    def test_a_third_sells_at_plus_50_then_the_rest_is_restopped(self):
        e = self.e; q0 = self.opened()["ZEC"]["qty"]
        e.k.move("ZEC", 860 * 1.55); e.sync()
        sells = [o for o in e.k.open_list("ZEC") if o["type"] == "sell" and o["ordertype"] == "limit"]
        self.assertEqual(len(sells), 1)
        self.assertTrue(sells[0]["post"])
        self.assertAlmostEqual(sells[0]["vol"], q0 / 3, delta=q0 * 0.002)
        stops = [o for o in e.k.open_list("ZEC") if o["ordertype"] == "stop-loss"]
        self.assertEqual(len(stops), 1)                                   # the other two thirds keep their stop (P0-05)
        self.assertAlmostEqual(stops[0]["vol"] + sells[0]["vol"], q0, delta=q0 * 0.002)
        self.assertGreaterEqual(live.coverage(e.ledger(), "ZEC", q0), 0.999)
        e.k.fill_resting("ZEC", side="sell"); e.sync()
        self.assertAlmostEqual(e.pos()["ZEC"]["qty"], q0 * 2 / 3, delta=q0 * 0.002)
        stops = [o for o in e.k.open_list("ZEC") if o["ordertype"] == "stop-loss"]
        self.assertEqual(len(stops), 1)
        self.assertAlmostEqual(stops[0]["vol"], e.pos()["ZEC"]["qty"], places=7)
        e.k.move("ZEC", 860 * 1.9); e.sync(); e.sync()
        self.assertAlmostEqual(e.pos()["ZEC"]["qty"], q0 * 2 / 3, delta=q0 * 0.002)       # only once

    def test_a_crash_through_the_hard_stop_sells_everything(self):
        e = self.e; self.opened()
        e.k.move("ZEC", 860 * 0.5); e.sync()
        self.assertNotIn("ZEC", e.pos())
        self.assertFalse(e.k.open_list("ZEC"))
        L = e.ledger()
        self.assertNotIn("ZEC", L["exits"]); self.assertIn("ZEC", L["last_exit_ts"])

    def test_a_dip_during_the_day_does_not_sell(self):
        e = self.e; pos = self.opened()
        avg = pos["ZEC"]["cost"] / pos["ZEC"]["qty"]
        e.k.last["ZECUSD"] = avg * 0.70                                 # 30% down intraday: below the soft stop, above the hard one
        e.sync(now=e.now + 600)
        self.assertAlmostEqual(e.pos()["ZEC"]["qty"], pos["ZEC"]["qty"], places=9)

    def test_a_daily_close_below_the_soft_stop_sells_at_once(self):
        e = self.e; pos = self.opened()
        avg = pos["ZEC"]["cost"] / pos["ZEC"]["qty"]
        tomorrow = e.now + DAY
        e.k.set_bars("ZEC", [860.0] * 60 + [avg * 0.74], end_ts=tomorrow, ranges=0.08)    # closed 26% down: past the 24% room
        e.k.last["ZECUSD"] = avg * 0.74
        e.sync(now=tomorrow)
        self.assertNotIn("ZEC", e.pos())
        quick = [c for c in e.k.calls if c[0] == "AddOrder" and c[1]["pair"] == "ZECUSD" and c[1]["type"] == "sell"
                 and c[1].get("timeinforce") == "IOC"]
        self.assertEqual(len(quick), 1)

    def test_the_stop_follows_new_highs_and_never_comes_down(self):
        e = self.e; pos = self.opened()
        avg = pos["ZEC"]["cost"] / pos["ZEC"]["qty"]
        t1 = e.now + DAY
        e.k.set_bars("ZEC", [860.0] * 60 + [avg * 1.3], end_ts=t1, ranges=0.08); e.k.last["ZECUSD"] = avg * 1.3
        e.sync(now=t1)
        soft1 = e.ledger()["exits"]["ZEC"]["soft"]
        self.assertGreater(soft1, avg * 0.85)
        hard = [o for o in e.k.open_list("ZEC") if o["ordertype"] == "stop-loss"]
        self.assertEqual(len(hard), 1); self.assertGreater(hard[0]["price"], avg * 0.7)
        t2 = t1 + DAY
        e.k.set_bars("ZEC", [860.0] * 60 + [avg * 1.3, avg * 1.1], end_ts=t2, ranges=0.08); e.k.last["ZECUSD"] = avg * 1.1
        e.sync(now=t2)
        self.assertEqual(e.ledger()["exits"]["ZEC"]["soft"], soft1)
        self.assertIn("ZEC", e.pos())

    def test_after_a_parabolic_run_the_stop_trails_twice_as_close(self):
        e = self.e; self.opened()
        t1 = e.now + DAY
        e.k.set_bars("ZEC", [860.0] * 60 + [860 * 2.6], end_ts=t1, ranges=0.08, vols=[1e6] * 60 + [2e7])
        e.k.last["ZECUSD"] = 860 * 2.6
        e.sync(now=t1)
        st = e.ledger()["exits"]["ZEC"]
        self.assertIn("parabolic", st["tight"] or "")
        self.assertGreater(st["soft"], 860 * 2.6 * 0.8)

    def test_a_token_unlock_tightens_the_stop(self):
        e = self.e; self.opened()
        t1 = e.now + DAY
        day = time.strftime("%Y-%m-%d", time.gmtime(t1 + DAY))
        e.k.set_bars("ZEC", [860.0] * 60 + [860 * 1.2], end_ts=t1, ranges=0.08); e.k.last["ZECUSD"] = 860 * 1.2
        with mock.patch.object(live, "_unlocks", lambda: {"ZEC": [day, day]}):
            e.sync(now=t1)
        self.assertIn("unlock", e.ledger()["exits"]["ZEC"]["tight"] or "")

    def test_core_coins_only_get_the_disaster_stop(self):
        e = self.e; pos = self.opened()
        avg = pos["ETH"]["cost"] / pos["ETH"]["qty"]
        t1 = e.now + DAY
        e.k.set_bars("ETH", [1340.0] * 60 + [avg * 0.65], end_ts=t1, ranges=0.08); e.k.last["ETHUSD"] = avg * 0.65
        e.sync(now=t1)
        self.assertFalse([f for f in e.ledger()["fill_log"] if f["sym"] == "ETH" and f["side"] == "sell"])


class Autopilot(Base):
    settings = {"books": {"momentum": "live", "theme": "live", "add": "live"}}     # these tests exercise live books on purpose

    def scan(self, sym="NEAR", close=2.85, surge=4.0, room=0.2):
        self.e.write("momentum_scan.json", {"ts": self.e.now - 60, "day": time.strftime("%Y-%m-%d", time.gmtime(self.e.now)),
                                            "checked": 120, "signals": [{"sym": sym, "alt": live.altname(sym), "close": close,
                                                                         "close_ts": self.e.now - 60, "surge": surge, "room": room,
                                                                         "median_dollar_vol": 5e6}]})

    def hot_ai(self, near_last=2.7, near_dv=3e6):
        e = self.e
        e.write("news_heat.json", {"ts": e.now - 60, "heat": {"ai": 14}, "hot": ["ai"], "headlines": 80})
        e.k.set_bars("NEAR", [2.5] * 60, end_ts=e.now, ranges=0.04, vols=[1e6] * 60)
        e.k.last["NEARUSD"] = near_last; e.k.dv24["NEARUSD"] = near_dv
        e.k.dv24["TAOUSD"] = 1e6

    def test_momentum_signals_wait_for_you_in_approve_mode(self):
        e = self.e; e.started(); self.scan()
        e.sync()
        aw = [x for x in live.status(e.livep)["awaiting"] if x["book"] == "momentum"]
        self.assertEqual([x["sym"] for x in aw], ["NEAR"])
        self.assertAlmostEqual(aw[0]["usd"], 0.025 * e.ledger()["budget_usd"] / (1.6 * 0.2 + 0.012), delta=1)
        e.sync()
        self.assertEqual(len([r for r in e.ledger()["orders"] if r.get("book") == "momentum"]), 1)    # one buy per signal

    def test_momentum_buys_go_out_on_their_own_in_auto_mode_and_never_chase(self):
        e = self.e; e.started(auto=True); self.scan()
        e.k.last["NEARUSD"] = 2.85 * 1.08                                # ran 8% past the signal: more than the 5% it will chase
        e.sync()
        r = next(r for r in e.ledger()["orders"] if r.get("book") == "momentum")
        self.assertEqual(r["approved_by"], "auto mode")
        near = [o for o in e.k.open_list("NEAR") if o["type"] == "buy"]
        self.assertEqual(len(near), 1)
        self.assertLessEqual(near[0]["price"], 2.85 * 1.05 + 1e-9)        # waits at the most it will pay

    def test_no_rebuying_a_coin_sold_in_the_last_5_days(self):
        e = self.e; e.started(auto=True); self.scan()
        e.edit(lambda L: L.setdefault("last_exit_ts", {}).update(NEAR=e.now - 2 * DAY))
        e.sync()
        self.assertFalse([r for r in e.ledger()["orders"] if r.get("book") == "momentum"])

    def test_a_hot_news_theme_buys_the_coins_the_market_is_rewarding(self):
        e = self.e; e.started(auto=True); self.hot_ai()
        e.sync()
        th = [r for r in e.ledger()["orders"] if r.get("book") == "theme"]
        self.assertEqual([(r["sym"], r["theme"]) for r in th], [("NEAR", "ai")])
        self.assertTrue(e.k.open_list("NEAR"))

    def test_theme_buys_dont_chase_a_coin_that_already_ran(self):
        e = self.e; e.started(auto=True); self.hot_ai(near_last=2.55 * 1.7)
        e.sync()
        self.assertFalse([r for r in e.ledger()["orders"] if r.get("book") == "theme"])

    def test_theme_buys_need_the_volume_too(self):
        e = self.e; e.started(auto=True); self.hot_ai(near_dv=1.2e6)
        e.sync()
        self.assertFalse([r for r in e.ledger()["orders"] if r.get("book") == "theme"])

    def test_no_new_buys_into_a_token_unlock(self):
        e = self.e; e.started(auto=True); self.hot_ai()
        day = time.strftime("%Y-%m-%d", time.gmtime(e.now + DAY))
        with mock.patch.object(live, "_unlocks", lambda: {"NEAR": [day, day]}):
            e.sync()
        self.assertFalse([r for r in e.ledger()["orders"] if r.get("book") == "theme"])

    def test_claudes_deep_dip_order_does_not_block_a_theme_buy(self):
        e = self.e; e.started(auto=True)
        e.add(sym="NEAR", side="buy", how="limit", price=1.5, usd=300, kind="plan", book="plan")
        self.hot_ai(); e.sync()
        self.assertEqual([r["sym"] for r in e.ledger()["orders"] if r.get("book") == "theme"], ["NEAR"])

    def test_adds_to_a_winner_with_profit_the_stop_has_locked_in(self):
        e = self.e; e.started(auto=True)
        e.add(kind="momentum", book="momentum", sym="NEAR", side="buy", how="now", usd=1000.0, exec="taker")
        e.sync()
        p = e.pos()["NEAR"]; avg = p["cost"] / p["qty"]
        t1 = e.now + DAY
        closes = [2.85] * 60 + [avg * 2.0]
        e.k.set_bars("NEAR", closes, end_ts=t1, ranges=0.03, vols=[1e6] * 60 + [1.3e6])
        e.k.last["NEARUSD"] = avg * 2.0

        def matured(L):                       # as if it had climbed for weeks: a third sold, stop well above cost
            st = L["exits"]["NEAR"]
            st.update(soft=avg * 1.7, peak=avg * 1.99, part_done=True)
        e.edit(matured)
        e.sync(now=t1)
        adds = [r for r in e.ledger()["orders"] if r.get("kind") == "add"]
        self.assertEqual(len(adds), 1)
        a = adds[0]
        self.assertAlmostEqual(a["usd"], p["cost"], delta=2)              # at most the size of the first buy
        new_avg = (p["cost"] + a["usd"]) / (p["qty"] + a["usd"] / (avg * 2.0 * 1.001))
        self.assertLess(new_avg, avg * 1.7)                               # the stop still covers the whole position
        e.sync(now=t1 + 60)
        self.assertEqual(len([r for r in e.ledger()["orders"] if r.get("kind") == "add"]), 1)   # one look per daily close

    def test_no_add_when_buyers_are_fading(self):
        e = self.e; e.started(auto=True)
        e.add(kind="momentum", book="momentum", sym="NEAR", side="buy", how="now", usd=1000.0, exec="taker")
        e.sync()
        p = e.pos()["NEAR"]; avg = p["cost"] / p["qty"]
        t1 = e.now + DAY
        e.k.set_bars("NEAR", [2.85] * 60 + [avg * 2.0], end_ts=t1, ranges=0.03, vols=[1e6] * 60 + [4e5])
        e.k.last["NEARUSD"] = avg * 2.0
        e.edit(lambda L: L["exits"]["NEAR"].update(soft=avg * 1.7, peak=avg * 1.99, part_done=True))
        e.sync(now=t1)
        self.assertFalse([r for r in e.ledger()["orders"] if r.get("kind") == "add"])


class Shadow(Base):
    """By default momentum and themes are SHADOW: logged and graded, no money."""
    def scan(self):
        Autopilot.scan(self)

    def hot_ai(self, **kw):
        Autopilot.hot_ai(self, **kw)

    def test_signals_are_logged_not_traded(self):
        e = self.e; e.started(auto=True); self.scan(); self.hot_ai()
        n_add = sum(1 for c in e.k.calls if c[0] == "AddOrder")
        e.sync()
        L = e.ledger()
        self.assertEqual(sorted((x["book"], x["sym"]) for x in L["shadow"]), [("momentum", "NEAR"), ("theme", "NEAR")])
        self.assertFalse([r for r in L["orders"] if r.get("book") in ("momentum", "theme")])
        self.assertFalse([c for c in e.k.calls[n_add:] if c[0] == "AddOrder" and c[1]["pair"] == "NEARUSD"])
        e.sync(now=e.now + 3700)                                        # an hour later: no duplicate shadow entries
        self.assertEqual(len(e.ledger()["shadow"]), 2)

    def test_shadow_signals_are_graded_against_btc(self):
        e = self.e; e.started(); self.scan(); e.sync()
        t_sig = e.now
        closes = [2.85] * 60 + [2.85 * (1 + 0.01 * d) for d in range(1, 32)]
        later = t_sig + 31 * DAY
        e.k.set_bars("NEAR", closes, end_ts=later, ranges=0.04)
        e.k.set_bars("BTC", [43800.0] * 91, end_ts=later, ranges=0.04)
        e.sync(now=later)
        g = e.ledger()["shadow"][0]
        # exact windows (R-04): the first daily close at least 7 / 30 full days after the signal was detected
        self.assertAlmostEqual(g["r7"], 2.85 * 1.08 / 2.85 - 1 - 0.012, places=3)
        self.assertAlmostEqual(g["r30"], 2.85 * 1.31 / 2.85 - 1 - 0.012, places=3)
        self.assertGreaterEqual(g["t7"] - g["ts"], 7 * DAY); self.assertLess(g["t7"] - g["ts"], 8 * DAY)
        self.assertEqual(g["price_source"], "ticker"); self.assertAlmostEqual(g["btc_price"], 43800.0)
        self.assertAlmostEqual(g["b30"], 0.0, places=6)                  # BTC over the same window, from its price then
        summ = live.status(e.livep)["shadow"]["summary"]["momentum"]
        self.assertEqual((summ["signals"], summ["graded30"], summ["win30"]), (1, 1, 100))
        self.assertAlmostEqual(summ["vs_btc30"], (0.31 - 0.012) * 100, places=1)

    def test_shadow_runs_even_before_live_trading_starts(self):
        e = self.e
        live.test_order(e.livep, client=e.k)                            # set up, but Claude's plan not loaded
        self.scan(); self.hot_ai()
        n_add = sum(1 for c in e.k.calls if c[0] == "AddOrder")
        e.sync()
        L = e.ledger()
        self.assertFalse(L["started_ts"])
        self.assertEqual(sorted((x["book"], x["sym"]) for x in L["shadow"]), [("momentum", "NEAR"), ("theme", "NEAR")])
        self.assertEqual(sum(1 for c in e.k.calls if c[0] == "AddOrder"), n_add)     # no orders at all

    def test_a_live_book_is_still_shadow_before_live_trading_starts(self):
        e = self.e; e.s["books"] = {"momentum": "live", "theme": "live", "add": "live"}
        live.test_order(e.livep, client=e.k); self.scan()
        n_add = sum(1 for c in e.k.calls if c[0] == "AddOrder")
        e.sync()
        self.assertEqual(sum(1 for c in e.k.calls if c[0] == "AddOrder"), n_add)
        self.assertFalse([r for r in e.ledger()["orders"] if r.get("book") == "momentum"])
        self.assertEqual([x["book"] for x in e.ledger()["shadow"]], ["momentum"])

    def test_adding_to_winners_is_off_by_default(self):
        self.assertEqual(A.book_mode(A.settings(live.settings()), "add"), "off")


class Controls(Base):
    def opened(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        return e.pos()

    def test_pause_buying_holds_buys_but_exits_keep_working(self):
        e = self.e; pos = self.opened()
        live.pause(e.livep)
        rid = e.add(sym="SOL", side="buy", how="now", usd=300)
        avg = pos["ZEC"]["cost"] / pos["ZEC"]["qty"]
        tomorrow = e.now + DAY
        e.k.set_bars("ZEC", [860.0] * 60 + [avg * 0.74], end_ts=tomorrow, ranges=0.08); e.k.last["ZECUSD"] = avg * 0.74
        e.sync(now=tomorrow)
        self.assertIn("buying is paused", e.get(rid)["note"])
        self.assertNotIn("ZEC", e.pos())                                # the daily-close stop still sold
        self.assertTrue([o for o in e.k.open_list("BTC") if o["ordertype"] == "stop-loss"])

    def test_cancel_waiting_buys_keeps_the_stops(self):
        e = self.e; self.opened()
        e.k.last["XBTUSD"] = 42800.0; e.sync()                          # the 40k dip order goes to Kraken
        self.assertIn(("XBTUSD", "40000"), {(o["pair"], o["price_s"]) for o in e.k.open_list()})
        stops = len([o for o in e.k.open_list() if o["ordertype"] == "stop-loss"])
        n = live.cancel_buys(e.livep, client=e.k)
        self.assertGreaterEqual(n, 1)
        self.assertFalse([o for o in e.k.open_list() if o["type"] == "buy"])
        self.assertEqual(len([o for o in e.k.open_list() if o["ordertype"] == "stop-loss"]), stops)
        self.assertTrue(all(r["status"] != "approved" for r in e.ledger()["orders"] if r["side"] == "buy"))


class Breaker(Base):
    def crash(self):
        e = self.e; e.started(auto=True); e.sync(); e.fill_and_sync()
        e.edit(lambda L: L.update(budget_usd=7500.0))
        for sym in ("BTC", "ETH", "ZEC"):
            e.k.last[live.altname(sym)] *= 0.6
        e.sync(now=e.now + 60)

    def test_a_big_loss_stops_new_buys_but_not_exits(self):
        e = self.e; e.s["books"] = {"momentum": "shadow", "theme": "live", "add": "off"}; self.crash()
        L = e.ledger()
        self.assertTrue(L["breaker"])
        rid = e.add(kind="theme", book="theme", sym="NEAR", side="buy", how="now", usd=300.0)
        e.sync(now=e.now + 120)
        self.assertIn("circuit breaker", e.get(rid)["note"])
        self.assertTrue([o for o in e.k.open_list() if o["ordertype"] == "stop-loss"])          # stops stay in place

    def test_the_crash_plans_core_dip_buys_still_work(self):
        e = self.e
        self.crash()                                                     # BTC fell far below 40,000: the dip order buys
        dip = next(r for r in e.ledger()["orders"] if r.get("paper_id") == e.dip["id"])
        self.assertEqual(dip["status"], "filled")
        self.assertAlmostEqual(dip["filled_cost"] + dip["fee"], 1000, delta=10)     # its full dollars, at about the market

    def test_reset_lets_buys_resume_and_measures_from_there(self):
        e = self.e; e.s["books"] = {"momentum": "shadow", "theme": "live", "add": "off"}; self.crash()
        self.assertTrue(live.reset_breaker(e.livep))
        e.sync(now=e.now + 120)
        self.assertFalse(e.ledger()["breaker"])
        rid = e.add(kind="theme", book="theme", sym="NEAR", side="buy", how="now", usd=300.0)
        e.sync(now=e.now + 180)
        self.assertNotIn("circuit breaker", e.get(rid)["note"])


class Maintenance(Base):
    def test_no_trading_pass_while_an_update_is_installing(self):
        e = self.e; e.started(); live.approve("all", e.livep)
        adds = lambda: len([c for c in e.k.calls if c[0] == "AddOrder"])
        n = adds()                                                        # the $10 test order from setup
        open(os.path.join(e.dir, live.MAINT_FLAG), "w").close()
        e.sync()
        self.assertEqual(adds(), n)                                       # nothing sent while the installer works
        os.remove(os.path.join(e.dir, live.MAINT_FLAG))
        e.sync()
        self.assertGreater(adds(), n)


class Records(Base):
    def rows(self):
        import csv
        with open(os.path.join(self.e.dir, "live_trades.csv"), newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def test_every_fill_goes_into_the_trade_log_once(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        rows = self.rows()
        self.assertEqual(sorted(r["coin"] for r in rows), ["BTC", "BTC", "ETH", "ZEC"])
        self.assertTrue(all(float(r["fee_usd"]) > 0 and float(r["net_usd"]) < 0 for r in rows))
        e.sync()
        self.assertEqual(len(self.rows()), 4)

    def test_an_older_ledger_is_upgraded_and_its_fills_logged(self):
        e = self.e
        old = {"version": 1, "enabled": False, "budget_usd": 14000.0, "scale": 1.0, "started_ts": None,
               "test": {"ts": e.now - 7200, "id": "lv-1001", "ok": True, "qty": 0.00025, "price": 40000.0, "note": ""},
               "orders": [{"id": "lv-1001", "created_ts": e.now - 7200, "status": "filled", "filled_qty": 0.00025, "filled_cost": 10.0,
                           "fee": 0.08, "attempts": 1, "paper_id": None, "price": None, "usd": 10.0, "qty": None, "note": "",
                           "kind": "test", "sym": "BTC", "side": "buy", "how": "now", "filled_ts": e.now - 7190,
                           "avg_price": 40000.0, "txid": "OABCDE-FGHIJ-KLMNOP", "sent_how": "now", "sent_ts": e.now - 7200}],
               "events": [], "exits": {}, "prices": {}, "kraken_usd": None, "last_sync": None}
        C.save(old, e.livep)
        L = live.load_live(e.livep)
        self.assertEqual((L["mode"], L["version"], len(L["fill_log"])), ("approve", 2, 1))
        self.assertEqual(live.positions(L)["BTC"]["book"], "plan")
        live.start(e.livep, e.paper)
        e.sync()
        self.assertEqual(len(self.rows()), 1)

    def test_phone_alerts_go_to_your_private_topic(self):
        e = self.e; e.started()
        a = live.alerts(True, e.livep)
        self.assertTrue(a["topic"].startswith("tideline-") and len(a["topic"]) >= 25)
        sent = []

        def opener(req, timeout):
            sent.append((req.full_url, req.get_header("Title"), req.data.decode()))
            return io.BytesIO(b"")
        live.approve("all", e.livep)
        live.sync(e.livep, e.paper, client=e.k, now=e.now, opener=opener)
        e.k.fill_resting()
        live.sync(e.livep, e.paper, client=e.k, now=e.now, opener=opener)
        self.assertTrue(any(t.startswith("Bought BTC") for _, t, _ in sent), sent)
        self.assertTrue(all(u.endswith("/" + a["topic"]) for u, _, _ in sent))
        self.assertEqual(e.ledger()["outbox"], [])

    def test_with_alerts_off_nothing_leaves_this_pc(self):
        e = self.e; e.started(); live.approve("all", e.livep)
        sent = []
        live.sync(e.livep, e.paper, client=e.k, now=e.now, opener=lambda req, timeout: sent.append(req))
        self.assertEqual(sent, [])

    def test_fee_tier_is_read_from_your_account(self):
        e = self.e; e.k.fee_tier.update(taker=0.006, maker=0.003); e.started(); e.sync()
        self.assertEqual(live.status(e.livep)["fees"]["maker"], 0.003)

    def test_without_permission_the_starting_tier_is_used(self):
        e = self.e; e.k.permission_denied = {"TradeVolume"}; e.started(); e.sync()
        st = live.status(e.livep)
        self.assertEqual((st["fees"]["maker"], st["fees"]["taker"]), (0.004, 0.008))
        self.assertTrue(st["last_sync"]["ok"])


class Limits(Base):
    def setUp(self):
        super().setUp(); self.e.started()

    def test_per_order_limit(self):
        rid = self.e.add(sym="BTC", side="buy", how="limit", price=43000, usd=4500)
        self.e.sync()
        r = self.e.get(rid); self.assertEqual(r["status"], "rejected"); self.assertIn("per-order", r["note"])

    def test_noncore_limit(self):
        e = self.e; live.approve("all", e.livep); e.sync(); e.fill_and_sync()      # ZEC catch-up: about $750
        rid = e.add(sym="ZEC", side="buy", how="limit", price=850, usd=800)
        e.sync()
        self.assertIn("more than $1,400", e.get(rid)["note"])

    def test_budget_holds_the_buy_until_money_comes_back(self):
        e = self.e; e.edit(lambda L: L.update(budget_usd=2000.0))
        rid = e.add(sym="BTC", side="buy", how="limit", price=43000, usd=2500)
        e.sync()
        r = e.get(rid); self.assertEqual(r["status"], "approved"); self.assertIn("budget", r["note"])

    def test_plan_coins_must_be_on_the_allowed_list(self):
        rid = self.e.add(sym="DOGE", side="buy", how="now", usd=50)
        self.e.sync()
        self.assertIn("allowed list", self.e.get(rid)["note"])

    def test_stablecoins_are_never_traded(self):
        rid = self.e.add(sym="USDC", book="momentum", kind="momentum", side="buy", how="now", usd=50)
        self.e.sync()
        self.assertEqual(self.e.get(rid)["status"], "rejected")

    def test_daily_limit_for_buy_now_orders(self):
        e = self.e; e.s["per_day_max_usd"] = 1000.0
        rid = e.add(sym="SOL", side="buy", how="now", usd=995)
        e.sync()
        r = e.get(rid); self.assertEqual(r["status"], "approved"); self.assertIn("used up", r["note"])


class PartialFills(Base):
    settings = {"maker_first": False, "per_day_max_usd": 100000.0}

    def test_a_partly_filled_quick_buy_tries_the_rest_at_most_twice_more(self):
        e = self.e; e.started(); e.k.ioc_fill_fraction = 0.5
        live.approve("all", e.livep)
        for _ in range(5):
            e.sync()
        iocs = [c for c in e.k.calls if c[0] == "AddOrder" and c[1]["pair"] == "XBTUSD" and c[1].get("timeinforce") == "IOC"
                and c[1]["type"] == "buy"]
        self.assertEqual(len(iocs), 1 + 3)                                # the test order, then the catch-up: 3 tries
        r = next(r for r in e.ledger()["orders"] if r["sym"] == "BTC" and r.get("kind") == "catchup")
        self.assertEqual(r["status"], "filled")
        self.assertAlmostEqual(r["filled_cost"] + r["fee"], 2990 * (1 - 0.5 ** 3), delta=30)
        self.assertLessEqual(live.now_spent_today(e.ledger()), 100000)


class ScanAndNews(Base):
    def test_the_daily_scan_finds_breakouts(self):
        e = self.e
        e.k.set_bars("NEAR", [1.0] * 100 + [1.3], end_ts=e.now, ranges=0.04, vols=[1e6] * 100 + [5e6])
        res = A.scan(e.k, e.now, A.settings(live.settings()), out_path=os.path.join(e.dir, "momentum_scan.json"), pause=0)
        self.assertEqual([x["sym"] for x in res["signals"]], ["NEAR"])
        self.assertEqual(A.load_scan(os.path.join(e.dir, "momentum_scan.json"))["signals"][0]["sym"], "NEAR")
        udir = os.path.join(e.dir, "universe")
        rows = []
        for f in os.listdir(udir):
            with open(os.path.join(udir, f), encoding="utf-8") as fh:
                rows += [json.loads(x) for x in fh]
        self.assertEqual(len(rows), 1)
        self.assertIn("NEAR", rows[0]["coins"]); self.assertNotIn("BTC", rows[0]["coins"])

    def test_news_heat_marks_a_theme_hot_then_compares_with_normal(self):
        e = self.e
        titles = ["Quantum computers could crack old wallets"] * 9 + ["Bitcoin holds steady"] * 20
        res = live.run_news(e.livep, fetch_titles=lambda: titles, now=e.now)
        self.assertIn("quantum", res["hot"])
        self.assertTrue(os.path.exists(os.path.join(e.dir, "news_heat.json")))
        hist = [{"day": f"2026-11-{d:02d}", "heat": {"quantum": 7}} for d in range(20, 27)]
        C.save(hist, os.path.join(e.dir, "theme_history.json"))
        res = live.run_news(e.livep, fetch_titles=lambda: titles, now=e.now)
        self.assertNotIn("quantum", res["hot"])                           # 9 is normal when it's been ~7 a day


class Status(Base):
    def test_status_shows_stops_books_and_the_autopilot(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        st = live.status(e.livep)
        zec = next(p for p in st["positions"] if p["sym"] == "ZEC")
        self.assertTrue(zec["soft"] and zec["hard"] and zec["soft"] > zec["hard"])
        self.assertEqual(zec["book"], "plan")
        self.assertIn("plan", st["books"])
        for k_ in ("mode", "breaker", "fees", "alerts", "momentum", "themes", "trades_csv"):
            self.assertIn(k_, st)
        json.dumps(st)


if __name__ == "__main__":
    unittest.main()
