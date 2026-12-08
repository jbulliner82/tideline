"""ChatGPT's 12 independent probes (audit/chatgpt/tideline_v5_audit_probes.py, Dec 5 2026), turned into regression tests
that assert the SAFE outcome. On the v5 code each of these fails; see audit/RESPONSE_TO_CHATGPT_V5_AUDIT.md."""
import os, sys, tempfile, time, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, HERE)
import challenge as C
import live
import autopilot as A
from test_live import Env, Base, DAY


class P0_01_EmergencyStopSurvivesANetworkFailure(Base):
    def test_auto_is_off_and_saved_even_if_kraken_is_unreachable(self):
        e = self.e; e.started(auto=True); e.sync(); e.fill_and_sync()
        with mock.patch.object(e.k, "cancel", side_effect=live.NetworkError("offline")):
            try:
                live.kill(e.livep, client=e.k)
            except live.NetworkError:
                pass
        L = e.ledger()
        self.assertFalse(L["enabled"]); self.assertEqual(L["mode"], "approve")


class P0_02_ShadowBooksCanNeverReachKraken(Base):
    def test_an_approved_momentum_order_is_refused_at_the_gateway_while_momentum_is_shadow(self):
        e = self.e; e.started(auto=True)
        rid = e.add(sym="ALGO", side="buy", how="now", usd=200, book="momentum", kind="momentum", exec="taker")
        e.sync()
        r = e.get(rid)
        self.assertEqual(A.book_mode(A.settings(e.s), "momentum"), "shadow")
        self.assertEqual((r["status"], r["filled_qty"]), ("rejected", 0))
        self.assertFalse([c for c in e.k.calls if c[0] == "AddOrder" and "ALGO" in str(c)])

    def test_exits_of_a_book_still_work_after_it_goes_back_to_shadow(self):
        e = self.e; e.s["books"] = {"momentum": "live", "theme": "shadow", "add": "off"}
        e.started(auto=True)
        rid = e.add(sym="ALGO", side="buy", how="now", usd=200, book="momentum", kind="momentum", exec="taker")
        e.sync(); e.fill_and_sync()
        self.assertIn("ALGO", e.pos())
        e.s["books"] = {"momentum": "shadow", "theme": "shadow", "add": "off"}
        e.sync(now=e.now + 60)
        self.assertTrue([o for o in e.k.open_list("ALGO") if o["ordertype"] == "stop-loss"])


class P0_03_AnUnconfirmedOrderIsNeverSentTwice(Base):
    def test_a_filled_order_hidden_from_history_is_not_bought_again(self):
        e = self.e; e.started()
        rid = e.add(sym="ALGO", side="buy", how="now", usd=200, exec="taker")
        e.k.drop_after_add = True
        with mock.patch.object(e.k, "closed_orders", return_value={}):
            for t in (0, 121, 122, 1000, 1100, 1200, 3600):              # an hour of Kraken's history not showing it
                e.sync(now=e.now + t)
        buys = [o for o in e.k.orders.values() if o["type"] == "buy" and o["pair"] == "ALGOUSD" and o["vol_exec"] > 0]
        self.assertEqual(len(buys), 1)
        self.assertTrue(live.unknown_orders(e.ledger(), "ALGO"))
        e.sync(now=e.now + 3700)                                          # history shows it again: found by its id
        self.assertAlmostEqual(e.get(rid)["filled_qty"], e.k.bal["ALGO"], places=8)
        self.assertFalse(live.unknown_orders(e.ledger()))

    def test_an_order_that_never_landed_is_sent_again_only_on_evidence(self):
        e = self.e; e.started(); e.sync()
        real = e.k.add_order; st = {"n": 0}

        def lost(**p):
            st["n"] += 1
            if st["n"] == 1:
                raise live.NetworkError("timed out")                      # never reached Kraken
            return real(**p)
        e.k.add_order = lost
        rid = e.add(sym="ALGO", side="buy", how="now", usd=200, exec="taker")
        e.sync(now=e.now + 10)
        for t in (200, 400):
            e.sync(now=e.now + t)
        self.assertEqual(e.get(rid)["status"], "sent")                    # not yet: too early to know
        for t in (1000, 1100):
            e.sync(now=e.now + t)
        self.assertGreater(e.get(rid)["filled_qty"], 0)                    # 15 min, 3 lookups, balance unchanged: re-sent
        self.assertEqual(len([o for o in e.k.orders.values() if o["pair"] == "ALGOUSD" and o["vol_exec"] > 0]), 1)

    def test_you_can_settle_an_unknown_order_after_checking_kraken(self):
        e = self.e; e.started()
        rid = e.add(sym="ALGO", side="buy", how="now", usd=200, exec="taker")
        e.k.drop_after_add = True
        real_add = e.k.add_order

        def vanish(**p):                                                  # reaches no one: Kraken has nothing
            raise live.NetworkError("timed out")
        e.k.add_order = vanish
        e.sync(); e.sync(now=e.now + 200)
        self.assertTrue(live.unknown_orders(e.ledger(), "ALGO"))
        e.k.add_order = real_add
        live.settle_unknown(rid, went_through=False, path=e.livep)
        e.sync(now=e.now + 300); e.fill_and_sync(now=e.now + 400)
        self.assertGreater(e.get(rid)["filled_qty"], 0)


