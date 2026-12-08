"""Randomised fault-injection run against the fake Kraken (from the Dec 2026 audit). tests/test_fuzz.py runs a short
version with the suite; run this file directly for a long one.
Invariants checked after every step:
  I1  the owner's own coins are never sold (Kraken balance >= owner's starting holdings)
  I2  open Tideline sell orders never cover more coins than Tideline really holds on Kraken
  I3  no buy record spends more than its dollars (+1 cent)
  I4  the fill log adds up to each record's filled quantity (fills counted once)
After a final clean settle:
  I5  Tideline's books equal what Kraken actually holds for it (no lost or double-counted fills)
usage: python3 tests/fuzz_review.py [seeds] [steps]
REVIEW additions: plan take-profit/stop sells, buy+stop brackets, price slipping back before quick sells;
  I6  no position (>= ordermin) is left with neither a stop nor a sale on Kraken for 4 passes in a row
  I7  no plan sell is dropped as "nothing to sell" while a buy of that coin is pending"""
import os, random, sys, time
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, HERE)
import challenge as C
import live
from test_live import Env, PRICES, DAY


class Crash(BaseException):
    """The PC loses power: the pass stops here, nothing after this point is saved."""


OWNER = {"ZEC": 5.0, "BTC": 1.0, "ETH": 3.0}


