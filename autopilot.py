#!/usr/bin/env python3
"""Tideline autopilot (Bluegill Labs): the rules that decide when to hold, when to sell and what to buy.

EVIDENCE STATUS (read this first; corrected Dec 5, 2026):
  * The buy rules below (momentum, news themes, adding to winners) have NO demonstrated edge. A first backtest
    looked good (+5.6% a trade) but chose its coins with hindsight (volume over the LAST 6 months). Choosing coins
    only by what was known at the time: 590 breakout trades averaged -5.2% after costs, the same as random liquid
    coin-days (-5.4%). See research/ and RESEARCH.md. The Dec 4 study of 2,565 rules found no edge either.
  * So these books run in SHADOW mode by default: every signal is logged with the price at that moment and graded
    later against BTC; no money moves. A book trades real money only after it passes docs/POLICIES.md's test.
  * The exit rules protect positions Claude's plan holds. They were shaped on the same (biased) data; what they
    rest on is common sense more than proof: wide, volatility-scaled stops judged on daily closes avoid selling
    on noise (the 6% panic stop lost to costs in every test), and a hard stop on Kraken caps the damage.
  * STRK's Aug-Oct 2026 run ended 4 days before a 127M-token unlock and fell 69% in a month, so trailing stops
    tighten after parabolic runs and around token unlocks (a judgment, not a tested rule).

Exit rules for every coin Tideline holds outside the core (BTC, ETH, SOL of Claude's crash plan):
  * room = 3 x the coin's average daily range (ATR, last 14 days), kept between 10% and 35%
  * soft stop: sell everything if a DAILY CLOSE ends below entry - room (wicks during the day don't count)
  * hard stop: a stop-loss order resting on Kraken at entry - 1.6 x room (at most 45% down), working even with
    the PC off; it moves up with the soft stop
  * once a close is 1.5 x room above entry, the soft stop moves to entry + 2% (a good win can't turn into a loss)
  * trailing: the soft stop follows the highest close at that day's room (half the room after a parabolic run or
    near a token unlock); it only ever moves up
  * a third is sold when the price reaches +50%
Core coins of the crash plan only get a disaster stop 45% under their cost.

Buy rules (each one is a "book" that is off, shadow (logged and graded, no money) or live; see settings "books"):
  * momentum: daily breakout scan of liquid Kraken coins (not BTC/ETH/SOL, not stablecoins, not delisting)
  * news themes: when a theme (quantum, AI, privacy...) runs hot in crypto headlines, its coins get a faster
    trigger: price above its 5-day high on 2x normal volume. This is how STRK's Dec 3 move would have been caught.
  * sizing: risk about 2-2.5% of the budget down to the hard stop, capped per coin; daily and total limits;
    5 days' wait before re-buying a coin; no chasing past a set price; nothing new around a token unlock.

Adding to winners (momentum and theme coins): after a fresh closing high on healthy volume, and only when the
trailing stop is high enough that the whole position, add included, is still at break-even or better at the stop,
it buys more: at most the locked-in profit can pay for, at most twice, at most $4,000 in one coin. Never during a
parabolic run or before a token unlock. That is how a winner grows big without betting big on day one.

Circuit breaker: if Tideline's coins are down 20% of the budget in total, new buys stop until you reset it.
Exits keep working.
"""
import json, os, time, statistics as stats, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
SCAN_PATH = os.path.join(HERE, "data", "momentum_scan.json")
NEWS_HISTORY = os.path.join(HERE, "data", "theme_history.json")
CORE = {"BTC", "ETH", "SOL"}
DAY = 86400
NOT_COINS = {"USDT", "USDC", "DAI", "PYUSD", "USDG", "RLUSD", "EURT", "TUSD", "USDE", "FDUSD", "USDS", "USD1", "USDQ",
             "USDR", "EURQ", "EURR", "EURC", "PAXG", "XAUT", "TBTC", "WBTC", "CBBTC", "STETH", "WETH", "CBETH", "MSOL",
             "JITOSOL", "EUR", "GBP", "AUD", "CAD", "CHF", "JPY", "USD"}
DEFAULTS = {"atr_mult": 3.0, "room_min": 0.10, "room_max": 0.35, "hard_mult": 1.6, "hard_max": 0.45, "breakeven_mult": 1.5,
            "part_gain": 0.50, "part_share": 1 / 3, "core_disaster": 0.45,
            "parabolic_mult": 2.5, "parabolic_volume": 10.0, "tighten_factor": 0.5, "unlock_days_before": 3,
            "mom_on": True, "mom_alloc_pct": 35.0, "mom_risk_pct": 2.5, "mom_max_usd": 2000.0, "mom_min_usd": 150.0,
            "mom_max_open": 6, "mom_max_new_per_day": 3, "mom_cooldown_days": 5, "mom_max_chase": 0.05,
            "mom_min_dollar_vol": 400000.0, "mom_min_days": 90, "mom_vol_surge": 2.5,
            "theme_on": True, "theme_hot_count": 8, "theme_hot_ratio": 3.0, "theme_alloc_pct": 20.0, "theme_risk_pct": 2.0,
            "theme_max_usd": 1400.0, "theme_max_per_theme": 3, "theme_min_dollar_vol": 150000.0, "theme_vol_surge": 2.0,
            "theme_lookback_days": 5, "theme_max_extension": 1.6, "news_every_s": 900, "theme_check_every_s": 3600,
            "add_on": True, "add_max": 2, "add_max_frac": 1.0, "add_cap_usd": 4000.0, "add_vol_ratio": 1.0,
            "breaker_loss_pct": 20.0, "breaker_blocks_core": False,
            "books": {"momentum": "shadow", "theme": "shadow", "add": "off"},     # off | shadow | live
            "shadow_cost": 0.012}                                                 # round-trip cost assumed when grading


