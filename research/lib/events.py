"""Event engine (H-001R's rule and its matched controls; shared by H-001R, H-014 and M-001b's event nulls).

Signals (H-001R): autopilot.breakout on the daily bars up to and including the signal day (the live function: close
above the highest HIGH of the prior 20 bars, dollar volume > 2.5 x their median, close above the prior 50 bars'
average, at least 90 bars), for coins eligible at the entry decision (universe at the next day's 00:00 UTC).
Entry: the next day's open; skipped if that open is > 1.05 x the signal close (chase cap). One open trade per coin;
no new trade in a coin until 5 days after its exit. Exits: exits.simulate (the live exits with realistic fills).

Controls (H-001R primary): for each event, 200 seeded draws (controls.seeded_choice) from the coins eligible that day,
same liquidity band, not signalling that day, not the coin itself. Same entry (next open, the same 5% cap against the
control's own previous close), same exits, same costs. A control that misses its fill is a missed fill (counted) and
left out of that event's control mean.

Every (coin, entry day) trade is simulated once and cached, at `base` and `high`."""
import numpy as np
import pandas as pd

import autopilot as A
from . import costs, controls, exits

S = dict(A.DEFAULTS)
DAY = 86400
CHASE = 1.05
REENTRY_DAYS = 5


class EventEngine:
    def __init__(self, panel, hourly=None, scenarios=("base", "high")):
        self.P = panel
        self.scen = scenarios
        self.hourly = {}
        if hourly is not None:
            for p, g in hourly.groupby("pair"):
                self.hourly[p] = [{"ts": int(r.ts), "o": r.o, "h": r.h, "l": r.l} for r in g.itertuples(index=False)]
        self.cache = {}
        self.require_cache = hourly is None           # without hourly bars, an uncached trade can't be simulated faithfully

    # ---------------------------------------------------------------- signals
    def h001r_signals(self, start_day=0):
        """[(j, signal_day)] for the live breakout rule, entry eligibility checked at signal_day + 1."""
        P, out = self.P, []
        for j, p in enumerate(P.pairs):
            bars = P.bars.get(p, [])
            for k in range(len(bars)):
                d = P.day(bars[k]["ts"])
                if d + 1 >= len(P.days) or d + 1 < start_day or not P.elig[d + 1, j]:
                    continue
                if A.breakout(bars[:k + 1], S):
                    out.append((j, d))
        return sorted(out, key=lambda x: (x[1], x[0]))

    # ---------------------------------------------------------------- one trade
    def trade(self, j, t):
        """The trade in coin j entered at day t's open: dict(filled, ret_base, ret_high, exit_day, why_missed)."""
        key = (j, t)
        if key in self.cache:
            return self.cache[key]
        if self.require_cache:
            raise KeyError(f"trade {key} not cached and no hourly bars loaded (run precompute first)")
        P = self.P
        p = P.pairs[j]
        k = P.bar_ix[p].get(int(P.day_ts[t])) if p in P.bar_ix else None
        prev = P.C_ffill[t - 1, j] if t > 0 else np.nan
        if k is None:
            r = {"filled": False, "why_missed": "no bar at the entry open"}
        elif not (prev > 0):
            r = {"filled": False, "why_missed": "no previous close"}
        elif P.O[t, j] > CHASE * prev:
            r = {"filled": False, "why_missed": "chase cap (open > 1.05 x signal close)"}
        else:
            bars = P.bars[p]
            band = P.band[t, j] or "L1"
            cls = costs.cost_class(P.base.iloc[j], band)
            r = {"filled": True}
            for sc in self.scen:
                x = exits.simulate(bars, k, bars[k]["o"], cls, sc, delisted=bool(P.delisted[j]), hourly=self.hourly.get(p))
                r[f"ret_{sc}"] = x["ret"]
                if sc == "base":
                    r["exit_day"] = P.day(x["exit_ts"]) if x["exit_ts"] is not None else t
                    r["censored"], r["delisted"] = x["censored"], x["delisted"]
        self.cache[key] = r
        return r

    def precompute(self, days=None, progress=None):
        """Simulate every eligible (coin, entry day) once (controls draw from all of them)."""
        P = self.P
        days = range(1, len(P.days)) if days is None else days
        n = 0
        for t in days:
            for j in np.flatnonzero(P.elig[t]):
                self.trade(int(j), t)
                n += 1
            if progress and t % 30 == 0:
                progress(t, n)
        return n

    # ---------------------------------------------------------------- a run
    def run(self, signals, seeds=range(200), planted=None, replace_coin=None):
        """signals: [(j, signal_day)] sorted by day. Applies the entry rules, draws controls, returns per-event arrays.
        planted(event_index) -> extra return added before costs (power runs). replace_coin(t, j) -> N4 swap."""
        P = self.P
        seeds = list(seeds)
        busy_until = {}
        by_day = {}
        for j, d in signals:
            by_day.setdefault(d, []).append(j)
        ev = []
        missed = {"chase": 0, "other": 0, "blocked": 0}
        ctrl_missed = 0
        thin = 0
        for d in sorted(by_day):
            t = d + 1
            signalling = {P.pairs[j] for j in by_day[d]}
            for j in by_day[d]:
                jj = replace_coin(t, j) if replace_coin else j
                if busy_until.get(jj, -10**9) >= t:
                    missed["blocked"] += 1
                    continue
                tr = self.trade(jj, t)
                if not tr["filled"]:
                    missed["chase" if tr["why_missed"].startswith("chase") else "other"] += 1
                    continue
                busy_until[jj] = tr["exit_day"] + REENTRY_DAYS - 1
                pool = self._pool(t, jj, signalling | {P.pairs[jj]})
                thin += len(pool) < controls.THIN
                date = P.days[t].strftime("%Y-%m-%d")
                cr = np.full(len(seeds), np.nan)
                for si, s in enumerate(seeds):
                    c = controls.seeded_choice(pool, P.pairs[jj], date, s)
                    if c is None:
                        continue
                    ct = self.trade(P.pos[c], t)
                    if ct["filled"]:
                        cr[si] = ct["ret_base"]
                    else:
                        ctrl_missed += 1
                x = planted(len(ev)) if planted else 0.0
                rt = costs.round_trip(costs.cost_class(P.base.iloc[jj], P.band[t, jj] or "L1"), "base")
                ev.append({"j": jj, "t": t, "month": P.days[t].strftime("%Y-%m"), "year": P.days[t].year,
                           "ret_base": tr["ret_base"] + x * (1 - rt), "ret_high": tr["ret_high"] + x * (1 - rt),
                           "ctrl": cr, "pool": len(pool), "exit_day": tr["exit_day"]})
        return {"events": ev, "missed": missed, "control_missed": ctrl_missed, "thin": thin, "n_seeds": len(seeds)}

    def _pool(self, t, j, exclude):
        P = self.P
        b = P.band[t, j]
        base = P.base.iloc[j]
        js = np.flatnonzero(P.elig[t])
        return sorted(P.pairs[c] for c in js if P.band[t, c] == b and P.base.iloc[c] != base and P.pairs[c] not in exclude)