def run(seed, steps=60, verbose=False):
    rnd = random.Random(seed)
    e = Env(holdings=OWNER, usd=20000.0)
    try:
        e.started(auto=rnd.random() < 0.5)
        live.approve("all", e.livep)
        k = e.k
        k.realistic = True
        crash_at = {"n": None}
        calls = {"n": 0}
        real = {m: getattr(k, m) for m in ("query", "balances", "open_orders", "closed_orders", "cancel", "add_order")}

        def wrap(name):
            def f(*a, **kw):
                calls["n"] += 1
                if crash_at["n"] is not None and calls["n"] >= crash_at["n"]:
                    crash_at["n"] = None
                    raise Crash(name)
                return real[name](*a, **kw)
            return f
        for m in real:
            setattr(k, m, wrap(m))
        slip = {"p": 0.0}
        inner_add = k.add_order

        def slipping_add(**p):                      # REVIEW: the price slips back before a quick sell lands
            if p.get("type") == "sell" and p.get("timeinforce") == "IOC" and rnd.random() < slip["p"]:
                k.last[p["pair"]] *= rnd.uniform(0.96, 0.995)
            return inner_add(**p)
        k.add_order = slipping_add
        nostop = {}
        reported = set()
        now = e.now
        problems = []

        def check(tag, final=False):
            L = e.ledger()
            pos = live.positions(L)
            for sym, own in OWNER.items():
                base = {"ZEC": "XZEC", "BTC": "XXBT", "ETH": "XETH"}[sym]
                bal = k.bal[base]
                if bal < own - 1e-10:
                    problems.append(f"{tag}: I1 sold owner's {sym}: balance {bal} < owner {own}")
                tl_real = bal - own
                open_sells = sum(o["vol"] - o["vol_exec"] for o in k.orders.values()
                                 if o["status"] == "open" and o["type"] == "sell" and o["pair"] == live.altname(sym))
                if open_sells > tl_real + 1e-10:
                    problems.append(f"{tag}: I2 {sym} open sells {open_sells} > Tideline's real {tl_real}")
                if final:
                    tq = pos.get(sym, {}).get("qty", 0.0)
                    if abs(tq - tl_real) > 5e-9:
                        problems.append(f"{tag}: I5 {sym} books {tq} vs Kraken {tl_real}")
            if not final and L.get("enabled") and not L.get("kill_pending"):
                for sym_, p_ in pos.items():               # I6: a position with neither a stop nor a sale on Kraken
                    alt_ = live.altname(sym_)
                    omin = __import__("fake_kraken").PAIRS[alt_][5]
                    on_k = [o for o in k.orders.values() if o["status"] == "open" and o["type"] == "sell" and o["pair"] == alt_]
                    if p_["qty"] >= omin and not on_k:
                        nostop[sym_] = nostop.get(sym_, 0) + 1
                        if nostop[sym_] == 4:
                            problems.append(f"{tag}: I6 {sym_} {p_['qty']:g} held with no stop or sale on Kraken for 4 passes")
                    else:
                        nostop[sym_] = 0
            waiting_buys = {r["sym"] for r in L["orders"] if r["side"] == "buy" and r["status"] in live.WAITING + live.OPEN_STATES}
            for r in L["orders"]:                          # I7: a plan sell dropped while its buy is on the way
                if r.get("paper_id") and r["side"] == "sell" and "nothing to sell" in (r.get("note") or "") \
                        and r["sym"] in waiting_buys and r["id"] not in reported:
                    reported.add(r["id"])
                    problems.append(f"{tag}: I7 plan sell {r['id']} {r['sym']} dropped ('nothing to sell') while a buy is pending")
            for r in L["orders"]:
                if r["side"] == "buy" and r.get("filled_qty", 0) > 0 and r.get("usd") is not None:
                    if r["filled_cost"] + r["fee"] > r["usd"] + 0.01:
                        problems.append(f"{tag}: I3 {r['id']} {r['sym']} spent {r['filled_cost'] + r['fee']:.2f} > {r['usd']}")
                logged = sum(f["qty"] for f in L["fill_log"] if f["id"] == r["id"])
                if abs(logged - r.get("filled_qty", 0)) > 1e-9:
                    problems.append(f"{tag}: I4 {r['id']} fill log {logged} vs filled {r.get('filled_qty')}")

        for i in range(steps):
            now += 60
            a = rnd.random()
            sym = rnd.choice(["ZEC", "BTC", "ETH"])
            alt = live.altname(sym)
            if a < 0.25:
                k.move(sym, k.last[alt] * rnd.uniform(0.85, 1.12))
            elif a < 0.45:
                k.fill_resting(sym, fraction=rnd.choice([0.3, 0.5, 1.0]))
            elif a < 0.55:
                k.drop_after_add = True
            elif a < 0.65:
                crash_at["n"] = calls["n"] + rnd.randint(1, 12)
            elif a < 0.75:
                P = e.paper_ledger(); _, ppos, _ = C.state(P)
                try:
                    if rnd.random() < 0.5 or f"crypto:{sym}" not in ppos:
                        C.place(P, "buy", sym, "crypto", "fuzz", usd=rnd.choice([200, 400, 700]),
                                typ=rnd.choice(["market", "limit"]), limit=round(k.last[alt] * 0.97, 2), ts=now)
                    else:
                        kind_ = rnd.choice(["market", "market", "limit", "stop"])
                        px_ = k.last[alt]
                        C.place(P, "sell", sym, "crypto", "fuzz", qty=rnd.choice(["all", "50%"]), ts=now, typ=kind_,
                                limit=round(px_ * rnd.uniform(1.01, 1.06), 2) if kind_ == "limit" else None,
                                stop=round(px_ * rnd.uniform(0.92, 0.99), 2) if kind_ == "stop" else None)
                    if rnd.random() < 0.3:                  # REVIEW: a bracket - a buy and its protective stop together
                        C.place(P, "buy", sym, "crypto", "fuzz bracket", usd=300, ts=now)
                        C.place(P, "sell", sym, "crypto", "fuzz bracket stop", qty="all", typ="stop",
                                stop=round(k.last[alt] * 0.9, 2), ts=now)
                    C.save(P, e.paper)
                except ValueError:
                    pass
            elif a < 0.80:
                k.ioc_fill_fraction = rnd.choice([0.3, 1.0])
                slip["p"] = rnd.choice([0.0, 0.5])
            elif a < 0.86:                                          # a new daily close (soft stops, trailing, +50% third)
                now += DAY
                for s_ in ("ZEC", "BTC", "ETH"):
                    a_ = live.altname(s_)
                    k.set_bars(s_, [PRICES[s_]] * 60 + [k.last[a_]], end_ts=now, ranges=0.08)
            elif a < 0.90:                                          # Kraken busy: the order may or may not land
                landed = rnd.random() < 0.5
                def busy(*a_, _real=real["add_order"], _landed=landed, **kw):
                    k.add_order = slipping_add
                    if _landed:
                        _real(**kw)
                    raise live.KrakenError(["EService:Unavailable"])
                k.add_order = busy
            elif a < 0.93:
                try:
                    live.kill(e.livep, client=k)
                except (Crash, live.NetworkError, live.KrakenError):
                    pass
                if not e.ledger().get("kill_pending"):     # Resume is refused until the stop has finished
                    live.resume(e.livep)
                if rnd.random() < 0.5:
                    live.set_mode("auto", "AUTO", e.livep)
            try:
                e.sync(now=now)
                if rnd.random() < 0.3:
                    live.approve("all", e.livep)
            except Crash:
                pass
            check(f"seed {seed} step {i}")
        crash_at["n"] = None; k.drop_after_add = False; k.ioc_fill_fraction = 1.0
        for j in range(12):                                     # settle: no new faults, let every order finish
            now += 300
            live.approve("all", e.livep)
            e.sync(now=now)
            k.fill_resting()
        e.sync(now=now + 300)
        check(f"seed {seed} final", final=True)
        return problems
    finally:
        e.close()


if __name__ == "__main__":
    seeds = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    steps = int(sys.argv[2]) if len(sys.argv) > 2 else 60
    bad = {}
    t0 = time.time()
    for s in range(seeds):
        p = run(s, steps)
        if p:
            bad[s] = p
    kinds = {}
    for s, ps in bad.items():
        for p in ps:
            kinds.setdefault(p.split(": ")[1][:2], []).append((s, p))
    print(f"{seeds} seeds x {steps} steps in {time.time() - t0:.0f}s; seeds with problems: {len(bad)}")
    for kd, xs in sorted(kinds.items()):
        print(f"  {kd}: {len(xs)} findings in {len({s for s, _ in xs})} seeds; e.g. {xs[0][1]}")
