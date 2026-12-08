"""Regression tests for the independent audit's confirmed defects (audit/AGENT_AUDIT.md, Dec 5 2026).
Each test reproduces the audit's scenario and asserts the CORRECT behaviour."""
import http.client, io, json, os, sys, tempfile, threading, time, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(ROOT, "dashboard"))
import challenge as C
import live
import autopilot as A
from test_live import Env, Base, bar, DAY, PRICES


def zec_stops(e):
    return [o for o in e.k.open_list("ZEC") if o["ordertype"] == "stop-loss"]


def filled_buy(L, sym, qty, px, book="plan", kind=None, ts=None):
    """A Tideline buy that Kraken already filled (as reconcile would have recorded it)."""
    ts = ts or live.now_ts()
    r = live.new_rec(L, kind=kind or book, book=book, sym=sym, side="buy", how="now", usd=round(qty * px * 1.004 + 1, 2),
                     status="filled", approved_ts=ts, approved_by="test", reason="test")
    cost = qty * px; fee = cost * 0.004
    r.update(filled_qty=qty, filled_cost=cost, fee=fee, avg_price=px, filled_ts=ts, closed_ts=ts, first_sent_ts=ts)
    live.record_fill(L, r, qty, cost, fee, ts)
    return r


class C1_PlanSellsNeverRemoveProtection(Base):
    def opened(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        self.assertTrue(zec_stops(e))
        return e.pos()["ZEC"]

    def test_a_plan_take_profit_waits_armed_and_the_stop_stays_on_kraken(self):
        e = self.e; p0 = self.opened(); avg = p0["cost"] / p0["qty"]
        P = e.paper_ledger(); C.place(P, "sell", "ZEC", "crypto", "take half at +40%", qty="50%", typ="limit",
                                      limit=round(avg * 1.4, 2)); C.save(P, e.paper)
        e.sync(); live.approve("all", e.livep)
        for i in range(3):
            e.sync(now=e.now + 60 * (i + 1))
        self.assertFalse([o for o in e.k.open_list("ZEC") if o["type"] == "sell" and o["ordertype"] == "limit"])
        self.assertEqual(len(zec_stops(e)), 1)
        z = next(p for p in live.status(e.livep)["positions"] if p["sym"] == "ZEC")
        self.assertTrue(z["hard"]); self.assertFalse(z["no_stop"])
        e.k.move("ZEC", avg * 0.3)                                       # a 70% crash: the resting stop sells
        e.sync(now=e.now + 600)
        self.assertNotIn("ZEC", e.pos())
        tp = next(r for r in e.ledger()["orders"] if r.get("paper_id") and r["side"] == "sell")
        self.assertIn(tp["status"], ("cancelled",))                      # the take-profit is over with the position

    def test_a_daily_close_below_the_stop_still_sells_while_a_take_profit_is_armed(self):
        e = self.e; p0 = self.opened(); avg = p0["cost"] / p0["qty"]
        P = e.paper_ledger(); C.place(P, "sell", "ZEC", "crypto", "take half", qty="50%", typ="limit",
                                      limit=round(avg * 1.4, 2)); C.save(P, e.paper)
        e.sync(); live.approve("all", e.livep); e.sync(now=e.now + 60)
        t1 = e.now + DAY
        e.k.set_bars("ZEC", [860.0] * 60 + [avg * 0.7], end_ts=t1, ranges=0.08); e.k.last["ZECUSD"] = avg * 0.7
        e.sync(now=t1)
        self.assertNotIn("ZEC", e.pos())

    def test_the_take_profit_sells_when_reached_and_the_rest_keeps_a_stop(self):
        e = self.e; p0 = self.opened(); avg = p0["cost"] / p0["qty"]
        P = e.paper_ledger(); C.place(P, "sell", "ZEC", "crypto", "take half", qty="50%", typ="limit",
                                      limit=round(avg * 1.4, 2)); C.save(P, e.paper)
        e.sync(); live.approve("all", e.livep)
        e.k.last["ZECUSD"] = avg * 1.42; e.sync(now=e.now + 60); e.sync(now=e.now + 120)
        self.assertAlmostEqual(e.pos()["ZEC"]["qty"], p0["qty"] / 2, delta=p0["qty"] * 0.002)
        sold = [f for f in e.ledger()["fill_log"] if f["sym"] == "ZEC" and f["side"] == "sell"]
        self.assertTrue(all(f["price"] >= avg * 1.4 - 0.01 for f in sold))   # never below the take-profit price
        stops = zec_stops(e)
        self.assertEqual(len(stops), 1)
        self.assertAlmostEqual(stops[0]["vol"], e.pos()["ZEC"]["qty"], places=7)

    def test_a_plan_stop_for_half_leaves_the_whole_position_protected(self):
        e = self.e; p0 = self.opened(); avg = p0["cost"] / p0["qty"]
        P = e.paper_ledger(); C.place(P, "sell", "ZEC", "crypto", "protect half", qty="50%", typ="stop",
                                      stop=round(avg * 0.5, 2)); C.save(P, e.paper)
        e.sync(); live.approve("all", e.livep); e.sync(now=e.now + 60)
        stops = zec_stops(e)
        self.assertEqual(len(stops), 1)
        self.assertAlmostEqual(stops[0]["vol"], p0["qty"], places=7)          # the hard stop covers everything


class C2_NoLingeringSells(Base):
    def test_a_plan_sell_of_a_coin_tideline_no_longer_holds_never_sells_a_later_position(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        e.k.move("ZEC", 860 * 0.5); e.sync()                              # live's stop already sold it
        self.assertNotIn("ZEC", e.pos())
        P = e.paper_ledger(); sell = C.place(P, "sell", "ZEC", "crypto", "get out", qty="all"); C.save(P, e.paper)
        e.sync(); live.approve("all", e.livep); e.sync()
        stale = next(r for r in e.ledger()["orders"] if r.get("paper_id") == sell["id"])
        self.assertEqual(stale["status"], "cancelled"); self.assertIn("nothing to sell", stale["note"])
        t = e.now + 7 * DAY
        e.k.move("ZEC", 500.0); e.k.set_bars("ZEC", [500.0] * 60, end_ts=t, ranges=0.08)
        P = e.paper_ledger(); buy = C.place(P, "buy", "ZEC", "crypto", "re-entry", usd=600, ts=t); C.save(P, e.paper)
        e.sync(now=t); live.approve("all", e.livep)
        for i in range(4):
            e.k.fill_resting(side="buy"); e.sync(now=t + 60 * (i + 1))
        self.assertIn("ZEC", e.pos())
        self.assertEqual(e.get(stale["id"])["filled_qty"], 0)


class C3_NewPositionsGetFreshStops(Base):
    def test_a_dip_buy_filled_in_the_same_minute_as_the_stop_is_kept(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        p = e.pos()["ZEC"]; avg = p["cost"] / p["qty"]
        P = e.paper_ledger(); dip = C.place(P, "buy", "ZEC", "crypto", "dip", usd=500, typ="limit",
                                            limit=round(avg * 0.58, 2)); C.save(P, e.paper)
        e.sync(); live.approve("all", e.livep)
        e.k.move("ZEC", avg * 0.62); e.sync(now=e.now + 60)
        e.k.move("ZEC", avg * 0.57)                                       # the stop and the dip both fill
        e.sync(now=e.now + 120); e.sync(now=e.now + 180)
        L = e.ledger()
        self.assertEqual(next(r for r in L["orders"] if r.get("paper_id") == dip["id"])["status"], "filled")
        self.assertIn("ZEC", e.pos())                                     # the new position is kept
        st = L["exits"]["ZEC"]
        self.assertLess(st["hard"], e.k.last["ZECUSD"])                    # its own stop, below the market
        self.assertAlmostEqual(e.pos()["ZEC"]["cost"], 500, delta=6)

    def test_exact_quantities_leave_no_dust_and_a_rebuy_is_kept(self):
        e = Env(holdings={"ZEC": 0.8}); self.addCleanup(e.close)
        e.started()

        def two_legs(L):                                                  # 0.1 + 0.7 is 0.7999999999999999 in floats
            r = filled_buy(L, "ZEC", 0.1, 860.0)
            r["filled_qty"] += 0.7; r["filled_cost"] += 0.7 * 860; r["fee"] += 0.7 * 860 * 0.004
            live.record_fill(L, r, 0.7, 0.7 * 860, 0.7 * 860 * 0.004, live.now_ts())
        e.edit(two_legs)
        self.assertEqual(e.pos()["ZEC"]["qty"], 0.8)
        e.sync()
        self.assertEqual(zec_stops(e)[0]["vol"], 0.8)
        e.k.move("ZEC", 300.0); e.sync(now=e.now + 60)
        L = e.ledger()
        self.assertNotIn("ZEC", e.pos()); self.assertNotIn("ZEC", L["exits"]); self.assertIn("ZEC", L["last_exit_ts"])
        t = e.now + 3 * DAY
        e.k.move("ZEC", 450.0); e.k.set_bars("ZEC", [450.0] * 60, end_ts=t, ranges=0.08)
        P = e.paper_ledger(); b = C.place(P, "buy", "ZEC", "crypto", "re-entry", usd=500, ts=t); C.save(P, e.paper)
        e.sync(now=t)
        rid = next(r["id"] for r in e.ledger()["orders"] if r.get("paper_id") == b["id"])
        live.approve([rid], e.livep)
        for i in range(3):
            e.k.fill_resting(side="buy"); e.sync(now=t + 60 * (i + 1))
        self.assertGreater(e.pos()["ZEC"]["qty"], 0.5)                     # the re-buy is kept, not dumped by old stops
        self.assertAlmostEqual(e.k.bal["XZEC"], e.pos()["ZEC"]["qty"], places=7)   # (the 0.8 stood in for Tideline's coins)


class C4_EmergencyStopIsDurable(Base):
    def test_a_network_blip_still_stops_trading_and_the_next_pass_finishes_the_job(self):
        e = self.e; e.started(auto=True); e.sync(); e.fill_and_sync()
        real = e.k.cancel; n = {"c": 0}

        def flaky(**kw):
            n["c"] += 1
            if n["c"] == 2:
                raise live.NetworkError("could not reach Kraken (timed out)")
            return real(**kw)
        e.k.cancel = flaky
        live.kill(e.livep, client=e.k)
        L = e.ledger()
        self.assertFalse(L["enabled"]); self.assertEqual(L["mode"], "approve"); self.assertTrue(L["kill_pending"])
        e.sync(now=e.now + 60)
        self.assertFalse(e.k.open_list())
        self.assertFalse(e.ledger()["kill_pending"])

    def test_an_order_filling_during_the_stop_doesnt_abort_it(self):
        e = self.e; e.started(auto=True); e.sync(); e.fill_and_sync()
        e.k.add_order(pair="ZECUSD", type="buy", ordertype="limit", volume="0.10000000", price="800", oflags="post,fciq",
                      cl_ord_id="tl0123456789abcdef")
        real = e.k.cancel

        def fills_first(txid=None, cl_ord_id=None):
            o = e.k.orders.get(txid)
            if o and o.get("cl_ord_id") == "tl0123456789abcdef":
                e.k._fill(o, o["price"])
            return real(txid=txid, cl_ord_id=cl_ord_id)
        e.k.cancel = fills_first
        live.kill(e.livep, client=e.k)
        L = e.ledger()
        self.assertFalse(L["enabled"]); self.assertEqual(L["mode"], "approve")

    def test_protective_exits_dont_need_a_tap_after_resume(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        rid = e.add(kind="exit-tp", book="plan", sym="ZEC", side="sell", how="now", qty="33.3333%", exec="maker",
                    approved_by="rule: sell a third at +50%")
        live.kill(e.livep, client=e.k); live.resume(e.livep)
        e.sync(now=e.now + 60)
        self.assertEqual(e.get(rid)["status"], "cancelled")
        self.assertFalse([r for r in e.ledger()["orders"] if str(r.get("kind", "")).startswith("exit-")
                          and r["status"] == "awaiting_approval"])
        self.assertTrue(zec_stops(e))                                     # stops come back on their own

    def test_a_third_cancelled_by_the_stop_is_sold_after_resume(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        q0 = e.pos()["ZEC"]["qty"]
        e.k.move("ZEC", 860 * 1.55); e.sync()
        live.kill(e.livep, client=e.k); live.resume(e.livep)
        for i in range(3):
            e.sync(now=e.now + 60 * (i + 1)); e.k.fill_resting(side="sell")
        e.sync(now=e.now + 300)
        self.assertAlmostEqual(e.pos()["ZEC"]["qty"], q0 * 2 / 3, delta=q0 * 0.002)
        self.assertTrue(e.ledger()["exits"]["ZEC"]["part_done"])

    def test_a_busy_ledger_queues_the_stop_and_the_next_pass_carries_it_out(self):
        e = self.e; e.started(auto=True); e.sync(); e.fill_and_sync()
        busy = C.Lock(e.livep); busy.__enter__()                          # a pass in this process holds the ledger

        class QuickLock(C.Lock):
            def __init__(self, path=None, wait=30, stale=6 * 3600):
                super().__init__(path, wait=1, stale=stale)
        with mock.patch.object(live.C, "Lock", QuickLock):
            with self.assertRaises(live.SetupError):
                live.kill(e.livep, client=e.k)
        self.assertTrue(os.path.exists(os.path.join(e.dir, live.KILL_FLAG)))
        busy.__exit__(None, None, None)
        e.sync(now=e.now + 60)
        L = e.ledger()
        self.assertFalse(L["enabled"]); self.assertEqual(L["mode"], "approve")
        self.assertFalse(e.k.open_list())

    def test_a_slow_pass_can_no_longer_be_overtaken(self):
        e = self.e; e.started(auto=True); e.sync(); e.fill_and_sync()
        real_bal = e.k.balances; slow = {"on": True}

        def slow_balances():
            if slow["on"]:
                slow["on"] = False; time.sleep(2.5)
            return real_bal()
        e.k.balances = slow_balances

        class ShortStale(C.Lock):                                         # even with a 1-second staleness limit...
            def __init__(self, path=None, wait=30, stale=6 * 3600):
                super().__init__(path, wait=wait, stale=1)
        with mock.patch.object(live.C, "Lock", ShortStale):
            th = threading.Thread(target=lambda: e.sync(now=e.now + 60)); th.start()
            time.sleep(1.3)
            live.kill(e.livep, client=e.k)                                # ...the stop waits: the pass's owner is alive
            th.join()
        L = e.ledger()
        self.assertFalse(L["enabled"]); self.assertEqual(L["mode"], "approve")

    def test_a_lock_left_by_a_dead_or_replaced_process_is_taken_over(self):
        p = os.path.join(self.e.dir, "x.json")
        other = os.getppid()                                              # a live process that isn't this one
        theirs = C._proc_start(other)
        self.assertIsNotNone(theirs)
        for content in (f"{other} {time.time():.3f} ab12cd34 {theirs - 500:.3f}",   # this ID now belongs to another process
                        f"{other} {(C._boot_time() or 0) - 3600:.3f}",              # written before the computer restarted
                        f"{os.getpid()} {time.time():.3f} ffff0000 1.0",            # ours, but no longer held (R2)
                        "999999999 1 -"):                                           # the owner has ended
            with open(p + ".lock", "w") as f:
                f.write(content)
            with C.Lock(p, wait=1):
                pass
            self.assertFalse(os.path.exists(p + ".lock"), content)
        with open(p + ".lock", "w") as f:                                 # a live owner with the right start time: kept
            f.write(f"{other} {time.time():.3f} ab12cd34 {theirs:.3f}")
        with self.assertRaises(TimeoutError):
            with C.Lock(p, wait=0.5, stale=0):
                pass
        os.remove(p + ".lock")

    def test_a_live_owner_keeps_its_lock_and_the_lock_is_only_removed_by_its_holder(self):
        p = os.path.join(self.e.dir, "y.json")
        with C.Lock(p) as held:
            with self.assertRaises(TimeoutError):
                with C.Lock(p, wait=0.5, stale=0):                            # even "stale" by age, it isn't taken
                    pass
            self.assertTrue(os.path.exists(p + ".lock"))
            other = C.Lock(p); other.token = "someone else"
            other.__exit__(None, None, None)                                  # a stray release can't remove it
            self.assertTrue(os.path.exists(p + ".lock"))
        self.assertFalse(os.path.exists(p + ".lock"))


class C5_C6_C9_C10_Accounting(Base):
    def test_a_half_sold_paper_position_is_half_sold_live(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        q_live = e.pos()["ZEC"]["qty"]
        P = e.paper_ledger(); _, ppos, _ = C.state(P); q = ppos["crypto:ZEC"]["qty"]
        T = e.now + 100
        o = C.place(P, "sell", "ZEC", "crypto", "trim half", qty=q / 2, ts=T)
        C.settle(P, lambda k, s, since, now: [bar(T + 300, 900.0)] if s == "ZEC" else [], now=T + 400)
        C.save(P, e.paper)
        e.sync(now=T + 500)
        r = next(r for r in e.ledger()["orders"] if r.get("paper_id") == o["id"])
        self.assertEqual(r["qty"], "50.0000%")
        live.approve("all", e.livep)
        for i in range(3):
            e.sync(now=T + 600 + 60 * i); e.k.fill_resting(side="sell")
        e.sync(now=T + 900)
        self.assertAlmostEqual(e.pos()["ZEC"]["qty"], q_live / 2, delta=q_live * 0.002)

    def test_the_daily_limit_counts_what_a_refused_buy_already_bought(self):
        e = self.e; e.started()

        def partly(L):
            r = filled_buy(L, "SOL", 10.0, 57.0)
            r.update(status="rejected", first_now_ts=live.now_ts(), usd=900.0)
        e.edit(partly)
        self.assertGreater(live.now_spent_today(e.ledger()), 580)

    def test_old_closed_theme_trades_dont_block_a_theme(self):
        e = self.e; e.s["books"] = {"momentum": "shadow", "theme": "live", "add": "off"}
        e.started(auto=True)
        t_old = e.now - 60 * DAY

        def history(L):
            for sym in ("FET", "RENDER", "TAO"):
                b = filled_buy(L, sym, 10.0, 1.0, book="theme", kind="theme", ts=t_old); b["theme"] = "ai"
                s_ = live.new_rec(L, kind="exit-stop", book="theme", sym=sym, side="sell", how="now", qty="all", status="filled",
                                  reason="old exit")
                s_.update(filled_qty=10.0, filled_cost=9.0, fee=0.04, avg_price=0.9, filled_ts=t_old + DAY, closed_ts=t_old + DAY)
                live.record_fill(L, s_, 10.0, 9.0, 0.04, t_old + DAY)
        e.edit(history)
        e.write("news_heat.json", {"ts": e.now - 60, "heat": {"ai": 14}, "hot": ["ai"], "headlines": 80})
        e.k.set_bars("NEAR", [2.5] * 60, end_ts=e.now, ranges=0.04, vols=[1e6] * 60)
        e.k.last["NEARUSD"] = 2.7; e.k.dv24["NEARUSD"] = 3e6; e.k.dv24["TAOUSD"] = 1e6
        e.sync()
        self.assertTrue([r for r in e.ledger()["orders"] if r.get("book") == "theme" and r["sym"] == "NEAR"])


class C7_RefusedStops(Base):
    def test_a_refused_stop_backs_off_and_raises_an_urgent_alert(self):
        e = self.e; e.started(); live.alerts(True, e.livep); live.approve("all", e.livep)
        sent = []
        opener = lambda req, timeout: (sent.append(req.get_header("Title")), io.BytesIO(b""))[1]
        real = e.k.add_order

        def no_stops(**p):
            if p["ordertype"] == "stop-loss":
                raise live.KrakenError(["EOrder:Orders limit exceeded"])
            return real(**p)
        e.k.add_order = no_stops
        live.sync(e.livep, e.paper, client=e.k, now=e.now, opener=opener)
        e.k.fill_resting()
        for i in range(10):
            live.sync(e.livep, e.paper, client=e.k, now=e.now + 60 * (i + 1), opener=opener)
        L = e.ledger()
        refused = [r for r in L["orders"] if r.get("kind") == "exit-hard" and r["status"] == "rejected"]
        self.assertLessEqual(len(refused), 6)                             # 3 positions, then backing off
        self.assertTrue(any("NO stop-loss" in (t or "") for t in sent))
        st = live.status(e.livep)
        self.assertTrue(all(p["no_stop"] for p in st["positions"]))


class C8_FeesNeverOverspend(Base):
    def test_a_dip_order_that_crosses_on_arrival_stays_within_its_dollars(self):
        e = self.e; e.k.realistic = True
        e.started(); live.approve("all", e.livep)
        real = e.k.add_order

        def market_slips(**p):
            if p["pair"] == "XBTUSD" and p["price"] == "40000":
                e.k.last["XBTUSD"] = 39960 / (1 + e.k.spread)
            return real(**p)
        e.k.add_order = market_slips
        e.k.last["XBTUSD"] = 42500.0; e.sync()
        r = next(r for r in e.ledger()["orders"] if r.get("paper_id") == e.dip["id"])
        self.assertEqual(r["status"], "filled")
        self.assertLessEqual(r["filled_cost"] + r["fee"], r["usd"] + 0.01)

    def test_realistic_fees_never_overspend_any_buy(self):
        e = self.e; e.k.realistic = True
        e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        e.sync(now=e.now + 700)
        for r in e.ledger()["orders"]:
            if r["side"] == "buy" and r["filled_qty"]:
                self.assertLessEqual(r["filled_cost"] + r["fee"], r["usd"] + 0.01, r["id"])


class C12_DashboardHost(unittest.TestCase):
    def test_other_host_names_get_nothing(self):
        import server as S
        from http.server import ThreadingHTTPServer
        srv = ThreadingHTTPServer(("127.0.0.1", 0), S.H); port = srv.server_address[1]
        saved = S.ALLOWED_HOSTS; S.ALLOWED_HOSTS = {f"127.0.0.1:{port}", f"localhost:{port}"}
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            for path in ("/", "/api/live", "/api/live/trades.csv"):
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                c.request("GET", path, headers={"Host": f"attacker.example:{port}"})
                r = c.getresponse(); body = r.read(); c.close()
                self.assertEqual(r.status, 403)
                self.assertNotIn(S.TOKEN.encode(), body)
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            c.request("GET", "/static/lightweight-charts.js"); r = c.getresponse(); body = r.read(); c.close()
            self.assertEqual(r.status, 200); self.assertIn(b"Lightweight Charts", body[:400])
        finally:
            srv.shutdown(); srv.server_close(); S.ALLOWED_HOSTS = saved


class S1_UnclearErrorsAreCheckedNotAssumed(Base):
    def test_an_internal_error_after_a_sale_landed_never_leads_to_selling_your_coins(self):
        e = Env(holdings={"ZEC": 5.0}); self.addCleanup(e.close)
        e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        real = e.k.add_order; state = {"n": 0}

        def lands_then_errors(**p):
            res = real(**p)
            if p["type"] == "sell" and p["ordertype"] == "limit" and p.get("timeinforce") == "IOC" and state["n"] == 0:
                state["n"] = 1
                raise live.KrakenError(["EGeneral:Internal error"])
            return res
        e.k.add_order = lands_then_errors
        e.add(kind="exit-stop", book="plan", sym="ZEC", side="sell", how="now", qty="all", exec="taker")
        e.sync(now=e.now + 60); e.sync(now=e.now + 120)
        self.assertNotIn("ZEC", e.pos())                                  # the sale was found by its client id
        e.add(kind="exit-stop", book="plan", sym="ZEC", side="sell", how="now", qty="all", exec="taker")
        e.sync(now=e.now + 180)
        self.assertAlmostEqual(e.k.bal["XZEC"], 5.0, places=6)            # the owner's ZEC is untouched


class C13_BudgetMatchesTheExampleConfig(unittest.TestCase):
    def test_the_budget_default_is_the_one_in_the_example_config(self):
        with open(os.path.join(ROOT, "config.example.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        self.assertEqual(float(cfg["live"]["budget_usd"]), live.DEFAULTS["budget_usd"])


class S2_FilesBrieflyInUse(unittest.TestCase):
    def test_saving_and_loading_ride_out_a_file_another_program_has_open(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "x.json")
        C.save({"a": 1}, p)
        real_replace = os.replace; n = {"c": 0}

        def busy_replace(src, dst):
            n["c"] += 1
            if n["c"] <= 3:
                raise PermissionError(13, "The process cannot access the file")
            return real_replace(src, dst)
        with mock.patch.object(C.os, "replace", busy_replace):
            C.save({"a": 2}, p)
        real_open = open; m = {"c": 0}

        def busy_open(file, *a, **kw):
            if file == p and m["c"] < 2:
                m["c"] += 1
                raise PermissionError(13, "The process cannot access the file")
            return real_open(file, *a, **kw)
        with mock.patch("builtins.open", busy_open):
            self.assertEqual(C.load(p), {"a": 2})
        self.assertEqual((n["c"], m["c"]), (4, 2))


class S5_NeverStallSilently(Base):
    def test_an_unexpected_error_is_recorded_and_raises_an_urgent_alert(self):
        e = self.e; e.started(); live.alerts(True, e.livep)
        sent = []
        opener = lambda req, timeout: (sent.append(req.get_header("Title")), io.BytesIO(b""))[1]

        def broken():
            raise ValueError("boom")
        e.k.balances = broken
        with mock.patch.dict(os.environ, {"TIDELINE_TEST": ""}):
            live.sync(e.livep, e.paper, client=e.k, now=e.now, opener=opener)
        L = e.ledger()
        self.assertFalse(L["last_sync"]["ok"]); self.assertIn("boom", L["last_sync"]["error"])
        self.assertTrue(any("unexpected error" in (t or "") for t in sent))


class S6_RecoveryNeverDoubleBuys(Base):
    def test_a_recovery_order_buys_only_what_the_dip_order_hasnt_bought(self):
        e = self.e; e.started()

        def mirror(filled, note="cancelled in Claude's plan"):
            def go(L):
                par = live.new_rec(L, kind="plan", book="plan", sym="SOL", side="buy", how="limit", price=50.0, usd=500.0,
                                   status="cancelled", approved_ts=live.now_ts(), approved_by="owner", reason="dip",
                                   paper_id=f"D{filled}{len(note)}", note=note)
                par.update(filled_qty=filled / 50.0, filled_cost=float(filled), fee=round(filled * 0.004, 2))
                o = {"id": f"sweep-D{filled}{len(note)}", "sym": "SOL", "kind": "crypto", "side": "buy", "type": "market",
                     "usd": 500.0, "origin": "sweep", "status": "open", "swept_from": f"D{filled}{len(note)}", "reason": "recovery"}
                r = live.make_mirror(L, o, None)
                return r["status"], r["usd"]
            return e.edit(go)
        self.assertEqual(mirror(300), ("approved", 198.8))              # only the unspent part of the approval
        self.assertEqual(mirror(497)[0], "cancelled")
        self.assertEqual(mirror(300, note="you cancelled the waiting buys")[0], "awaiting_approval")   # revoked: asks you


class S7_RestrictedPairs(Base):
    def test_a_sale_held_up_by_a_kraken_restriction_raises_an_urgent_alert(self):
        e = self.e; e.started(); live.alerts(True, e.livep); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        sent = []
        opener = lambda req, timeout: (sent.append(req.get_header("Title")), io.BytesIO(b""))[1]
        e.k.pair_status["ZECUSD"] = "cancel_only"; live._PAIRS_CACHE.update(ts=0.0, all=None)
        rid = e.add(kind="exit-stop", book="plan", sym="ZEC", side="sell", how="now", qty="all", exec="taker")
        live.sync(e.livep, e.paper, client=e.k, now=e.now + 60, opener=opener)
        self.assertIn("cancel_only", e.get(rid).get("note", ""))
        self.assertTrue(any("restricted" in (t or "") for t in sent))


class S9_BookSharesAreHardLimits(Base):
    def test_momentum_buys_stop_at_the_books_share_of_the_budget(self):
        e = self.e; e.s["books"] = {"momentum": "live", "theme": "shadow", "add": "off"}
        e.started()
        ids = [e.add(kind="momentum", book="momentum", sym=sym, side="buy", how="limit", price=PRICES[sym], usd=1900.0,
                     exec="maker") for sym in ("NEAR", "ALGO", "STRK")]     # 3 x $1,900 > 35% of $14,000 ($4,900)
        e.sync()
        notes = [e.get(i).get("note") or "" for i in ids]
        self.assertFalse(any("share of the budget" in n for n in notes[:2]))
        self.assertIn("momentum share of the budget", notes[2])


class S8_HotThemesDontFlicker(Base):
    def test_a_hot_theme_stays_hot_for_the_rest_of_the_day(self):
        e = self.e
        titles = ["Quantum computers could crack old wallets"] * 9 + ["Bitcoin holds steady"] * 20
        C.save([{"day": f"2026-11-{d:02d}", "heat": {"quantum": 2}} for d in (24, 25, 26)],
               os.path.join(e.dir, "theme_history.json"))
        noon = (int(e.now) // DAY) * DAY + 12 * 3600
        for i in range(3):                          # today's own headlines must not become today's "usual"
            res = live.run_news(e.livep, fetch_titles=lambda: titles, now=noon + 900 * i)
            self.assertIn("quantum", res["hot"], f"run {i}")


if __name__ == "__main__":
    unittest.main()
