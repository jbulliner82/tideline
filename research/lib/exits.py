"""The live exit rules (TRADING_POLICY.md -> Exits; autopilot.manage_exits) on historical daily bars.

autopilot.manage_exits is not a pure function (it reads and writes the ledger and the Kraken client), so it is PORTED
here; its pure helpers autopilot.room, autopilot.atr_pct (via room) and autopilot.tight_reason are imported, and the
settings are autopilot.DEFAULTS. Deviations from live, all forced by history or by bars instead of ticks:
  1. Token unlocks have no history: tightening comes only from the parabolic rule (tight_reason with no unlocks).
  2. The +50% third is checked against each bar's high, not the live ticker, and fills at the level as a maker order
     (live: maker, then a capped taker after 15 minutes). Fills are assumed; queue position isn't modelled.
  3. Order quantities, lot sizes, the hard stop's re-placement after a partial sale and Kraken's minimums aren't
     modelled: positions are fractions (1 = all).
  4. Adds to winners are not modelled (a separate rule, H-011/K-5 territory).
Fill rules (R-01 spec):
  - Hard stop (intraday): if a bar opens at or below it, fill at the OPEN (gap); otherwise at the stop minus slippage.
    Taker.
  - Daily-close soft stop: sell everything at the NEXT bar's open, taker.
  - Same bar touches the hard stop and the +50% level: resolved with hourly bars; if hourly is missing (or both are in
    the same hour), the stop is assumed to come first.
  - No time limit. Open at data end: if the pair kept trading to the archive's end, marked to market at the last close
    (taker exit costs applied) and flagged `censored`; if the pair's data stopped early (delisted), exit at the last
    close minus taker and 2% slippage (`base`) and, separately, at -50% (`stress`)."""
import os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import autopilot as A  # noqa: E402  (pure helpers and DEFAULTS only)
from . import costs  # noqa: E402

DAY = 86400
S = dict(A.DEFAULTS)


def _resolve_same_bar(hourly, day_ts, hard, tp):
    """'tp_first' only if an hour reaches the +50% level strictly before any hour touches the stop."""
    hrs = [h for h in (hourly or []) if day_ts <= h["ts"] < day_ts + DAY]
    if not hrs:
        return "stop_first", "no hourly bars"
    for h in hrs:
        hit_stop, hit_tp = h["l"] <= hard or h["o"] <= hard, h["h"] >= tp
        if hit_stop:
            return "stop_first", "same hour" if hit_tp else "hourly"
        if hit_tp:
            return "tp_first", "hourly"
    return "stop_first", "hourly never touched either (bar data disagree)"


def simulate(bars, i, entry_px, cls, scenario="base", core=False, delisted=False, hourly=None, s=S):
    """bars: completed daily bars of one pair (dicts with ts, o, h, l, c, dv), sorted. The position is bought at
    entry_px during bars[i] (normally its open). Returns a dict: ret (net, after all costs), legs, reason, flags."""
    buy = costs.buy_price(entry_px, cls, scenario)
    avg = entry_px
    rm = A.room(bars[:i], s)
    soft = None if core else avg * (1 - rm)
    hard = avg * (1 - (s["core_disaster"] if core else min(s["hard_mult"] * rm, s["hard_max"])))
    peak, part_done, left, legs, flags = avg, False, 1.0, [], []
    tp_level = avg * (1 + s["part_gain"])

    def sell(frac, px, why, ts, exec_="taker", extra=0.0):
        nonlocal left
        legs.append({"frac": frac, "px": px, "why": why, "ts": ts,
                     "proceeds": frac * costs.sell_proceeds(px, cls, scenario, exec_, extra)})
        left -= frac

    for j in range(i, len(bars)):
        b = bars[j]
        stop_hit = b["l"] <= hard or (j > i and b["o"] <= hard)
        tp_hit = (not core) and (not part_done) and b["h"] >= tp_level
        order = None
        if stop_hit and tp_hit:
            order, how = _resolve_same_bar(hourly, b["ts"], hard, tp_level)
            flags.append(f"same-bar stop and +50% on {b['ts']}: {order} ({how})")
        if tp_hit and order != "stop_first":
            sell(left * s["part_share"], tp_level, "+50% third", b["ts"], "maker")
            part_done = True
        if stop_hit:
            gap = j > i and b["o"] <= hard
            if gap:
                sell(left, b["o"], "hard stop (gap: filled at the open)", b["ts"], "taker")
                legs[-1]["proceeds"] = legs[-1]["frac"] * b["o"] * (1 - costs.FEE["taker"])
            else:
                sell(left, hard, "hard stop", b["ts"], "taker")
            break
        if core:
            continue
        if b["c"] <= soft:                                    # daily close below the soft stop: next open, taker
            if j + 1 < len(bars):
                sell(left, bars[j + 1]["o"], "soft stop (daily close)", bars[j + 1]["ts"], "taker")
            else:
                flags.append("soft stop on the last bar: no next open")
                break
            break
        peak = max(peak, b["c"])
        why = A.tight_reason(bars[:j + 1], "", s, b["ts"] + DAY, None)
        rm_today = A.room(bars[:j + 1], s) * (s["tighten_factor"] if why else 1.0)
        new_soft = peak * (1 - rm_today)
        if peak >= avg * (1 + s["breakeven_mult"] * rm):
            new_soft = max(new_soft, avg * 1.02)
        if new_soft > soft * 1.0001:
            soft = new_soft
            hard = max(hard, new_soft * 0.85)
    out = {"entry_ts": bars[i]["ts"], "entry_px": entry_px, "room": rm, "legs": legs, "flags": flags,
           "censored": False, "delisted": False}
    if left > 1e-12:
        last = bars[-1]
        if delisted:
            base_px = costs.sell_proceeds(last["c"], cls, scenario, "taker", 0.02)
            out.update(delisted=True, reason="pair stopped trading (delisted)")
            got = sum(l["proceeds"] for l in legs)
            out["ret_stress"] = (got + left * last["c"] * 0.5) / buy - 1
            legs.append({"frac": left, "px": last["c"], "why": "delisted: last close - taker - 2%", "ts": last["ts"],
                         "proceeds": left * base_px})
        else:
            out.update(censored=True, reason="still open at data end (marked to market)")
            legs.append({"frac": left, "px": last["c"], "why": "marked to market", "ts": last["ts"],
                         "proceeds": left * costs.sell_proceeds(last["c"], cls, scenario, "taker")})
    else:
        out["reason"] = legs[-1]["why"]
    out["ret"] = sum(l["proceeds"] for l in legs) / buy - 1
    out["exit_ts"] = legs[-1]["ts"] if legs else None
    return out