def settings(live_settings):
    s = dict(DEFAULTS)
    s.update({k: v for k, v in (live_settings or {}).items() if k in DEFAULTS})
    s["books"] = dict(DEFAULTS["books"], **((live_settings or {}).get("books") or {}))
    return s


def book_mode(s, book):
    m = (s.get("books") or {}).get(book, "off")
    return m if m in ("off", "shadow", "live") else "off"


def shadow(L, live, book, sym, price, now, reason, **details):
    """A signal logged instead of traded: the price you could have bought at when it was detected, graded later over
    exact 1/7/30-day windows against BTC over the same windows. No order is placed. The log is permanent (R-09)."""
    L["shadow_n"] = L.get("shadow_n", 0) + 1
    e = {"n": L["shadow_n"], "ts": int(now), "day": dt.datetime.fromtimestamp(now, dt.timezone.utc).date().isoformat(),
         "book": book, "sym": sym, "price": float(price), "reason": reason}
    e.update({k: v for k, v in details.items() if v is not None})
    L.setdefault("shadow", []).append(e)
    live.log(L, f"Shadow ({book}, no money): {sym} at {_px(live, price)}. {reason}")
    return e


def recently_shadowed(L, book, sym, now, days=3):
    return any(e["book"] == book and e["sym"] == sym and now - e["ts"] < days * DAY for e in L.get("shadow", []))


def grade_shadow(L, now, bars_fn, s):
    """Fills in each shadow signal's return over exact windows: the first completed daily close at least 1, 7 and 30
    days after the signal was detected, from the price it could have been bought at then, after an assumed round-trip
    cost. BTC's return runs over the same window, from BTC's price when the signal fired (R-04). Signals logged before
    that price was recorded get no BTC comparison, and signals whose entry was an old close are marked as such."""
    cost = s["shadow_cost"]
    btc = None
    for e in L.get("shadow", []):
        if e.get("r30") is not None or now - e["ts"] < DAY:
            continue
        bars = _bars(bars_fn, _alt(e["sym"]))
        if btc is None:
            btc = {b["ts"]: b["c"] for b in (_bars(bars_fn, "XBTUSD") or [])}
        if not bars:
            continue
        for h in (1, 7, 30):
            if e.get(f"r{h}") is not None:
                continue
            due = e["ts"] + h * DAY
            bar = next((b for b in bars if b["ts"] + DAY >= due), None)      # its close comes at ts + 1 day
            if bar is None:
                continue
            e[f"r{h}"] = round(bar["c"] / e["price"] - 1 - cost, 4)
            e[f"t{h}"] = bar["ts"] + DAY
            if e.get("btc_price") and bar["ts"] in btc:
                e[f"b{h}"] = round(btc[bar["ts"]] / e["btc_price"] - 1, 4)
    L["shadow_graded_day"] = dt.datetime.fromtimestamp(now, dt.timezone.utc).date().isoformat()


def shadow_summary(L):
    out = {}
    for e in L.get("shadow", []):
        b = out.setdefault(e["book"], {"signals": 0, "graded7": 0, "graded30": 0, "avg7": None, "avg30": None, "win30": None,
                                       "vs_btc30": None, "_r7": [], "_r30": [], "_x30": []})
        b["signals"] += 1
        if e.get("price_source") == "close":           # entry was an old close, not a price you could have had: not evidence
            b["not_evidence"] = b.get("not_evidence", 0) + 1
            continue
        if e.get("r7") is not None:
            b["_r7"].append(e["r7"])
        if e.get("r30") is not None:
            b["_r30"].append(e["r30"])
            if e.get("b30") is not None:
                b["_x30"].append(e["r30"] - e["b30"])
    for b in out.values():
        r7, r30, x30 = b.pop("_r7"), b.pop("_r30"), b.pop("_x30")
        b["graded7"], b["graded30"] = len(r7), len(r30)
        if r7:
            b["avg7"] = round(sum(r7) / len(r7) * 100, 2)
        if r30:
            b["avg30"] = round(sum(r30) / len(r30) * 100, 2)
            b["win30"] = round(sum(1 for x in r30 if x > 0) / len(r30) * 100)
        if x30:
            b["vs_btc30"] = round(sum(x30) / len(x30) * 100, 2)
    return out


def _alt(sym):
    return {"BTC": "XBTUSD", "XBT": "XBTUSD", "DOGE": "XDGUSD"}.get(sym, f"{sym}USD")


def base_symbol(base):
    """Kraken asset id -> the plain symbol (XXBT -> BTC, XETH -> ETH, XZEC -> ZEC, SOL -> SOL)."""
    if base == "XXBT":
        return "BTC"
    if base == "XXDG":
        return "DOGE"
    if len(base) == 4 and base[0] in "XZ" and base[1:] not in ("CN",):
        return base[1:]
    return base


# ---------------------------------------------------------------- daily bars
def completed_daily(k, alt, now):
    """Kraken daily bars that have closed (the last row Kraken sends is the day still in progress)."""
    res = k.public("OHLC", pair=alt, interval=1440)
    rows = [v for key, v in res.items() if key != "last"][0]
    bars = [{"ts": int(b[0]), "o": float(b[1]), "h": float(b[2]), "l": float(b[3]), "c": float(b[4]),
             "dv": float(b[6]) * float(b[4])} for b in rows]
    return [b for b in bars if b["ts"] + DAY <= now]


def atr_pct(bars, n=14):
    if len(bars) < n + 1:
        return None
    trs = [max(b["h"] - b["l"], abs(b["h"] - p["c"]), abs(b["l"] - p["c"])) / p["c"] for p, b in zip(bars[-n - 1:-1], bars[-n:])]
    return sum(trs) / n


