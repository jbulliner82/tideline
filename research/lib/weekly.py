"""Weekly-portfolio engine (H-012's rule; shared by H-012, H-013, H-020 and M-001b). One code path for real scores and
for nulls: a score is a provenance.Feature, checked against each decision time.

The rule (H-012, fixed): each Monday 00:00 UTC (the Sunday bar's close) rank the eligible coins by score; N = eligible
coins with a score; N < 15 -> cash that week. K = ceil(N/5), min 3, max 10. Keep a held coin while it is eligible and
its rank <= 0.4 N; sell the rest at Monday's open. Buy the best-ranked coins not held until K are held, each with 1/K of
the current book value (less if cash is short: then equal shares of the cash). Held positions aren't rebalanced.
Every position carries the live hard stop: entry x (1 - min(1.6 x room, 45%)), room = autopilot.room on the bars
before entry; intraday; a later day opening at or below it fills at the open (taker fee, no slippage, as exits.py),
otherwise at the stop minus slippage. Costs from costs.py on every buy and sell. Cash earns 0%.

Matched-coin controls (H-012 primary): for every strategy entry, a coin eligible that Monday in the same band and the
same 30-day volatility tercile (band only if that leaves < 5 coins, flagged), not in that week's top quintile, not the
coin itself; drawn per seed with controls.seeded_choice. Each seed's control book makes the same trades at the same
times (same share of its own book, same exit time, its own hard stop). A control position whose strategy twin left
intraday (its stop) is sold at that day's close.

Interpretations fixed here, before any run (M-001b): rank <= 0.4 N keeps; weekly returns are book value at Monday's
open (before trading) to the next Monday's open; a coin with no bar at a Monday open is not bought (missed fill) and
held ones are marked/sold at the last close; a delisted coin (bars stop inside the segment) is sold at its last close
minus taker and 2% slippage; the planted-effect hook multiplies a strategy position's value by (1 + x) each week."""
import math
import numpy as np
import pandas as pd

import autopilot as A
from . import costs, controls

S = dict(A.DEFAULTS)
DAY = 86400
SCEN_SLIP = {sc: {c: costs.SLIP[c] * costs.SLIP_MULT[sc] for c in costs.SLIP} for sc in costs.SCENARIOS}
TAKER = costs.FEE["taker"]


