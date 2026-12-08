"""Independent review of Tideline v6 and v7 (Dec 5 2026). Each test asserts the CORRECT behaviour, so a failure here
demonstrates a defect. On v7: 12 of 13 fail (only R1's 'half-stop comes back' check passes, since v7 keeps a stop on
the part of a position no sale covers). R* classes date from the v6 review; V* classes are new for v7.
Run from the project folder after copying this file next to test_live.py:
    python -m unittest tests.test_review -v
"""
import io, json, os, sys, tempfile, threading, time, unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(ROOT, "dashboard"))
import challenge as C
import live
import autopilot as A
from test_live import Env, Base, bar, DAY, PRICES


def stops(e, sym="ZEC"):
    return [o for o in e.k.open_list(sym) if o["ordertype"] == "stop-loss"]


def opened(e):
    """ZEC bought by Claude's plan, its hard stop resting on Kraken."""
    e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
    assert stops(e), "setup: ZEC should have a stop on Kraken"
    p = e.pos()["ZEC"]
    return p, p["cost"] / p["qty"]


class R1_TakeProfitThatMissesKeepsTheStop(Base):
    """A reached plan take-profit sells with an IOC whose price floor is the level. If the price slips back under the
    level before the IOC lands, the IOC misses. The record then carries 'prev' (from _fold) and is held 'armed' by
    place_one, but autopilot.active_sale() treats any record with 'prev' as a sale going out now, so manage_exits keeps
    dropping the hard stop: the position has NO stop-loss on Kraken until the price comes back to the take-profit."""

    def _missed_take_profit(self):
        e = self.e; p0, avg = opened(e)
        level = round(avg * 1.4, 2)
        P = e.paper_ledger(); C.place(P, "sell", "ZEC", "crypto", "take half at +40%", qty="50%", typ="limit", limit=level)
        C.save(P, e.paper)
        e.sync(); live.approve("all", e.livep)
        real = e.k.add_order

        def touch_and_retreat(**p):                     # the price touched the level, then slipped back before the IOC landed
            if p["pair"] == "ZECUSD" and p["type"] == "sell" and p.get("timeinforce") == "IOC":
                e.k.last["ZECUSD"] = level * 0.97
            return real(**p)
        e.k.add_order = touch_and_retreat
        e.k.last["ZECUSD"] = level * 1.002              # bid just above the take-profit level
        e.sync(now=e.now + 60)
        e.k.add_order = real
        return e, p0, avg, level

    def test_the_hard_stop_comes_back_while_the_take_profit_waits_armed_again(self):
        e, p0, avg, level = self._missed_take_profit()
        for i in range(5):                              # 5 more minutes with the price under the take-profit
            e.sync(now=e.now + 120 + 60 * i)
        tp = next(r for r in e.ledger()["orders"] if r.get("paper_id") and r["side"] == "sell")
        self.assertEqual(tp["status"], "approved")                       # waiting (armed) again, as designed
        self.assertTrue(stops(e), "the position has NO stop-loss on Kraken while the take-profit waits")
        z = next(p for p in live.status(e.livep)["positions"] if p["sym"] == "ZEC")
        self.assertFalse(z["no_stop"])

    def test_a_crash_after_the_missed_take_profit_is_caught_by_the_stop(self):
        e, p0, avg, level = self._missed_take_profit()
        for i in range(3):
            e.sync(now=e.now + 120 + 60 * i)
        e.k.move("ZEC", avg * 0.3)                      # a 70% intraday crash (no daily close yet)
        e.sync(now=e.now + 600)
        self.assertNotIn("ZEC", e.pos(), "a 70% crash sold nothing: no stop was resting on Kraken")