def room(bars, s):
    a = atr_pct(bars) if bars else None
    if a is None:
        return s["room_max"]
    return min(max(s["atr_mult"] * a, s["room_min"]), s["room_max"])


def _windows(v):
    """config unlock_blackouts value -> list of (start, end) ISO dates. Accepts [a, b] or [[a, b], ...]."""
    if not v:
        return []
    if isinstance(v[0], str):
        return [(v[0], v[1] if len(v) > 1 else v[0])]
    return [(w[0], w[1] if len(w) > 1 else w[0]) for w in v]


def in_unlock_window(sym, now, unlocks, days_before):
    for start, end in _windows((unlocks or {}).get(sym)):
        try:
            a = dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc).timestamp()
            b = dt.datetime.fromisoformat(end).replace(tzinfo=dt.timezone.utc).timestamp() + DAY
        except ValueError:
            continue
        if a - days_before * DAY <= now <= b:
            return f"token unlock window {start} to {end}"
    return None


def tight_reason(bars, sym, s, now, unlocks=None):
    """Why the trailing stop should be tightened right now, or None."""
    if bars and len(bars) >= 31:
        low30 = min(b["c"] for b in bars[-31:-1])
        med_dv = stats.median(b["dv"] for b in bars[-31:-1]) or 1
        if bars[-1]["c"] >= s["parabolic_mult"] * low30 and bars[-1]["dv"] >= s["parabolic_volume"] * med_dv:
            return f"parabolic: {bars[-1]['c'] / low30:.1f}x its 30-day low on {bars[-1]['dv'] / med_dv:.0f}x normal volume"
    return in_unlock_window(sym, now, unlocks, s["unlock_days_before"])


def breakout(bars, s):
    """Today's close is a new 20-day high, on 2.5x normal dollar volume, above the 50-day average."""
    if len(bars) < max(60, s["mom_min_days"]):
        return None
    last, prior = bars[-1], bars[-21:-1]
    med_dv = stats.median(b["dv"] for b in prior)
    sma50 = sum(b["c"] for b in bars[-51:-1]) / 50
    if last["c"] > max(b["h"] for b in prior) and last["dv"] > s["mom_vol_surge"] * med_dv and last["c"] > sma50:
        return {"close": last["c"], "close_ts": last["ts"] + DAY, "surge": last["dv"] / med_dv if med_dv else 0,
                "room": room(bars, s), "median_dollar_vol": stats.median(b["dv"] for b in bars[-30:])}
    return None


# ---------------------------------------------------------------- the daily momentum scan (slow; once a day)
def scan(k, now, s, delistings=(), out_path=None, pause=1.0):
    """Looks at every liquid Kraken USD coin for a breakout on the last daily close. Takes a couple of minutes."""
    pairs = k.public("AssetPairs")
    cands = {}
    for pid, i in pairs.items():
        alt = i.get("altname", "")
        sym = {"XBT": "BTC", "XDG": "DOGE"}.get(alt[:-3], alt[:-3])
        if not alt.endswith("USD") or i.get("quote") not in ("ZUSD", "USD") or ".d" in pid or i.get("status", "online") != "online":
            continue
        if sym in NOT_COINS or sym in CORE or sym in delistings or i.get("aclass_base", "currency") != "currency":
            continue
        cands[pid] = (sym, alt)
    tick = k.public("Ticker")
    liquid = [(sym, alt) for pid, (sym, alt) in cands.items()
              if tick.get(pid) and float(tick[pid]["v"][1]) * float(tick[pid]["p"][1]) >= s["mom_min_dollar_vol"] * 0.5]
    found, checked, snap = [], 0, {}
    for sym, alt in sorted(liquid):
        try:
            bars = completed_daily(k, alt, now)
        except Exception:
            continue
        checked += 1
        if bars:                                           # point-in-time record: what was liquid that day, and its close
            snap[sym] = [bars[-1]["ts"], bars[-1]["c"], round(bars[-1]["dv"]), round(stats.median(b["dv"] for b in bars[-30:]))]
        if len(bars) >= s["mom_min_days"] and stats.median(b["dv"] for b in bars[-30:]) >= s["mom_min_dollar_vol"]:
            sig = breakout(bars, s)
            if sig:
                found.append(dict(sig, sym=sym, alt=alt))
        if pause:
            time.sleep(pause)
    found.sort(key=lambda x: -x["surge"])
    res = {"ts": now, "day": dt.datetime.fromtimestamp(now, dt.timezone.utc).date().isoformat(), "checked": checked, "signals": found}
    if out_path:
        tmp = out_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1)
        os.replace(tmp, out_path)
        udir = os.path.join(os.path.dirname(out_path), "universe")
        os.makedirs(udir, exist_ok=True)
        with open(os.path.join(udir, res["day"][:7] + ".jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"day": res["day"], "ts": now, "fields": ["bar_ts", "close", "dollar_vol", "median_dollar_vol_30d"],
                                "coins": snap}, separators=(",", ":")) + "\n")
    return res