class P0_04_NoGuessingAcrossCoins(unittest.TestCase):
    def test_an_order_for_another_pair_never_matches(self):
        r = {"side": "buy", "sent_volume": 1, "sent_price": 2, "sent_ts": 1000, "sym": "ALGO", "cl_ord_id": "tltest"}
        other = {"vol": 1, "opentm": 1000, "descr": {"type": "buy", "price": 2, "pair": "SOMEOTHERUSD"}}
        same = {"vol": 1, "opentm": 1000, "descr": {"type": "buy", "price": 2, "pair": "ALGOUSD"}}
        self.assertFalse(live._same_order(r, other))
        self.assertTrue(live._same_order(r, same))


class P0_05_ProfitTakingNeverLeavesAPositionUnprotected(Base):
    def test_the_rest_keeps_its_stop_while_a_third_is_sold(self):
        e = self.e; e.started(auto=True); e.sync(); e.fill_and_sync()
        avg = e.pos()["ZEC"]["cost"] / e.pos()["ZEC"]["qty"]
        e.k.last["ZECUSD"] = avg * 1.55; e.sync()
        q = e.pos()["ZEC"]["qty"]
        stops = [o["vol"] for o in e.k.open_list("ZEC") if o["ordertype"] == "stop-loss"]
        sells = [o["vol"] for o in e.k.open_list("ZEC") if o["type"] == "sell" and o["ordertype"] == "limit"]
        self.assertEqual(len(stops), 1)
        self.assertAlmostEqual(stops[0] + sum(sells), q, delta=q * 0.002)
        self.assertGreaterEqual(live.coverage(e.ledger(), "ZEC", q), 0.999)


class P0_06_RecoveryOrdersNeverInheritARevokedApproval(unittest.TestCase):
    def test_a_cancelled_parent_passes_on_neither_its_approval_nor_its_spent_dollars(self):
        L = live.new_live(); L["started_ts"] = 1
        parent = live.new_rec(L, paper_id="parent", sym="BTC", side="buy", how="limit", price=40000, usd=1000, status="cancelled",
                               approved_ts=100, filled_qty=.01, filled_cost=400, fee=2)
        o = {"id": "sweep-parent", "sym": "BTC", "kind": "crypto", "side": "buy", "type": "market", "reason": "paper sweep",
             "usd": 1000, "origin": "sweep", "swept_from": "parent"}
        r = live.make_mirror(L, o, C.new_ledger())
        self.assertEqual(r["status"], "awaiting_approval")
        self.assertEqual(r["usd"], 598.0)


class P0_07_OneWriterAtATime(unittest.TestCase):
    def test_a_running_owner_keeps_the_lock_and_only_its_holder_releases_it(self):
        p = os.path.join(tempfile.mkdtemp(), "ledger")
        a = C.Lock(p, stale=1)
        a.__enter__()
        os.utime(p + ".lock", (time.time() - 2, time.time() - 2))
        with self.assertRaises(TimeoutError):
            with C.Lock(p, wait=0.5, stale=1):
                pass
        self.assertTrue(os.path.exists(p + ".lock"))
        a.__exit__(None, None, None)
        self.assertFalse(os.path.exists(p + ".lock"))


class P0_08_YourOwnCoinsAreNeverSold(unittest.TestCase):
    def test_after_you_sell_tidelines_coins_by_hand_the_bot_never_touches_yours(self):
        e = Env(holdings={"ZEC": 10})
        try:
            e.started(auto=True); e.sync(); e.fill_and_sync(); q = e.pos()["ZEC"]["qty"]
            for o in e.k.open_list("ZEC"):
                if o["ordertype"] == "stop-loss":
                    e.k.cancel(txid=o["txid"])
            e.k.bal["XZEC"] -= q                                        # you sold Tideline's ZEC on Kraken yourself
            e.sync(now=e.now + 60)
            self.assertIn("ZEC", e.ledger().get("ownership", {}))     # noticed and put on hold
            e.k.move("ZEC", 100); e.sync(now=e.now + 120)
            self.assertAlmostEqual(e.k.bal["XZEC"], 10.0, places=8)   # your 10 ZEC untouched
            live.settle_ownership("ZEC", "tideline", path=e.livep, price=100)
            self.assertNotIn("ZEC", e.pos())
        finally:
            e.close()