class R2_LockReleaseRefusedByWindows(Base):
    """Windows refuses to delete a file while another handle has it open (Python's open() never shares delete access).
    v6 makes every waiter OPEN the lock file (_abandoned() reads the owner's id); v5 waiters only looked at its time.
    If a pass ends while a waiter (a button press, the CLI) is reading, os.remove fails with a sharing violation that
    Lock.__exit__ swallows. The file stays, naming the dashboard process, which is still running, so it is never taken
    over: every later pass, button and the emergency stop time out until the dashboard is restarted, and nothing is
    recorded or alerted. The Windows rule is emulated here (only for the lock file); the rest is the real v6 code."""

    def test_a_release_during_a_waiters_read_doesnt_leave_the_ledger_locked_forever(self):
        e = self.e; e.started(auto=True); e.sync(); e.fill_and_sync()
        lock_path = e.livep + ".lock"
        handles = {"n": 0}
        reading, finish_read = threading.Event(), threading.Event()
        real_open, real_remove = open, os.remove

        class Handle:
            def __init__(self, f, block):
                self.f, self.block = f, block

            def read(self, *a):
                if self.block:                          # the waiter is mid-read when the pass ends
                    reading.set(); finish_read.wait(5)
                return self.f.read(*a)

            def __enter__(self):
                return self

            def __exit__(self, *a):
                handles["n"] -= 1; self.f.close()

        def win_open(file, *a, **kw):
            f = real_open(file, *a, **kw)
            if file == lock_path:
                handles["n"] += 1
                return Handle(f, threading.current_thread().name == "waiter")
            return f

        def win_remove(p, *a, **kw):
            if p == lock_path and handles["n"] > 0:
                raise PermissionError(13, "[WinError 32] The process cannot access the file because it is being used by another process")
            return real_remove(p, *a, **kw)
        got = {}
        with mock.patch.object(C, "open", win_open, create=True), mock.patch.object(C.os, "remove", win_remove):
            holder = C.Lock(e.livep, wait=1); holder.__enter__()            # a trading pass holds the ledger

            def press_a_button():
                try:
                    w = C.Lock(e.livep, wait=1.5); w.__enter__(); w.__exit__(None, None, None); got["w"] = True
                except TimeoutError:
                    got["w"] = False
            th = threading.Thread(target=press_a_button, name="waiter"); th.start()
            self.assertTrue(reading.wait(5))
            holder.__exit__(None, None, None)                               # the pass ends right then
            finish_read.set(); th.join()
        released_ok = got.get("w")
        # consequences, with normal file rules again: the stop button is only queued, and no pass can ever run it

        class Quick(C.Lock):
            def __init__(self, path=None, wait=30, stale=6 * 3600):
                super().__init__(path, wait=1, stale=stale)
        with mock.patch.object(live.C, "Lock", Quick):
            try:
                live.kill(e.livep, client=e.k)
            except live.SetupError:
                pass                                                        # "queued: happens within a minute"
            for i in range(3):
                try:
                    e.sync(now=e.now + 60 * (i + 1))
                except TimeoutError:
                    pass                                                    # the dashboard loop only print()s this
        L = e.ledger()
        self.assertTrue(released_ok, "the pass released the ledger, but the lock file stayed: nobody can take it")
        self.assertEqual(L["mode"], "approve", "the emergency stop never happened; AUTO is still on")