def load_scan(path=None):
    try:
        with open(path or SCAN_PATH, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


# ---------------------------------------------------------------- news themes
def theme_heat(titles, themes):
    return {name: sum(1 for h in titles if any(k in h.lower() for k in th.get("keywords", []))) for name, th in themes.items()}


def hot_themes(heat, themes, history, s):
    """A theme is hot when today's headlines mention it a lot, and (once there's history) far more than usual."""
    hot = []
    for name, n in heat.items():
        if not themes.get(name, {}).get("coins"):
            continue
        past = [d.get("heat", {}).get(name, 0) for d in (history or [])[-7:]]
        base = sum(past) / len(past) if len(past) >= 3 else None
        if n >= s["theme_hot_count"] and (base is None or n >= s["theme_hot_ratio"] * max(base, 1.0)):
            hot.append(name)
    return hot


def read_news(s, themes, fetch_titles=None, history_path=None, now=None):
    """Headlines from the radar's news feeds -> theme heat and the hot themes."""
    if fetch_titles is None:
        import radar
        fetch_titles = radar.headlines
    titles = fetch_titles()
    try:
        with open(history_path or NEWS_HISTORY, encoding="utf-8") as f:
            history = json.load(f)
    except Exception:
        history = []
    today = dt.datetime.fromtimestamp(now or time.time(), dt.timezone.utc).date().isoformat()
    history = [h for h in history if h.get("day") != today]          # "usual" means previous days only
    heat = theme_heat(titles, themes)
    return {"heat": heat, "hot": hot_themes(heat, themes, history, s), "headlines": len(titles)}


def pending_buys(L, live):
    """Coins with a buy-now order on the way (any book). Claude's resting dip orders don't count."""
    states = ("approved", "awaiting_approval") + live.OPEN_STATES
    return {r["sym"] for r in L["orders"] if r["side"] == "buy" and r["status"] in states
            and (r.get("how") == "now" or r.get("book") in ("momentum", "theme"))}


def record_news(res, path):
    """Keeps one entry per day (the day's highest heat per theme) for the 'far more than usual' test."""
    try:
        with open(path, encoding="utf-8") as f:
            hist = json.load(f)
    except Exception:
        hist = []
    day = dt.datetime.fromtimestamp(res.get("ts") or time.time(), dt.timezone.utc).date().isoformat()
    if hist and hist[-1].get("day") == day:
        hist[-1]["heat"] = {k: max(v, hist[-1]["heat"].get(k, 0)) for k, v in res["heat"].items()}
    else:
        hist.append({"day": day, "heat": dict(res["heat"])})
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(hist[-60:], f)
    os.replace(tmp, path)


def plan_theme_buys(L, live, now, s, budget, auto, themes, hot, pairs, tick, bars_fn, unlocks=None, delistings=(), quote=None):
    """For each hot theme, buy the coins the market is actually rewarding: price above the 5-day high on 2x volume.
    In shadow mode the same signals are only logged and graded."""
    mode = book_mode(s, "theme")
    if mode == "off" or not s["theme_on"] or not hot:
        return []
    if mode == "live" and (L.get("breaker") or L.get("buying_paused")):
        return []
    pos = held(L, live)
    live_states = ("approved", "awaiting_approval") + live.OPEN_STATES
    used = sum(p["cost"] for p in pos.values() if p.get("book") == "theme") + sum(
        max(0.0, (r.get("usd") or 0) - r["filled_cost"] - r["fee"]) for r in L["orders"]
        if r.get("book") == "theme" and r["side"] == "buy" and r["status"] in live_states)
    left = s["theme_alloc_pct"] / 100 * budget - used
    busy = set(pos) | pending_buys(L, live)
    last_exit = L.setdefault("last_exit_ts", {})
    made = []
    for name in hot:
        count = len({r["sym"] for r in L["orders"] if r.get("theme") == name and r["side"] == "buy"
                     and (r["status"] in live_states or (r.get("filled_qty", 0) > 0 and r["sym"] in pos))})
        for sym in themes.get(name, {}).get("coins", []):
            if mode == "live" and (count >= s["theme_max_per_theme"] or left < s["mom_min_usd"]):
                break
            if mode == "shadow" and recently_shadowed(L, "theme", sym, now):
                continue
            alt = live.altname(sym)
            if sym in CORE or sym in busy or sym in delistings or alt not in pairs or alt not in tick:
                continue
            if now - last_exit.get(sym, 0) < s["mom_cooldown_days"] * DAY:
                continue
            if in_unlock_window(sym, now, unlocks, s["unlock_days_before"]):
                continue
            bars = _bars(bars_fn, alt)
            if not bars or len(bars) < 30:
                continue
            med_dv = stats.median(b["dv"] for b in bars[-20:])
            if med_dv < s["theme_min_dollar_vol"]:
                continue
            t = tick[alt]
            hi = max(b["h"] for b in bars[-s["theme_lookback_days"]:])
            if not (t["last"] > hi and t.get("dv24", 0) >= s["theme_vol_surge"] * med_dv):
                continue
            if t["last"] > hi * s["theme_max_extension"]:
                live.log(L, f"Theme {name}: {sym} already ran {t['last'] / hi:.1f}x past its 5-day high; not chasing.")
                continue
            rm = room(bars, s)
            hard_dist = min(s["hard_mult"] * rm, s["hard_max"])
            usd = min(s["theme_risk_pct"] / 100 * budget / (hard_dist + 0.012), s["theme_max_usd"], left, 0.02 * med_dv)
            if mode == "shadow":
                made.append(shadow(L, live, "theme", sym, t["ask"], now,
                                   f"Theme '{name}' hot; above its 5-day high ({_px(live, hi)}) on {t.get('dv24', 0) / med_dv:.1f}x volume.",
                                   theme=name, surge=round(t.get("dv24", 0) / med_dv, 2), room=round(rm, 3), usd_if_live=round(usd, 2),
                                   price_source="ticker", btc_price=(quote("BTC") if quote else None)))
                continue
            if usd < s["mom_min_usd"]:
                continue
            r = live.new_rec(L, kind="theme", book="theme", theme=name, sym=sym, side="buy", how="now", usd=round(usd, 2), exec="maker",
                             patience=900, max_price=t["last"] * 1.03, expires_ts=now + 6 * 3600,
                             status="approved" if auto else "awaiting_approval", approved_ts=now if auto else None,
                             approved_by="auto mode" if auto else None,
                             reason=(f"News theme '{name}' is hot in crypto headlines and {sym} broke above its 5-day high "
                                     f"({_px(live, hi)}) on {t.get('dv24', 0) / med_dv:.1f}x normal volume. "
                                     f"Hard stop {hard_dist * 100:.0f}% under the buy."))
            made.append(r); busy.add(sym); left -= usd; count += 1
            live.log(L, f"Theme buy: {live.describe(r)}" + ("" if auto else " (waiting for your OK)"))
            live.notify(L, f"Theme buy ({name}): {sym}", live.describe(r))
    return made


# ---------------------------------------------------------------- exits (every pass)
def held(L, live):
    """Tideline's positions, without slivers too small to sell on Kraken (those count as closed, R4)."""
    return {s_: p for s_, p in live.positions(L).items() if not p.get("dust")}


def active_sales(L, live, sym, tick, now):
    """Every sale of this coin that is going out now (see active_sale)."""
    out, seen = [], set()
    while True:
        r = active_sale(L, live, sym, tick, now, skip=seen)
        if r is None:
            return out
        out.append(r); seen.add(r["id"])


def sale_left(r, held):
    """Coins this sale still has to sell."""
    if r.get("target_qty") is not None:
        return max(0.0, r["target_qty"] - r.get("filled_qty", 0.0))
    q = r.get("qty")
    want = held if q == "all" else held * float(q[:-1]) / 100 if isinstance(q, str) else min(float(q), held)
    return max(0.0, want - r.get("filled_qty", 0.0))


def active_sale(L, live, sym, tick, now, skip=()):
    """A sale of this coin that is going out now (on Kraken, or due to go). Armed plan take-profits and stops that
    haven't been reached are NOT active: the coin keeps its stop-loss on Kraken meanwhile (D-020)."""
    t = tick.get(live.altname(sym)) or {}
    for r in L["orders"]:
        if r["sym"] != sym or r["side"] != "sell" or r.get("kind") == "exit-hard" or r.get("venue") or r["id"] in skip:
            continue
        if r["status"] in live.OPEN_STATES:
            return r
        if r["status"] != "approved" or (r.get("active_ts") and r["active_ts"] > now):
            continue
        how, lvl = r.get("how"), r.get("price")
        if how == "now":
            return r
        if how in ("limit", "stop") and lvl and t and not live.sell_armed(r, t):     # reached: going out (one rule, V1)
            return r
    return None


def manage_exits(L, k, live, pairs, tick, bal, now, s, bars_fn=None, unlocks=None):
    """Keeps one hard stop on Kraken for every Tideline position, checks soft stops on new daily closes, trails
    winners (tighter after parabolic runs and near unlocks) and takes a third at +50%. The sell records it makes
    are approved by these rules. Precedence: see docs/POLICIES.md."""
    bars_fn = bars_fn or (lambda alt: completed_daily(k, alt, now))
    pos = {s_: p for s_, p in live.positions(L).items() if not p.get("dust")}   # a sliver below the minimum is closed (R4)
    ex = L.setdefault("exits", {})
    is_open = lambda r: r["status"] in ("approved",) + live.OPEN_STATES
    for sym in list(ex):
        if sym not in pos:                              # the position just closed: every sale of it is over (C2)
            del ex[sym]
            L.setdefault("last_exit_ts", {})[sym] = now
            for r in L["orders"]:
                if r["side"] == "sell" and r["sym"] == sym and is_open(r) and not r.get("venue"):
                    _drop(r, "position closed", now, live)
    for r in L["orders"]:                               # no position and no buy on the way: nothing for it to sell
        if (r["side"] == "sell" and r["sym"] not in pos and is_open(r) and not r.get("venue")
                and not live.waits_for_its_buy(L, r)):      # only a stop placed with its own buy waits for it (R3, V7)
            _drop(r, "position closed", now, live)
    for sym, p in pos.items():
        alt = live.altname(sym)
        info, t = pairs.get(alt), tick.get(alt)
        if not info or not t:
            continue
        avg = p["cost"] / p["qty"]
        core = sym in CORE and (p.get("book") or "plan") == "plan"
        st = ex.get(sym)
        if st is not None and st.get("gen") is not None and p.get("gen") is not None and st["gen"] != p["gen"]:
            live.log(L, f"{sym}: a new position (the last one was sold); fresh stops.")
            st = None                                   # never inherit the old position's stops (D-020)
        if st is not None and "gen" not in st:
            st["gen"] = p.get("gen")                    # older ledgers: adopt the current generation
        if st is None or abs(st["avg"] / avg - 1) > 0.002:
            bars = _bars(bars_fn, alt)
            rm = room(bars, s)
            old = st or {}
            soft, hard = avg * (1 - rm), avg * (1 - min(s["hard_mult"] * rm, s["hard_max"]))
            if old and not core:                        # the same position grew: its stop never moves down
                soft, hard = max(soft, old.get("soft") or 0.0), max(hard, old.get("hard") or 0.0)
            st = ex[sym] = {"avg": avg, "room": rm, "soft": soft, "hard": hard, "gen": p.get("gen"),
                            "peak": max(old.get("peak", avg), avg), "part_done": old.get("part_done", False), "core": core,
                            "last_close_ts": old.get("last_close_ts") or (bars[-1]["ts"] if bars else 0),
                            "opened_ts": old.get("opened_ts", now), "book": p.get("book") or "plan", "tight": old.get("tight"),
                            "first_cost": old.get("first_cost", p["cost"]), "adds": old.get("adds", 0),
                            "add_checked_ts": old.get("add_checked_ts"), "tp_rid": old.get("tp_rid")}
            if core:
                st.update(hard=avg * (1 - s["core_disaster"]), soft=None)
                if not old:
                    live.log(L, f"{sym}: disaster stop {_px(live, st['hard'])} (45% under cost) on Kraken. No other exits for the crash plan's core coins.")
            elif not old:
                live.log(L, f"{sym}: room {rm * 100:.0f}%. Soft stop {_px(live, st['soft'])} on daily closes; "
                            f"hard stop {_px(live, st['hard'])} resting on Kraken; a third sells at {_px(live, avg * (1 + s['part_gain']))}.")
        # the +50% third counts as done only once it has actually sold something
        tp = next((r for r in L["orders"] if r["id"] == st.get("tp_rid")), None) if st.get("tp_rid") else None
        if tp is not None and tp["status"] not in ("approved",) + live.OPEN_STATES:
            if tp.get("filled_qty", 0) > 0:
                st["part_done"] = True
            st["tp_rid"] = None
        if not core:
            bars = _bars(bars_fn, alt) or []
            new = [b for b in bars if b["ts"] > st["last_close_ts"] and b["ts"] + DAY > st["opened_ts"]]
            for b in new:
                st["last_close_ts"] = b["ts"]
                if b["c"] <= st["soft"]:                # always acted on, whatever else is pending
                    if not any(r["sym"] == sym and r.get("kind") == "exit-stop" and is_open(r) for r in L["orders"]):
                        for r in L["orders"]:
                            if r["sym"] == sym and r["side"] == "sell" and is_open(r) and not r.get("venue"):
                                _drop(r, "the daily-close stop is selling everything", now, live)
                        live.new_rec(L, kind="exit-stop", book=st["book"], sym=sym, side="sell", how="now", qty="all", exec="taker",
                                     status="approved", approved_ts=now, approved_by="rule: daily close below the stop",
                                     reason=f"Rule: {sym} closed the day at {_px(live, b['c'])}, below its stop {_px(live, st['soft'])}.")
                        live.log(L, f"{sym} closed below its stop ({_px(live, b['c'])} < {_px(live, st['soft'])}): selling.")
                        live.notify(L, f"Selling {sym}: closed below its stop", f"Close {_px(live, b['c'])}, stop {_px(live, st['soft'])}.")
                    break
                st["peak"] = max(st["peak"], b["c"])
                upto = bars[:bars.index(b) + 1]
                why = tight_reason(upto, sym, s, b["ts"] + DAY, unlocks)
                rm_today = room(upto, s) * (s["tighten_factor"] if why else 1.0)
                if why and why != st.get("tight"):
                    live.log(L, f"{sym}: trailing stop tightened ({why}).")
                st["tight"] = why
                new_soft = st["peak"] * (1 - rm_today)
                if st["peak"] >= st["avg"] * (1 + s["breakeven_mult"] * st["room"]):
                    new_soft = max(new_soft, st["avg"] * 1.02)
                if new_soft > st["soft"] * 1.0001:
                    st["soft"] = new_soft
                    st["hard"] = max(st["hard"], new_soft * 0.85)
                    live.log(L, f"{sym}: stop raised to {_px(live, st['soft'])} (hard {_px(live, st['hard'])}).")
            if (not st["part_done"] and not st.get("tp_rid") and not active_sale(L, live, sym, tick, now)
                    and t["last"] >= st["avg"] * (1 + s["part_gain"])):
                r = live.new_rec(L, kind="exit-tp", book=st["book"], sym=sym, side="sell", how="now", qty=f"{s['part_share'] * 100:.4f}%",
                                 exec="maker", patience=900, status="approved", approved_ts=now, approved_by="rule: sell a third at +50%",
                                 reason=f"Rule: {sym} is up 50% over its cost ({_px(live, st['avg'])}): sell a third, let the rest run.")
                st["tp_rid"] = r["id"]
                live.log(L, f"{sym} is up 50%: selling a third (rule).")
                live.notify(L, f"{sym} up 50%: selling a third", f"Cost {_px(live, st['avg'])}, now {_px(live, t['last'])}.")
        sales = active_sales(L, live, sym, tick, now)
        selling = sum(sale_left(r, p["qty"]) for r in sales)
        lot = 10 ** -info["lot_decimals"]
        if sales and selling >= p["qty"] - lot:         # the whole position is going out: its stop comes off first
            for r in L["orders"]:
                if r["sym"] == sym and r.get("kind") == "exit-hard" and is_open(r):
                    _drop(r, "a sale of all of it is going out", now, live)
            continue
        # The stop covers everything that isn't being sold right now (P0-05), and never more than Tideline can prove is
        # its own on Kraken (D-026). Stop + sales never add up to more than Tideline holds.
        want_qty = live.floor_to(min(p["qty"] - selling, live.own_on_kraken(L, info, bal)), info["lot_decimals"])
        if want_qty <= 0 or want_qty < info["ordermin"]:
            continue
        hards = [r for r in L["orders"] if r["sym"] == sym and r.get("kind") == "exit-hard" and is_open(r) and not r.get("cancel_wanted")]
        keep = None
        for r in hards:
            same_px = r.get("price") and abs(r["price"] / st["hard"] - 1) < 0.02
            same_qty = isinstance(r.get("qty"), (int, float)) and abs(r["qty"] - want_qty) <= max(10 ** -info["lot_decimals"], want_qty * 0.002)
            if keep is None and same_px and same_qty:
                keep = r
            else:
                _drop(r, "replaced: stop moved or holding changed", now, live)
        staying = [r for r in L["orders"] if r["sym"] == sym and r.get("kind") == "exit-hard" and r["status"] in live.OPEN_STATES
                   and not r.get("cancel_wanted")]
        if keep is None and not staying:               # the replacement goes out right after the old stop comes off
            last = next((r for r in reversed(L["orders"]) if r["sym"] == sym and r.get("kind") == "exit-hard"), None)
            if last is not None and last["status"] == "rejected":       # Kraken refused it: back off, don't spam
                fails = st["hard_refusals"] = st.get("hard_refusals", 0) + (1 if st.get("hard_refused_id") != last["id"] else 0)
                st["hard_refused_id"] = last["id"]
                if now - (last.get("closed_ts") or now) < min(7200, 300 * 2 ** (fails - 1)):
                    continue
            else:
                st["hard_refusals"] = 0
            live.new_rec(L, kind="exit-hard", book=st["book"], sym=sym, side="sell", how="stop", price=round(st["hard"], 10), qty=want_qty,
                         exec="taker", status="approved", approved_ts=now,
                         approved_by="rule: disaster stop" if st["core"] else "rule: hard stop",
                         reason=(f"Disaster stop: sell all {sym} if it falls 45% under its cost ({_px(live, st['avg'])})." if st["core"] else
                                 f"Hard stop for {sym}, resting on Kraken so it works with the PC off. "
                                 f"Soft stop {_px(live, st['soft'])} on daily closes."))


def _bars(fn, alt):
    try:
        return fn(alt)
    except Exception:
        return None


def _drop(r, why, now, live):
    if r["status"] in live.OPEN_STATES:
        if not r.get("cancel_wanted"):
            r["cancel_wanted"] = why
    elif r["status"] == "approved":
        r.update(status="cancelled", note=why, closed_ts=now)


def _px(live, x):
    return live.C.px(x)


# ---------------------------------------------------------------- momentum buys
def plan_momentum(L, live, scan_res, now, s, budget, auto, unlocks=None, quote=None):
    """Turns the latest daily scan's signals into buy records, within every limit (or shadow entries)."""
    mode = book_mode(s, "momentum")
    if mode == "off" or not s["mom_on"] or not scan_res:
        return []
    if mode == "live" and (L.get("breaker") or L.get("buying_paused")):
        return []
    done = L.setdefault("mom_days_done", [])
    if scan_res.get("day") in done or now - scan_res.get("ts", 0) > 20 * 3600:
        return []
    L["mom_days_done"] = (done + [scan_res["day"]])[-30:]
    pos = held(L, live)
    live_states = ("approved", "awaiting_approval") + live.OPEN_STATES
    used = sum(p["cost"] for p in pos.values() if p.get("book") == "momentum") + sum(
        max(0.0, (r.get("usd") or 0) - r["filled_cost"] - r["fee"]) for r in L["orders"]
        if r.get("book") == "momentum" and r["side"] == "buy" and r["status"] in live_states)
    open_syms = {x for x, p in pos.items() if p.get("book") == "momentum"} | {
        r["sym"] for r in L["orders"] if r.get("book") == "momentum" and r["side"] == "buy" and r["status"] in live_states}
    busy = pending_buys(L, live)
    left = s["mom_alloc_pct"] / 100 * budget - used
    last_exit = L.setdefault("last_exit_ts", {})
    made = []
    for sig in scan_res.get("signals", []):
        if mode == "live" and (len(made) >= s["mom_max_new_per_day"] or len(open_syms) >= s["mom_max_open"]):
            break                                       # shadow mode logs every signal, so the whole rule gets graded
        sym = sig["sym"]
        if sym in open_syms or sym in pos or sym in busy or sym in CORE:
            continue
        if now - last_exit.get(sym, 0) < s["mom_cooldown_days"] * DAY:
            live.log(L, f"Momentum: skipped {sym}, sold it less than {s['mom_cooldown_days']} days ago (no churning).")
            continue
        if in_unlock_window(sym, now, unlocks, s["unlock_days_before"]):
            live.log(L, f"Momentum: skipped {sym}, token unlock coming up.")
            continue
        hard_dist = min(s["hard_mult"] * sig["room"], s["hard_max"])
        usd = min(s["mom_risk_pct"] / 100 * budget / (hard_dist + 0.012), s["mom_max_usd"], left)
        if mode == "shadow":
            px = quote(sym) if quote else None              # what it would have cost when the signal was seen (R-04)
            made.append(shadow(L, live, "momentum", sym, px or sig["close"], now,
                               f"New 20-day closing high ({_px(live, sig['close'])}) on {sig['surge']:.1f}x volume, above its 50-day average.",
                               surge=round(sig["surge"], 2), room=round(sig["room"], 3), usd_if_live=round(usd, 2),
                               signal_close=sig["close"], price_source="ticker" if px else "close",
                               btc_price=quote("BTC") if quote else None))
            continue
        if usd < s["mom_min_usd"]:
            live.log(L, f"Momentum: {sym} signalled but the momentum budget is used up.")
            break
        r = live.new_rec(L, kind="momentum", book="momentum", sym=sym, side="buy", how="now", usd=round(usd, 2), exec="maker",
                         patience=1800, max_price=sig["close"] * (1 + s["mom_max_chase"]), expires_ts=now + 12 * 3600,
                         status="approved" if auto else "awaiting_approval", approved_ts=now if auto else None,
                         approved_by="auto mode" if auto else None,
                         reason=(f"Momentum: {sym} closed at a new 20-day high ({_px(live, sig['close'])}) on {sig['surge']:.1f}x normal volume, "
                                 f"above its 50-day average. Hard stop {hard_dist * 100:.0f}% under the buy."))
        made.append(r); open_syms.add(sym); left -= usd
        live.log(L, f"Momentum buy: {live.describe(r)}" + ("" if auto else " (waiting for your OK)"))
        live.notify(L, f"Momentum buy: {sym}", live.describe(r))
    if not made:
        live.log(L, f"Momentum scan {scan_res.get('day')}: {len(scan_res.get('signals', []))} signal(s), no new buys.")
    return made


# ---------------------------------------------------------------- circuit breaker
def check_breaker(L, live, budget, s, now):
    """Stops NEW speculative buys when Tideline's money has fallen breaker_loss_pct from its highest value (a high-water
    mark, so gains are protected too, P0-13). Buys of those kinds resting on Kraken come off. Exits keep working. By
    policy (docs/POLICIES.md, owner's choice) the crash plan's core-coin dip buys continue unless breaker_blocks_core is
    on. Reset by you; the next trip is measured from that point."""
    if L.get("breaker"):
        return L["breaker"]
    prices = L.get("prices", {})
    pos = live.positions(L)
    value = sum(p["qty"] * prices.get(sym, p["cost"] / p["qty"]) for sym, p in pos.items())
    equity = budget + value - live.spent(L)              # what Tideline's budget is worth right now
    peak = L["equity_peak"] = max(L.get("equity_peak") or budget, equity)
    drop = peak - equity
    if drop >= s["breaker_loss_pct"] / 100 * peak:
        L["breaker"] = {"ts": now, "peak": round(peak, 2), "equity": round(equity, 2),
                        "reason": f"Tideline's money is down {live.money(drop)} ({drop / peak * 100:.0f}%) from its high of "
                                  f"{live.money(peak)}. New speculative buys are stopped until you reset; exits keep working."}
        for r in L["orders"]:
            if r["side"] == "buy" and r["status"] in live.OPEN_STATES and not r.get("cancel_wanted") and not spared_by_breaker(L, r, s):
                r["cancel_wanted"] = "circuit breaker"
        live.log(L, "CIRCUIT BREAKER: " + L["breaker"]["reason"])
        live.notify(L, "Tideline circuit breaker", L["breaker"]["reason"], urgent=True)
    return L.get("breaker")


def spared_by_breaker(L, r, s):
    """The crash plan's core-coin buys keep going under the breaker unless you chose otherwise (breaker_blocks_core)."""
    return (r.get("book") or "plan") == "plan" and r["sym"] in CORE and not s.get("breaker_blocks_core", False)


# ---------------------------------------------------------------- adding to winners
def plan_adds(L, live, now, s, budget, auto, tick, bars_fn, unlocks=None):
    """Buys more of a momentum/theme winner after a fresh closing high on healthy volume, paid for by locked-in profit.
    Only meaningful once a momentum or theme book trades live; off by default."""
    if book_mode(s, "add") != "live" or not s["add_on"] or L.get("breaker") or L.get("buying_paused"):
        return []
    pos = held(L, live)
    ex = L.get("exits", {})
    states = ("approved", "awaiting_approval") + live.OPEN_STATES
    made = []
    for sym, p in pos.items():
        st = ex.get(sym)
        book = p.get("book")
        if not st or st.get("core") or book not in ("momentum", "theme") or st.get("adds", 0) >= s["add_max"]:
            continue
        if any(r["sym"] == sym and r["status"] in states and r.get("kind") != "exit-hard" for r in L["orders"]):
            continue                                    # something is already happening with this coin
        bars = _bars(bars_fn, live.altname(sym)) or []
        if len(bars) < 22 or bars[-1]["ts"] != st.get("last_close_ts") or st.get("add_checked_ts") == bars[-1]["ts"]:
            continue
        st["add_checked_ts"] = bars[-1]["ts"]           # one look per daily close
        b = bars[-1]
        if b["c"] < st["peak"] * 0.999 or st.get("tight") or in_unlock_window(sym, now, unlocks, s["unlock_days_before"]):
            continue                                    # needs a fresh closing high; never into a blow-off or an unlock
        med = stats.median(x["dv"] for x in bars[-21:-1])
        if not med or b["dv"] < s["add_vol_ratio"] * med:
            continue                                    # the buyers are fading
        t = tick.get(live.altname(sym))
        if not t or not st.get("soft") or st["soft"] >= t["ask"]:
            continue
        price, soft = t["ask"], st["soft"]
        locked = soft * p["qty"] - p["cost"]            # profit the stop already protects
        if locked <= 0:
            continue
        can = locked / (1 - soft / price)               # the most that keeps the whole position at break-even at the stop
        alloc = s["mom_alloc_pct" if book == "momentum" else "theme_alloc_pct"] / 100 * budget
        used = sum(x["cost"] for x in pos.values() if x.get("book") == book) + sum(
            max(0.0, (r.get("usd") or 0) - r.get("filled_cost", 0) - r.get("fee", 0)) for r in L["orders"]
            if r.get("book") == book and r["side"] == "buy" and r["status"] in states)
        usd = min(can * 0.9, s["add_max_frac"] * st.get("first_cost", p["cost"]), s["add_cap_usd"] - p["cost"], alloc - used)
        if usd < s["mom_min_usd"]:
            continue
        r = live.new_rec(L, kind="add", book=book, sym=sym, side="buy", how="now", usd=round(usd, 2), exec="maker", patience=900,
                         max_price=price * 1.02, expires_ts=now + 6 * 3600,
                         status="approved" if auto else "awaiting_approval", approved_ts=now if auto else None,
                         approved_by="auto mode" if auto else None,
                         reason=(f"Adding to a winner: {sym} made a new closing high ({_px(live, b['c'])}) on {b['dv'] / med:.1f}x normal volume. "
                                 f"It is sized so the whole position is still at break-even or better at its daily-close stop "
                                 f"({_px(live, soft)}); a fast drop to the hard stop on Kraken could still end in a small loss."))
        st["adds"] = st.get("adds", 0) + 1
        made.append(r)
        live.log(L, f"Add to winner: {live.describe(r)}" + ("" if auto else " (waiting for your OK)"))
        live.notify(L, f"Adding to {sym}", live.describe(r))
    return made