class P0_09_TheTestOrderRunsOnce(Base):
    def test_a_second_test_order_is_refused(self):
        e = self.e
        live.test_order(e.livep, client=e.k)
        with self.assertRaises(live.SetupError):
            live.test_order(e.livep, client=e.k)
        n = len([o for o in e.k.orders.values() if o["pair"] == "XBTUSD"])
        self.assertEqual(n, 1)


class P0_10_PauseMeansNoBuyCanFill(Base):
    def test_a_dip_buy_resting_on_kraken_cannot_fill_while_paused(self):
        e = self.e; e.started(auto=True); e.sync(); e.fill_and_sync()
        e.k.last["XBTUSD"] = 42800; e.sync()
        live.pause(e.livep, client=e.k)
        e.k.move("BTC", 39500); e.sync()
        r = next(r for r in e.ledger()["orders"] if r.get("paper_id") == e.dip["id"])
        self.assertTrue(e.ledger()["buying_paused"])
        self.assertEqual(r["filled_qty"], 0)
        live.resume(e.livep); e.sync(now=e.now + 60); e.k.fill_resting(side="buy"); e.sync(now=e.now + 120)
        self.assertGreater(e.get(r["id"])["filled_qty"], 0)


class P1_03_AMissingQuoteIsNotALoss(unittest.TestCase):
    def test_the_paper_portfolio_keeps_its_value_when_a_price_is_missing(self):
        L = C.new_ledger(20000, start_ts=10000); C.place(L, "buy", "BTC", "crypto", "test", usd=3000, ts=10001)
        C.settle(L, lambda *a: [{"ts": 10005, "o": 100, "h": 100, "l": 100, "c": 100, "iv": 5}], now=10010)
        with_q = C.scoreboard(L, {"crypto:BTC": 100}, now=10010)
        without = C.scoreboard(L, {}, now=10010)
        self.assertAlmostEqual(without["total"], with_q["total"], delta=with_q["total"] * 0.01)
        self.assertFalse(without["valuation_complete"]); self.assertEqual(without["stale_prices"], ["BTC"])


class P1_01_CostBasisFollowsTheRealOrderOfFills(unittest.TestCase):
    def test_a_sale_between_two_parts_of_a_buy_is_costed_correctly(self):
        L = live.new_live()
        a = live.new_rec(L, sym="ALGO", side="buy", how="now", usd=300, status="filled", filled_qty=2, filled_cost=300, first_fill_n=1)
        b = live.new_rec(L, sym="ALGO", side="sell", how="now", qty=1, status="filled", filled_qty=1, filled_cost=120, first_fill_n=2)
        L["fill_log"] = [{"n": 1, "ts": 1, "id": a["id"], "sym": "ALGO", "side": "buy", "qty": 1, "cost": 100, "fee": 0, "book": "plan"},
                         {"n": 2, "ts": 2, "id": b["id"], "sym": "ALGO", "side": "sell", "qty": 1, "cost": 120, "fee": 0, "book": "plan"},
                         {"n": 3, "ts": 3, "id": a["id"], "sym": "ALGO", "side": "buy", "qty": 1, "cost": 200, "fee": 0, "book": "plan"}]
        p = live.positions(L)["ALGO"]
        self.assertEqual((p["qty"], p["cost"]), (1.0, 200.0))


class R_04_ShadowGradesUseExactWindows(unittest.TestCase):
    def test_a_late_evening_signal_is_not_graded_on_a_one_hour_move(self):
        D = 20000 * DAY; L = live.new_live()
        L["shadow"] = [{"book": "momentum", "sym": "ALGO", "ts": D + 23 * 3600, "price": 100}]
        bars = [{"ts": D - DAY, "c": 90}, {"ts": D, "c": 110}, {"ts": D + DAY, "c": 120}]
        A.grade_shadow(L, D + 2 * DAY, lambda *a: bars, A.settings({}))
        e = L["shadow"][0]
        self.assertAlmostEqual(e["r1"], 120 / 100 - 1 - A.settings({})["shadow_cost"], places=6)
        self.assertGreaterEqual(e["t1"] - e["ts"], DAY)
        self.assertNotIn("b1", e)                                         # no BTC price recorded then: no comparison


if __name__ == "__main__":
    unittest.main()