class R3_PlanSellPlacedWithItsBuy(Base):
    """make_mirror creates a plan sell CANCELLED ('nothing to sell') whenever live doesn't hold the coin at that
    moment, even when the buy of that coin is waiting for the owner's OK or still filling. The paper accepts a sell before
    its position exists, and in APPROVE mode the live buy usually waits. Claude's protective stop (or take-profit)
    then never exists live, and the activity log even says it is 'waiting for your OK'."""

    def test_a_protective_stop_placed_with_its_buy_protects_the_live_position(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync(); e.fill_and_sync()
        P = e.paper_ledger()
        C.place(P, "buy", "HYPE", "crypto", "new idea", usd=600)
        stop = C.place(P, "sell", "HYPE", "crypto", "protective stop", qty="all", typ="stop", stop=51.0)   # -15%
        C.save(P, e.paper)
        e.sync(now=e.now + 60)
        r = next(x for x in e.ledger()["orders"] if x.get("paper_id") == stop["id"])
        logged = [x["text"] for x in e.ledger()["events"] if "Sell all HYPE" in x["text"]]
        live.approve("all", e.livep)                                         # the owner OKs the new idea
        for i in range(3):
            e.k.fill_resting(); e.sync(now=e.now + 120 + 60 * i)
        self.assertIn("HYPE", e.pos())
        e.k.move("HYPE", 60.0 * 0.80)                                        # down 20%, through Claude's stop
        e.sync(now=e.now + 600); e.sync(now=e.now + 660)
        self.assertNotIn("HYPE", e.pos(), f"Claude's -15% stop never reached live (record: {r['status']}, "
                                          f"note '{r.get('note')}'; log: {logged})")


class R4_LeftoverBelowTheMinimumKeepsOldStops(Base):
    """C5 was fixed only for float dust (FLAT = 1e-9). A sale that leaves less than Kraken's minimum order (a maker
    'sell all' that filled all but a sliver; the rest is 'done (below Kraken's minimum)') keeps the position, and its
    exit state, alive: no new generation starts, so a later re-buy inherits the old (trailed-up) stops and is dumped
    at market at once. The audit's fix said: treat anything below ordermin as flat."""

    def test_a_rebuy_after_a_sale_that_left_a_sliver_gets_fresh_stops(self):
        e = self.e; e.k.realistic = True
        p0, avg = opened(e)

        def trailed(L):                                 # the coin ran up; trailing raised the stops (as manage_exits does)
            st = L["exits"]["ZEC"]; st.update(soft=1000.0, hard=850.0, peak=1320.0)
        e.edit(trailed)
        e.k.move("ZEC", 1250.0); e.sync(now=e.now + 60)
        P = e.paper_ledger(); C.place(P, "sell", "ZEC", "crypto", "take it all", qty="all"); C.save(P, e.paper)
        e.sync(now=e.now + 120); live.approve("all", e.livep)
        e.sync(now=e.now + 180)                                             # maker sell resting at the ask
        e.k.fill_resting("ZEC", fraction=0.99, side="sell")                 # filled except a sliver
        for i in range(4):
            e.sync(now=e.now + 900 + 60 * i)                                # patience over: the rest is below the minimum
        left = e.pos().get("ZEC", {}).get("qty", 0)
        self.assertGreater(left, 0); self.assertLess(left, 0.01)            # (sanity: the sliver is below ordermin)
        t = e.now + 8 * DAY                                                 # a week later, much lower
        e.k.move("ZEC", 700.0); e.k.set_bars("ZEC", [700.0] * 60, end_ts=t, ranges=0.08)
        P = e.paper_ledger(); b = C.place(P, "buy", "ZEC", "crypto", "re-entry", usd=500, ts=t); C.save(P, e.paper)
        e.sync(now=t); live.approve("all", e.livep)
        for i in range(4):
            e.k.fill_resting(side="buy"); e.sync(now=t + 60 * (i + 1))
        rb = next(r for r in e.ledger()["orders"] if r.get("paper_id") == b["id"])
        self.assertEqual(rb["status"], "filled")
        self.assertGreater(e.pos().get("ZEC", {}).get("qty", 0), 0.5, "the re-buy was sold at market by the old stops")


class R5_StuckEmergencyStopLooksFine(Base):
    """If Kraken keeps refusing the cancels (here: a key without 'Cancel/Close Orders', which setup never checks;
    or a long outage), kill_pending never clears and Resume is refused forever, while the dashboard's last check
    says ok=True (no red banner) and status() doesn't report the stop at all. The reason is logged once, by the first try."""

    def test_a_stop_that_cant_finish_shows_why_on_the_dashboard(self):
        e = self.e; e.started(auto=True); e.sync(); e.fill_and_sync()

        def no_cancel(**kw):
            raise live.KrakenError(["EGeneral:Permission denied"])
        e.k.cancel = no_cancel
        live.kill(e.livep, client=e.k)
        for i in range(5):
            e.sync(now=e.now + 60 * (i + 1))
        self.assertTrue(e.ledger()["kill_pending"])
        with self.assertRaises(live.SetupError):
            live.resume(e.livep)                                            # "try again in a minute", forever
        st = live.status(e.livep)
        self.assertFalse(st["last_sync"]["ok"], f"the dashboard shows no problem: {st['last_sync']}")


class R6_FillOrderMixesTwoClocks(Base):
    """v6 sorts fills by filled_ts first. filled_ts is Kraken's closetm for an order first seen closed, but the PC's
    pass-START time for an order first seen open or part-filled. A sale that closes during a pass therefore sorts
    AFTER a buy whose first partial fill is seen later in that same pass, even though it happened before it. Here
    the old position is sold out and a resting dip buy part-fills a moment later: v6 books 'old + dip - old' as one
    generation, so the new position keeps the old (trailed-up) stops, the C3 defect again. No clock skew is needed.
    (With the PC clock off by seconds, or in the stress test, the same mix-up can sort a sale before the buy that
    supplied its coins: negative running quantity, inflated cost basis, stops far above the market.)"""

    def test_a_dip_buy_that_part_fills_right_after_a_sell_out_is_a_new_position(self):
        e = Env(holdings={"ZEC": 1.0}); self.addCleanup(e.close)        # the 1.0 stands in for Tideline's coins
        e.started()                                                      # (catch-up buys left waiting for an OK)
        t0 = live.now_ts()

        def old_position(L):                            # bought 3 days ago, as reconcile would have recorded it
            r = live.new_rec(L, kind="plan", book="plan", sym="ZEC", side="buy", how="now", usd=870.0, status="filled",
                             approved_ts=t0 - 3 * DAY, approved_by="test", reason="test")
            r.update(filled_qty=1.0, filled_cost=860.0, fee=3.44, avg_price=860.0, filled_ts=t0 - 3 * DAY, closed_ts=t0 - 3 * DAY)
            live.record_fill(L, r, 1.0, 860.0, 3.44, t0 - 3 * DAY)
        e.edit(old_position)
        e.sync(now=t0)
        gen_old = e.pos()["ZEC"]["gen"]

        def trailed(L):                                 # a run-up trailed the stops (as manage_exits does)
            L["exits"]["ZEC"].update(soft=1000.0, hard=850.0, peak=1320.0)
        e.edit(trailed)
        e.k.move("ZEC", 1100.0); e.sync(now=t0)
        P = e.paper_ledger(); C.place(P, "buy", "ZEC", "crypto", "buy the dip", usd=500, typ="limit", limit=1050.0); C.save(P, e.paper)
        e.sync(now=t0)
        dip_id = next(r["id"] for r in e.ledger()["orders"] if r.get("paper_id") and r["side"] == "buy" and r.get("price") == 1050.0)
        live.approve([dip_id], e.livep); e.sync(now=t0)
        self.assertTrue([o for o in e.k.open_list("ZEC") if o["type"] == "buy"])  # the dip order rests on Kraken
        e.add(kind="exit-stop", book="plan", sym="ZEC", side="sell", how="now", qty="all", exec="taker",
              approved_by="rule: daily close below the stop")
        real = e.k.add_order

        def then_the_dip_part_fills(**p):
            res = real(**p)
            if p["type"] == "sell" and p.get("timeinforce") == "IOC":
                e.k.fill_resting("ZEC", fraction=0.5, side="buy")       # a moment later, during the same pass
            return res
        e.k.add_order = then_the_dip_part_fills
        t1 = live.now_ts(); e.sync(now=t1)              # PC clock = Kraken's clock
        e.k.add_order = real
        e.sync(now=t1 + 60)
        L = e.ledger(); p = live.positions(L)["ZEC"]
        dip = next(r for r in L["orders"] if r["id"] == dip_id)
        self.assertGreater(dip["filled_qty"], 0)
        self.assertAlmostEqual(p["qty"], dip["filled_qty"], places=7)
        self.assertNotEqual(p["gen"], gen_old, "the dip buy was booked into the position that was sold out")
        self.assertLess(L["exits"]["ZEC"]["soft"], 1000.0, "the new position kept the old position's trailed-up stop")


class R7_EmergencyStopLeavesNoRecord(Base):
    """kill() saves kill_pending=True BEFORE calling _kill_locked(), and _kill_locked() only logs and alerts when
    `first = not L.get("kill_pending")`. So the normal emergency stop (ledger not busy) writes no 'EMERGENCY STOP'
    line in the activity log, queues no urgent phone alert, and never records why cancels failed. v5 did both."""

    def test_the_stop_button_is_logged_and_alerted(self):
        e = self.e; e.started(auto=True); live.alerts(True, e.livep); e.sync(); e.fill_and_sync()
        live.kill(e.livep, client=e.k)
        L = e.ledger()
        self.assertFalse(L["enabled"])                                      # the stop itself worked
        self.assertTrue(any("EMERGENCY STOP" in ev["text"] for ev in L["events"]), "no activity-log line for the stop")
        self.assertTrue(any("EMERGENCY STOP" in o["title"] for o in L.get("outbox", [])), "no phone alert for the stop")


# ---------------------------------------------------------------- v7 (the version to be installed)
class V1_TakeAllProfitThatMissesLeavesNoStop(Base):
    """v7 keeps a stop for 'held minus coins being sold', but active_sale() still counts an armed take-profit that
    merely carries 'prev' (its IOC missed) as being sold. For a 'sell all' take-profit that is the whole position,
    so the stop comes off completely and stays off while the take-profit waits (R1 in v7)."""

    def test_a_sell_all_take_profit_that_missed_keeps_the_position_protected(self):
        e = self.e; p0, avg = opened(e)
        level = round(avg * 1.4, 2)
        P = e.paper_ledger(); C.place(P, "sell", "ZEC", "crypto", "take it all at +40%", qty="all", typ="limit", limit=level)
        C.save(P, e.paper)
        e.sync(); live.approve("all", e.livep)
        real = e.k.add_order

        def touch_and_retreat(**p):
            if p["pair"] == "ZECUSD" and p["type"] == "sell" and p.get("timeinforce") == "IOC":
                e.k.last["ZECUSD"] = level * 0.97
            return real(**p)
        e.k.add_order = touch_and_retreat
        e.k.last["ZECUSD"] = level * 1.002
        e.sync(now=e.now + 60)
        e.k.add_order = real
        for i in range(5):
            e.sync(now=e.now + 120 + 60 * i)
        self.assertTrue(stops(e), "the whole position has NO stop-loss on Kraken while the take-profit waits")
        e.k.move("ZEC", avg * 0.3)
        e.sync(now=e.now + 600)
        self.assertNotIn("ZEC", e.pos(), "a 70% crash sold nothing")


class V2_SameMinuteStopAndDipStillMerge(Base):
    """v7 replays the fill journal in recording order. Fills found in one reconcile are recorded in ledger order, not
    in the order they happened. The audit's C3 scenario A (the hard stop and a resting dip buy both fill between two
    passes) is back whenever the stop's record is newer than the dip's, i.e. the stop was replaced (trailing, a
    holding change) after Claude placed the dip: the dip is booked into the sold-out position, inherits its stop
    (above the market) and is sold at once."""

    def test_a_dip_buy_filled_in_the_same_minute_as_a_moved_stop_is_kept(self):
        e = self.e; p0, avg = opened(e)
        P = e.paper_ledger(); dip = C.place(P, "buy", "ZEC", "crypto", "dip", usd=500, typ="limit", limit=round(avg * 0.60, 2))
        C.save(P, e.paper)
        e.sync(); live.approve("all", e.livep)

        def trail(L):                                   # the hard stop is raised (trailing), as manage_exits does
            L["exits"]["ZEC"]["hard"] = avg * 0.63
        e.edit(trail); e.sync(now=e.now + 30)
        self.assertTrue(any(abs(o["price"] - round(avg * 0.63, 2)) < 0.02 for o in stops(e)))   # the new stop is on Kraken
        e.k.move("ZEC", avg * 0.645); e.sync(now=e.now + 60)       # the dip order goes to Kraken (within 8%)
        e.k.move("ZEC", avg * 0.59)                                  # the stop, then the dip, fill between passes
        e.sync(now=e.now + 120); e.sync(now=e.now + 180)
        L = e.ledger()
        self.assertEqual(next(r for r in L["orders"] if r.get("paper_id") == dip["id"])["status"], "filled")
        self.assertIn("ZEC", e.pos(), "the dip buy was sold at market right after it filled")
        self.assertLess(L["exits"]["ZEC"]["hard"], e.k.last["ZECUSD"])


class V3_TwoUnknownSellsWaitForEachOther(Base):
    """(Named after a first theory; the trace shows ONE unknown order is enough.) During a Kraken outage a coin's new hard
    stop is sent but never placed ('EService:Unavailable'), so after 120 s it is 'unknown'. A sale of the coin then
    starts (here the daily-close stop; a stop move does the same), so the unknown stop gets cancel_wanted.
    _never_landed() never resolves a record with cancel_wanted, so it stays 'sent' forever. Its volume stays committed,
    and the sale and any new stop wait on 'nothing free to sell yet': no stop and no sale until the owner settles it."""

    def test_after_an_outage_the_coin_gets_sold_or_protected_on_its_own(self):
        e = self.e; e.started(); live.approve("all", e.livep); e.sync()
        real = e.k.add_order

        def outage(**p):
            raise live.KrakenError(["EService:Unavailable"])        # Kraken is down: nothing is placed
        e.k.fill_resting(); e.k.add_order = outage
        e.sync(now=e.now + 60)                                       # fills recorded; the new hard stops can't be placed
        e.add(kind="exit-stop", book="plan", sym="ZEC", side="sell", how="now", qty="all", exec="taker",
              approved_by="rule: daily close below the stop")
        e.sync(now=e.now + 120)                                      # the sale can't be placed either
        e.k.add_order = real                                         # Kraken is back
        for i in range(40):                                          # 40 minutes later
            e.sync(now=e.now + 180 + 60 * i)
        sold = "ZEC" not in e.pos()
        self.assertTrue(sold or stops(e), "40 minutes after the outage ZEC is neither sold nor protected: "
                        + str([(r["kind"], r["status"], r.get("note", "")[:50]) for r in live.unknown_orders(e.ledger(), "ZEC")]))


class V4_StopWithAnOrderThatNeverLanded(Base):
    """v6 finished a cancelled 'sent' order once Kraken had no trace of it. v7 never resolves an unconfirmed order with
    cancel_wanted on its own, and the emergency stop marks every open order cancel_wanted. So one order whose send
    was cut off (connection dropped, order never placed) keeps kill_pending on: Resume is refused ('try again in a
    minute') until the owner finds the 'can't confirm' box and settles it."""

    def test_an_emergency_stop_finishes_when_kraken_has_no_trace_of_an_order(self):
        e = self.e; e.started(auto=True); e.sync(); e.fill_and_sync()
        real = e.k.add_order

        def dropped(**p):
            raise live.NetworkError("could not reach Kraken (timed out)")   # never reached Kraken
        e.add(kind="plan", book="plan", sym="SOL", side="buy", how="now", usd=300.0, exec="taker")
        e.k.add_order = dropped
        e.sync(now=e.now + 60)
        e.k.add_order = real
        live.kill(e.livep, client=e.k)
        for i in range(30):                                          # half an hour of passes
            e.sync(now=e.now + 120 + 60 * i)
        self.assertFalse(e.ledger()["kill_pending"], "the emergency stop is still 'cancelling' after 30 minutes")
        live.resume(e.livep)


class V5_WatchdogIgnoresFailingPasses(unittest.TestCase):
    """v7's watchdog restarts the dashboard when no pass has finished for 20 minutes, but live_loop() refreshes
    _alive['pass'] after EVERY iteration, including a pass that failed. When every pass fails at once (the ledger
    lock is stuck, R2; a corrupt live.json), the watchdog never fires and trading stays frozen. The heartbeat file
    that would show it isn't displayed on the dashboard."""

    def test_the_watchdog_restarts_a_dashboard_whose_passes_all_fail(self):
        import server as S
        stop, fired = threading.Event(), []

        def stuck_pass():
            if stop.is_set():
                stop.wait(3600)
            time.sleep(0.02)
            raise TimeoutError("the ledger is busy (a trading pass is running); try again")
        with mock.patch.object(S, "live_pass", stuck_pass), mock.patch("builtins.print"), \
                mock.patch.object(S, "DATA", tempfile.mkdtemp(), create=True):     # never touch the real data folder
            S._alive["pass"] = time.time()
            threading.Thread(target=S.live_loop, kwargs={"every": 0.05}, daemon=True).start()
            threading.Thread(target=S.watchdog, kwargs={"limit": 0.5, "every": 0.1, "exit_fn": lambda: fired.append(1)},
                             daemon=True).start()
            time.sleep(1.5)
            stop.set()
        self.assertTrue(fired, "no pass has worked for 1.5 s (limit 0.5 s), but the watchdog never restarted the dashboard")


# ---------------------------------------------------------------- v7b re-check
class V6_LockRaceWithinOneProcess(unittest.TestCase):
    """v7b's R2 fix: a lock file naming this PID counts as abandoned unless its token is in _HELD. But __enter__ writes
    the token to the file BEFORE adding it to _HELD, and os.close() (in between) releases the GIL. A second thread of
    the dashboard (a button action vs. the trading pass) that polls at that instant sees 'our PID, token not held',
    deletes the fresh lock and takes it too: both threads then hold the ledger lock (a lost update, e.g. a pass saving
    over an emergency stop). The thread switch is forced here at that exact point; the rest is the real v7b code."""

    def test_a_second_taker_never_gets_a_lock_that_is_being_taken(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "x.json")
        real_close = os.close; got = {}

        def close_then_switch(fd):
            real_close(fd)
            if "second" not in got:                      # another thread runs while os.close has released the GIL
                got["second"] = None
                try:
                    w = C.Lock(p, wait=0.5); w.__enter__(); got["second"] = True
                except TimeoutError:
                    got["second"] = False
        with mock.patch.object(C.os, "close", close_then_switch):
            first = C.Lock(p, wait=1); first.__enter__()
        self.assertFalse(got["second"], "two takers both hold the ledger lock")


class V7_StaleSellWaitsForAnUnrelatedBuy(Base):
    """v7b's R3 fix keeps a plan sell alive while ANY buy of that coin is pending, not just the buy it was placed with.
    The audit's C2 case is back: live's stop already sold ZEC while the paper still holds it; Claude then sells ZEC
    'all' in the paper. Live keeps that sale waiting because an unrelated, armed dip order of ZEC is pending, and when
    the dip fills (a new position, days later) the old 'sell all' sells it at once."""

    def test_a_sell_for_a_coin_live_no_longer_holds_never_sells_a_later_dip_buy(self):
        e = self.e; p0, avg = opened(e)
        P = e.paper_ledger(); dip = C.place(P, "buy", "ZEC", "crypto", "deep dip", usd=500, typ="limit", limit=round(avg * 0.45, 2))
        C.save(P, e.paper)
        e.sync(); live.approve("all", e.livep); e.sync()                # the dip order waits, armed on this PC
        e.k.move("ZEC", avg * 0.55); e.sync(now=e.now + 60)             # live's hard stop sold ZEC (the paper still holds it)
        self.assertNotIn("ZEC", e.pos())
        P = e.paper_ledger(); sell = C.place(P, "sell", "ZEC", "crypto", "get out of ZEC", qty="all"); C.save(P, e.paper)
        e.sync(now=e.now + 120); live.approve("all", e.livep)           # the owner OKs Claude's sell
        e.sync(now=e.now + 180)
        e.k.move("ZEC", avg * 0.44)                                     # later: the dip order fills, a NEW position
        for i in range(4):
            e.k.fill_resting(side="buy"); e.sync(now=e.now + 240 + 60 * i)
        for i in range(4):                                              # 15 minutes on: past the sale's maker patience
            e.sync(now=e.now + 1200 + 60 * i)
        L = e.ledger()
        d = next(r for r in L["orders"] if r.get("paper_id") == dip["id"])
        s_ = next(r for r in L["orders"] if r.get("paper_id") == sell["id"])
        self.assertGreater(d["filled_qty"], 0)
        self.assertIn("ZEC", e.pos(), f"the old 'sell all' ({s_['status']}, sold {s_.get('filled_qty')}) dumped the new dip position")


if __name__ == "__main__":
    unittest.main()