class WeeklyEngine:
    def __init__(self, panel, start_day=None, end_day=None, min_eligible=15):
        """start_day/end_day: panel day indices bounding the Mondays used (default: the first day with >= 15 eligible
        coins to the panel's end)."""
        P = self.P = panel
        first = P.first_trade_day(min_eligible) if start_day is None else start_day
        last = len(P.days) - 1 if end_day is None else end_day
        mondays = [i for i in range(len(P.days)) if P.days[i].weekday() == 0 and first <= i <= last]
        self.mondays = [i for i in mondays if i + 7 <= last]               # a full week must fit before the end
        self.next = {m: m + 7 for m in self.mondays}
        self.min_eligible = min_eligible
        self._stops = {}
        self._cls = {}

    # ---------------------------------------------------------------- per (entry Monday, coin) stop path
    def stop(self, e, j):
        """(stop_day, fill_px, gap) for a position in coin j bought at day e's open; stop_day = 10**9 if never."""
        key = (e, j)
        if key in self._stops:
            return self._stops[key]
        P = self.P
        p = P.pairs[j]
        bars = P.bars[p]
        k = P.bar_ix[p].get(int(P.day_ts[e]))
        if k is None:
            self._stops[key] = (10**9, np.nan, False); return self._stops[key]
        rm = A.room(bars[max(0, k - 20):k], S)
        entry = bars[k]["o"]
        hard = entry * (1 - min(S["hard_mult"] * rm, S["hard_max"]))
        out = (10**9, np.nan, False)
        for kk in range(k, len(bars)):
            b = bars[kk]
            if kk > k and b["o"] <= hard:
                out = (P.day(b["ts"]), b["o"], True); break
            if b["l"] <= hard:
                out = (P.day(b["ts"]), hard, False); break
        self._stops[key] = out
        return out

    def cls_slip(self, i, j, scen):
        c = costs.cost_class(self.P.base.iloc[j], self.P.band[i, j])
        return SCEN_SLIP[scen][c]

    def px_open(self, i, js):
        """Open at day i for coins js; the last close where there is no bar that day."""
        o = self.P.O[i, js]
        return np.where(np.isnan(o), self.P.C_ffill[i, js], o)

    # ---------------------------------------------------------------- decisions (strategy only)
    def decide(self, score, k_index):
        """Ranks for Monday k: (N, ranked pairs list by score desc, rank dict, top quintile set)."""
        P = self.P
        i = self.mondays[k_index]
        row = P.days[i] - pd.Timedelta(days=1)
        v = score.at(int(P.day_ts[i]), row)                                 # provenance check: raises on look-ahead
        js = np.flatnonzero(P.elig[i])
        vals = v.reindex([P.pairs[j] for j in js]).to_numpy(float)
        ok = ~np.isnan(vals)
        js, vals = js[ok], vals[ok]
        order = js[np.lexsort((js, -vals))]                                 # score desc, ties by pair order
        self._scored = set(int(j) for j in order)
        N = len(order)
        rank = {int(j): r + 1 for r, j in enumerate(order)}
        topq = set(int(j) for j in order[:math.ceil(N / 5)]) if N else set()
        return N, [int(j) for j in order], rank, topq

    # ---------------------------------------------------------------- the run
    def run(self, score, seeds=range(200), scenarios=("base", "high"), planted=None, replace_coin=None,
            weeks=None, controls_need_score=False):
        """score: provenance.Feature. planted(k, j) -> extra weekly return for a strategy position (power runs).
        replace_coin(i, j, rank_info) -> coin to buy instead of j (N4: the coin swapped for a random same-band coin).
        weeks: optional (k0, k1) slice of Monday indices. controls_need_score: draw controls only from coins that have
        a score that Monday (a coin with no score is not eligible: M-001b's N2 wording). Returns arrays and logs."""
        P = self.P
        self._need_score = controls_need_score
        ks = list(range(len(self.mondays)))
        if weeks:
            ks = ks[weeks[0]:weeks[1]]
        seeds = list(seeds)
        books = {}
        for sc in scenarios:
            arms = 1 + (len(seeds) if sc == "base" else 0)
            books[sc] = {"cash": np.full(arms, 1.0), "slots": [], "arms": arms, "vals": []}
        log = {"weeks": [], "cash_weeks": 0, "entries": 0, "thin_controls": 0, "missed_fills": 0,
               "control_missed": 0, "coin_pnl": {}}
        decided = []
        for kk, k in enumerate(ks):
            i = self.mondays[k]
            nxt = self.next[i]
            N, order, rank, topq = self.decide(score, k)
            cash_week = N < self.min_eligible
            K = min(10, max(3, math.ceil(N / 5))) if not cash_week else 0
            decided.append((i, N, cash_week))
            for sc, bk in books.items():
                self._mark(bk, i)                                           # value before trading
            # which slots stay
            held = {}
            for sl in books[scenarios[0]]["slots"]:
                if sl["open"]:
                    held[sl["coin0"]] = sl
            keep = set()
            if not cash_week:
                for j in held:
                    if P.elig[i, j] and rank.get(j, 10**9) <= 0.4 * N:
                        keep.add(j)
            for sc, bk in books.items():
                for sl in bk["slots"]:
                    if sl["open"] and sl["coin0"] not in keep:
                        self._sell(bk, sl, i, sc, log)
            # buys
            new = []
            if not cash_week:
                for j in order:
                    if len(keep) + len(new) >= K:
                        break
                    if j not in keep:
                        new.append(j)
            for sc, bk in books.items():                                    # 1/K of book value, or equal cash shares
                value = bk["cash"].copy()
                for sl in bk["slots"]:
                    if sl["alive"].any():
                        value += np.where(sl["alive"], sl["units"] * np.nan_to_num(self.px_open(i, sl["coins"])), 0.0)
                bk["each"] = np.minimum(value / K, bk["cash"] / len(new)) if new else None
            for j in new:
                jj = replace_coin(i, j, (N, order, rank, topq)) if replace_coin else j
                if np.isnan(P.O[i, jj]):
                    log["missed_fills"] += 1                                # no bar at the open: not bought
                    continue
                ctrl = self._control_draws(i, jj, topq, seeds, log) if len(seeds) else []
                for sc, bk in books.items():
                    coins = np.array([jj] + (ctrl if sc == "base" else []), int)
                    self._buy(bk, i, coins, bk["each"], sc, log, j)
                log["entries"] += 1
            # the week: stops, planted effects
            for sc, bk in books.items():
                self._week(bk, i, nxt, sc, planted, k)
            log["cash_weeks"] += cash_week
        for sc, bk in books.items():
            self._mark(bk, self.next[self.mondays[ks[-1]]])
        out = {"mondays": [self.mondays[k] for k in ks], "log": log, "decided": decided}
        for sc, bk in books.items():
            v = np.array(bk["vals"])                                        # (weeks+1, arms)
            r = v[1:] / v[:-1] - 1
            out[f"r_{sc}"] = r[:, 0]
            out[f"total_{sc}"] = v[-1, 0] / v[0, 0] - 1
            if sc == "base" and bk["arms"] > 1:
                out["r_controls"] = r[:, 1:]
                out["total_controls"] = v[-1, 1:] / v[0, 1:] - 1
            if sc == "base":
                out["final_value"] = v[-1, 0]
        # coin profit: realised + marked
        bk = books["base"]
        pnl = {}
        for sl in bk["slots"]:
            j = sl["coin0"]
            val = sl["proceeds"][0] + (sl["units"][0] * self.px_open(self.next[self.mondays[ks[-1]]], np.array([sl["coins"][0]]))[0]
                                       if sl["alive"][0] else 0.0)
            pnl[P.pairs[sl["coins"][0]]] = pnl.get(P.pairs[sl["coins"][0]], 0.0) + val - sl["cost"][0]
        out["coin_pnl"] = pnl
        return out

    # ---------------------------------------------------------------- book mechanics (vectorised over arms)
    def _mark(self, bk, i):
        val = bk["cash"].copy()
        for sl in bk["slots"]:
            if sl["alive"].any():
                px = self.px_open(i, sl["coins"])
                val += np.where(sl["alive"], sl["units"] * np.nan_to_num(px), 0.0)
        bk["vals"].append(val)

    def _sell(self, bk, sl, i, sc, log, at_close=False):
        P = self.P
        al = sl["alive"]
        if al.any():
            js = sl["coins"]
            px = P.C_ffill[i, js] if at_close else self.px_open(i, js)
            extra = np.where(P.delisted[js] & (i > P.last_day[js]), 0.02, 0.0)
            proceeds = sl["units"] * px * (1 - sl["slip"] - extra) * (1 - TAKER)
            proceeds = np.where(al, np.nan_to_num(proceeds), 0.0)
            bk["cash"] += proceeds
            sl["proceeds"] += proceeds
            sl["alive"] = np.zeros_like(al)
        sl["open"] = False

    def _buy(self, bk, i, coins, each, sc, log, j0):
        P = self.P
        amount = np.minimum(each, bk["cash"])
        o = P.O[i, coins]
        ok = ~np.isnan(o)
        if sc == "base":
            log["control_missed"] += int((~ok[1:]).sum())
        slip = np.array([self.cls_slip(i, j, sc) for j in coins])
        buy_px = o * (1 + slip) * (1 + TAKER)
        units = np.where(ok, amount / np.where(ok, buy_px, 1.0), 0.0)
        spent = np.where(ok, amount, 0.0)
        bk["cash"] -= spent
        bk["slots"].append({"coin0": j0, "coins": coins, "units": units, "alive": ok.copy(), "entry": i, "slip": slip,
                            "cost": spent, "proceeds": np.zeros(len(coins)), "open": True})

    def _week(self, bk, i, nxt, sc, planted, k):
        P = self.P
        for sl in bk["slots"]:
            if not sl["alive"].any():
                continue
            stopped0 = None
            for a in np.flatnonzero(sl["alive"]):
                j = int(sl["coins"][a])
                sd, fill, gap = self.stop(sl["entry"], j)
                if i <= sd < nxt:
                    if gap:
                        pr = sl["units"][a] * fill * (1 - TAKER)
                    else:
                        pr = sl["units"][a] * fill * (1 - sl["slip"][a]) * (1 - TAKER)
                    bk["cash"][a] += pr
                    sl["proceeds"][a] += pr
                    sl["alive"][a] = False
                    if a == 0:
                        stopped0 = sd
            if stopped0 is not None:
                # the strategy position left intraday: its control twins leave at that day's close
                al = sl["alive"].copy()
                if al.any():
                    js = sl["coins"]
                    pr = np.where(al, sl["units"] * np.nan_to_num(P.C_ffill[stopped0, js]) * (1 - sl["slip"]) * (1 - TAKER), 0.0)
                    bk["cash"] += pr
                    sl["proceeds"] += pr
                    sl["alive"] = np.zeros_like(al)
                sl["open"] = False
            elif planted is not None and sl["alive"][0]:
                sl["units"][0] *= 1 + planted(k, int(sl["coins"][0]))

    def _control_draws(self, i, j, topq, seeds, log):
        P = self.P
        js = np.flatnonzero(P.elig[i])
        if getattr(self, "_need_score", False):
            js = [c for c in js if c in self._scored]
        base = P.base.iloc[j]
        cand = [c for c in js if c != j and P.base.iloc[c] != base and c not in topq and P.band[i, c] == P.band[i, j]]
        vt = P.vol_tercile[i, j]
        pool = [c for c in cand if P.vol_tercile[i, c] == vt and vt >= 0]
        if len(pool) < controls.THIN:
            pool = cand                                              # COMMON: fall back to band only, flagged
            log["thin_controls"] += 1
        names = sorted(P.pairs[c] for c in pool)
        date = P.days[i].strftime("%Y-%m-%d")
        out = [controls.seeded_choice(names, P.pairs[j], date, s) for s in seeds]
        return [P.pos[x] if x is not None else j for x in out]       # an empty pool leaves the coin itself (flagged)
