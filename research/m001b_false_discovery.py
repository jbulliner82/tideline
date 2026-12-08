"""M-001b: false-discovery lab on segment B only (QUEUE 2d). Registration: research/hypotheses/M-001b_false_discovery_lab.md.

    PY=python
    $PY research/m001b_false_discovery.py precompute        simulate every eligible (coin, entry day) trade once (cache)
    $PY research/m001b_false_discovery.py guards            N5, N6 must be refused; the real score accepted
    $PY research/m001b_false_discovery.py nulls --only N1-weekly [--n 1000]   (N1-weekly N2-weekly N4-weekly N1-event N4-event)
    $PY research/m001b_false_discovery.py family [--n 1000]  N7 family stage
    $PY research/m001b_false_discovery.py search [--n 200]   N7 search-then-confirm stage
    $PY research/m001b_false_discovery.py power [--n 200]
    $PY research/m001b_false_discovery.py probes
    $PY research/m001b_false_discovery.py r14b [--n 200]     R-14b known-answer check with random signals
    $PY research/m001b_false_discovery.py report

Data: segments.SegmentData("B") only (the parquet read is filtered to segment B; any other date raises). The engines are
research/lib/weekly.py (H-012's rule) and research/lib/events.py (H-001R's rule): the code that will judge H-001R and
H-012..H-021. Every simulation row is appended to research/results/2026-12-07-M001b/<name>.csv as it finishes; a rerun
skips finished rows, so separate commands can run in parallel processes. Control draws use seeds 0..199 (as registered).
Null seeds are recorded per row and never overlap the calibration-check seeds 10,000..10,999, which stay unused.

Interpretations fixed here, before any null was run (also in the result file):
- Weekly decision rows: the Sunday row, checked by provenance.Feature.at against Monday 00:00 UTC.
- Weekly primary: weekly strategy return minus the mean of the 200 seed control books, block bootstrap over calendar
  months, 3-month blocks (stats default); 1-month blocks reported as a sensitivity (R-14b's minimum for <= 30 days).
- Event primary (H-001R): per-event return minus the mean of its filled controls; 3-month blocks; 2-month sensitivity.
- H-012 condition 3 uses the calendar years present (segment B has no full year after its 15-coin start in 2025-03).
- H-001R condition 4 (promotion test #4) is the mean net return per calendar year after base costs, >= 2 positive
  years when 2 or more years are present.
- N1 event rate = H-001R's signal count on B / eligible coin-days on B (so N1 makes as many events as the real rule).
- N7 family = 3 weekly arms (N1, N2, N1; H-012's pass list) + 3 event arms (N1; H-001R's list with the Holm p replacing
  its CI condition, as F1 does). An N2 arm with < 8 covered weeks is replaced by N1 (counted).
- N7 search: 50 candidates alternating N1/N2 (N2 with < 8 covered B1 weeks replaced by N1, counted); best = lowest
  B1 primary p (ties: higher estimate); the winner is run once on B2 with H-012's pass list at alpha 0.05 and at
  Holm's first threshold 0.0083.
- Power: planted extra return ~ Normal(mu, sigma) on N1 selections, sigma = median over coins of the std of the coin's
  weekly open-to-open return minus that week's eligible-coin mean (coins with >= 8 weeks on B), used for both engines.
"""
import argparse, csv, datetime as dt, hashlib, json, math, os, pickle, subprocess, sys, time
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(1, ROOT)                     # autopilot's pure helpers (breakout, room); its module level reads no files (T-001 step 4)
from lib import controls, costs, events, panel, prereg, provenance as PV, segments, stats, symbols, weekly  # noqa: E402

OUT = os.path.join(HERE, "results", "2026-12-07-M001b")
CACHE = os.path.join(ROOT, "data", "research", "m001b_cache")
TRADES = os.path.join(CACHE, "trades_B.pkl")
REG = os.path.join(HERE, "hypotheses", "M-001b_false_discovery_lab.md")
SEEDS = range(200)
ALPHA = 0.05
HOLM = [0.05 / 6, 0.05 / 5, 0.05 / 4, 0.05 / 3, 0.05 / 2, 0.05]
BLOCK = 3
SENS_BLOCK = {"weekly": 1, "event": 2}
NBOOT = 10_000
DAY = 86400
NULLS = ("N1-weekly", "N2-weekly", "N4-weekly", "N1-event", "N4-event")
SEED_BASE = {"N1-weekly": 1_000_000, "N2-weekly": 2_000_000, "N4-weekly": 4_000_000, "N1-event": 1_500_000,
             "N4-event": 4_500_000, "family": 7_000_000, "search": 7_500_000, "r14b": 8_000_000, "power": 9_000_000}
B1_END = pd.Timestamp("2025-07-31", tz="UTC")
POWER_MU = {"weekly": (0.005, 0.01, 0.02), "event": (0.02, 0.05)}


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def git_head():
    return subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


def peak_mb():
    """This process's peak working set (Windows), MB; None elsewhere."""
    try:
        import ctypes
        from ctypes import wintypes

        class PMC(ctypes.Structure):
            _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t), ("a", ctypes.c_size_t), ("b", ctypes.c_size_t),
                        ("c", ctypes.c_size_t), ("d", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t)]
        pmc = PMC(); pmc.cb = ctypes.sizeof(PMC)
        k32, psapi = ctypes.WinDLL("kernel32"), ctypes.WinDLL("psapi")
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
        psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
        return round(pmc.PeakWorkingSetSize / 2**20)
    except Exception:                                                     # noqa: BLE001
        return None


# ---------------------------------------------------------------------------------------------- setup
class Lab:
    def __init__(self, hourly=False):
        t0 = time.time()
        self.seg = segments.SegmentData("B")
        daily = self.seg.load(1440)
        man = json.load(open(os.path.join(ROOT, "data", "research", "kraken", "MANIFEST.json"), encoding="utf-8"))
        allpairs = sorted({r["pair"] for r in man["pairs"] if r["interval"] == 1440})
        self.first_bar = {r["pair"]: r["first_bar"] for r in man["pairs"] if r["interval"] == 1440}
        P = self.P = panel.Panel(daily, symbols.Mapper(allpairs), self.seg)
        self.W = weekly.WeeklyEngine(P)
        if hourly:
            ever = [P.pairs[j] for j in np.flatnonzero(P.elig.any(0))]
            self.E = events.EventEngine(P, self.seg.load(60, pairs=ever))
        else:
            self.E = events.EventEngine(P, None)                         # refuses any trade not in the cache
        if os.path.exists(TRADES):
            self.E.cache = pickle.load(open(TRADES, "rb"))
        sub = daily[daily["pair"].isin(P.pairs)]
        c, a = PV.panel(sub, "c", P.days)
        self.close, self.cavail = c.reindex(columns=P.pairs), a.reindex(columns=P.pairs)
        dv, dva = PV.panel(sub, "dv", P.days)
        self.dv, self.dvavail = dv.reindex(columns=P.pairs), dva.reindex(columns=P.pairs)
        self.ret21 = PV.ret_feature(self.close, self.cavail, 21, name="H-012 21-day return")
        sm = pd.read_csv(os.path.join(HERE, "step0", "sector_map.csv"), keep_default_na=False)
        sec = {r.base: {s for s in r.sectors.split(";") if s} for r in sm.itertuples()}
        self.sectors = {p: sec.get(P.base[p], set()) for p in P.pairs}
        self._tables, self._mkt = {}, {}
        self._sig = None
        self.setup_s = time.time() - t0

    def save_trades(self):
        os.makedirs(CACHE, exist_ok=True)
        tmp = TRADES + ".tmp"
        pickle.dump(self.E.cache, open(tmp, "wb"))
        os.replace(tmp, TRADES)

    def signals(self):
        if self._sig is None:
            self._sig = self.E.h001r_signals()
        return self._sig

    def n1_rate(self):
        return len(self.signals()) / self.P.elig[1:].sum()

    def week_range(self, part):
        """(k0, k1) Monday-index slice for 'B', 'B1' or 'B2' (weeks assigned by their Monday)."""
        ms = [self.P.days[i] for i in self.W.mondays]
        if part == "B":
            return (0, len(ms))
        cut = sum(m <= B1_END for m in ms)
        return (0, cut) if part == "B1" else (cut, len(ms))

    # ------------------------------------------------------------------ null features and generators
    def random_scores(self, seed):
        """N1: i.i.d. uniform score per coin per row (only the Sunday row is ever read), known at its row's close."""
        rng = np.random.default_rng(seed)
        v = pd.DataFrame(rng.random(self.close.shape), index=self.close.index, columns=self.close.columns)
        a = pd.DataFrame(np.repeat((self.P.day_ts + DAY)[:, None], len(self.P.pairs), 1).astype(float),
                         index=v.index, columns=v.columns)
        return PV.Feature(v, a, f"N1 random scores seed {seed}")

    def shifted21(self, days):
        return PV.shifted(self.ret21, days, f"N2 21-day return shifted {days} d")

    def n2_coverage(self, f):
        """Per Monday: True if >= 15 eligible coins have a shifted value at the decision row."""
        P, out = self.P, []
        for i in self.W.mondays:
            row = f.values.loc[P.days[i] - pd.Timedelta(days=1)]
            out.append(int(row.reindex([P.pairs[j] for j in np.flatnonzero(P.elig[i])]).notna().sum()) >= 15)
        return out

    def n2_validity(self, f, mondays):
        """Mean over Mondays of the cross-sectional Spearman correlation between the shifted score and the coin's own
        unshifted score at the decision row (M-001b: should be ~ 0)."""
        P, rs = self.P, []
        for i in mondays:
            row = P.days[i] - pd.Timedelta(days=1)
            js = [P.pairs[j] for j in np.flatnonzero(P.elig[i])]
            x = pd.concat([f.values.loc[row].reindex(js), self.ret21.values.loc[row].reindex(js)], axis=1).dropna()
            if len(x) >= 10:
                rs.append(x.rank().corr().iloc[0, 1])
        return float(np.mean(rs)) if rs else float("nan")

    def n2_feature(self, seed, part="B", min_weeks=8):
        """(feature, shift, weeks slice or None if < min_weeks covered weeks in `part`)."""
        s = int(np.random.default_rng(seed).integers(180, 541))
        f = self.shifted21(s)
        cov = self.n2_coverage(f)
        k0, k1 = self.week_range(part)
        ks = [k for k in range(k0, k1) if cov[k]]
        if len(ks) < min_weeks:
            return f, s, None
        return f, s, (ks[0], k1)

    def n1_events(self, seed, q):
        """N1 events: each eligible coin-day signals with probability q (independent), entry next day."""
        rng = np.random.default_rng(seed)
        P, out = self.P, []
        for d in range(len(P.days) - 1):
            js = np.flatnonzero(P.elig[d + 1])
            out += [(int(j), d) for j in js[rng.random(len(js)) < q]]
        return out

    def swap(self, seed):
        """N4: the coin is replaced by a coin eligible that day, same band (same day => same BTC regime), not itself."""
        rng = np.random.default_rng(seed)
        P = self.P

        def f(t, j, *_):
            js = [c for c in np.flatnonzero(P.elig[t]) if P.band[t, c] == P.band[t, j] and c != j]
            return int(rng.choice(js)) if js else j
        return f

    # ------------------------------------------------------------------ weekly decision (H-012's pass list)
    def market_total(self, mondays):
        """Liquid-alt market: all eligible coins equal weight, rebalanced each Monday open, turnover charged at base
        (taker fee plus the coin's slippage on each unit of weight traded)."""
        key = (mondays[0], mondays[-1])
        if key in self._mkt:
            return self._mkt[key]
        P, v, w_prev = self.P, 1.0, {}
        for i in mondays:
            nxt = i + 7
            js = [int(j) for j in np.flatnonzero(P.elig[i]) if not np.isnan(P.O[i, j])]
            w = {j: 1.0 / len(js) for j in js} if len(js) >= 15 else {}
            cost = sum(abs(w.get(j, 0) - w_prev.get(j, 0)) *
                       (costs.FEE["taker"] + costs.SLIP[costs.cost_class(P.base.iloc[j], P.band[i, j] or "L1")])
                       for j in set(w) | set(w_prev))
            v *= 1 - cost
            if w:
                rel = {j: (P.O[nxt, j] if not np.isnan(P.O[nxt, j]) else P.C_ffill[nxt, j]) / P.O[i, j] for j in w}
                g = sum(w[j] * rel[j] for j in w)
                v *= g
                w_prev = {j: w[j] * rel[j] / g for j in w}
            else:
                w_prev = {}
        self._mkt[key] = v - 1
        return v - 1

    def weekly_eval(self, out, block=BLOCK):
        r, rc = out["r_base"], out["r_controls"]
        months = [self.P.days[i].strftime("%Y-%m") for i in out["mondays"]]
        exc = r - rc.mean(1)
        est, lo, hi, p = stats.block_bootstrap_p(exc, months, n=NBOOT, block=block, seed=0)
        years = sorted({self.P.days[i].year for i in out["mondays"]})
        yr_ok = [exc[np.array([self.P.days[i].year == y for i in out["mondays"]])].mean() > 0 for y in years]
        srt = np.sort(exc)
        net = out["final_value"] - 1.0
        top = max(out["coin_pnl"].values()) if out["coin_pnl"] else 0.0
        c = {"c2_total_base": out["total_base"] > 0, "c2_total_high": out["total_high"] > 0,
             "c2_beats_market": out["total_base"] > self.market_total(out["mondays"]),
             "c3_years": sum(yr_ok) >= math.ceil(2 * len(years) / 3),
             "c4_wo_best2": (srt[:-2].mean() if len(srt) > 2 else -1.0) > 0,
             "c4_coin_third": net > 0 and top <= net / 3,
             "c5_beats_95pct": (out["total_base"] > out["total_controls"]).mean() >= 0.95}
        return {"est": est, "lo": lo, "hi": hi, "p": p, "n": len(exc), **{k: bool(v) for k, v in c.items()},
                "pass_rest": bool(all(c.values()))}

    # ------------------------------------------------------------------ event decision (H-001R's pass list)
    def event_eval(self, out, block=BLOCK):
        ev = out["events"]
        ctrl = np.vstack([e["ctrl"] for e in ev]) if ev and len(ev[0]["ctrl"]) else np.empty((len(ev), 0))
        ok = ~np.isnan(ctrl).all(1) if ctrl.shape[1] else np.zeros(len(ev), bool)
        if ok.sum() < 3:
            return {"est": np.nan, "lo": np.nan, "hi": np.nan, "p": 1.0, "n": int(ok.sum()), "c1_ci": False,
                    "pass_rest": False}
        rb = np.array([e["ret_base"] for e in ev]); rh = np.array([e["ret_high"] for e in ev])
        cm = np.nanmean(np.where(ok[:, None], ctrl, 0.0), 1)
        exc = (rb - cm)[ok]
        months = [e["month"] for e, o in zip(ev, ok) if o]
        est, lo, hi, p = stats.block_bootstrap_p(exc, months, n=NBOOT, block=block, seed=0)
        srt = np.sort(exc)
        coin = {}
        for e, x in zip(ev, rb):
            coin[e["j"]] = coin.get(e["j"], 0.0) + x
        tot = rb.sum()
        yrs = {}
        for e, x in zip(ev, rb):
            yrs.setdefault(e["year"], []).append(x)
        ypos = sum(np.mean(v) > 0 for v in yrs.values())
        seed_avgs = np.nanmean(ctrl[ok], 0)
        c = {"c1_ci": lo > 0, "c2_mean_base": rb.mean() > 0, "c2_mean_high": rh.mean() > 0,
             "c3_wo_best2": (srt[:-2].mean() if len(srt) > 2 else -1.0) > 0,
             "c3_coin_third": tot > 0 and max(coin.values()) <= tot / 3,
             "c4_years": ypos >= min(2, len(yrs)),
             "c5_beats_95pct": (exc.mean() + cm[ok].mean() > seed_avgs).mean() >= 0.95}
        return {"est": est, "lo": lo, "hi": hi, "p": p, "n": len(exc), **{k: bool(v) for k, v in c.items()},
                "pass_rest": bool(all(v for k, v in c.items() if k != "c1_ci"))}

    # ------------------------------------------------------------------ one simulated test
    def weekly_test(self, score, weeks=None, planted=None, replace_coin=None, sens=True, controls_need_score=False):
        out = self.W.run(score, seeds=SEEDS, planted=planted, replace_coin=replace_coin, weeks=weeks,
                         controls_need_score=controls_need_score)
        r = self.weekly_eval(out)
        if sens:
            r["p_sens"] = self.weekly_eval(out, block=SENS_BLOCK["weekly"])["p"]
        r["log"] = {k: v for k, v in out["log"].items() if k != "weeks"}
        r["mondays"] = out["mondays"]
        return r

    def event_test(self, sigs, planted=None, replace_coin=None, sens=True):
        out = self.E.run(sigs, seeds=SEEDS, planted=planted, replace_coin=replace_coin)
        r = self.event_eval(out)
        if sens:
            r["p_sens"] = self.event_eval(out, block=SENS_BLOCK["event"])["p"]
        r["log"] = {"missed": out["missed"], "control_missed": out["control_missed"], "thin": out["thin"],
                    "events": len(out["events"])}
        return r

    # ------------------------------------------------------------------ power
    def idio_sigma(self):
        P, res = self.P, {}
        for i in self.W.mondays:
            n = i + 7
            js = np.flatnonzero(P.elig[i])
            o1 = np.where(np.isnan(P.O[n, js]), P.C_ffill[n, js], P.O[n, js])
            r = o1 / P.O[i, js] - 1
            ok = ~np.isnan(r)
            if ok.sum() < 2:
                continue
            for j, x in zip(js[ok], r[ok] - r[ok].mean()):
                res.setdefault(int(j), []).append(x)
        sd = [np.std(v, ddof=1) for v in res.values() if len(v) >= 8]
        return float(np.median(sd)), len(sd)

    # ------------------------------------------------------------------ R-14b tables
    def table(self, t):
        if t not in self._tables:
            self._tables[t] = self.P.table(t)
        return self._tables[t]


# ---------------------------------------------------------------------------------------------- csv helpers
def append(name, row):
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    new = not os.path.exists(path)
    if not new:                                            # a row must match the file's header, name for name
        with open(path, encoding="utf-8") as f:
            head = next(csv.reader(f), [])
        if head != list(row):
            raise ValueError(f"{name}: row keys {list(row)} differ from the header {head}")
    with open(path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(row), lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow(row)


def read(name):
    path = os.path.join(OUT, name)
    return list(csv.DictReader(open(path, encoding="utf-8"))) if os.path.exists(path) else []


def done(name, key="id"):
    return {r[key] for r in read(name)}


def clean(d):
    out = {}
    for k, v in d.items():
        if isinstance(v, (np.bool_, bool)):
            out[k] = bool(v)
        elif isinstance(v, (float, np.floating)):
            out[k] = "" if np.isnan(v) else round(float(v), 8)
        elif isinstance(v, (np.integer,)):
            out[k] = int(v)
        elif isinstance(v, (dict, list)):
            out[k] = json.dumps(v, default=lambda x: x.item() if hasattr(x, "item") else str(x))
        else:
            out[k] = v
    return out


CONDS_W = ("c2_total_base", "c2_total_high", "c2_beats_market", "c3_years", "c4_wo_best2", "c4_coin_third", "c5_beats_95pct")
CONDS_E = ("c1_ci", "c2_mean_base", "c2_mean_high", "c3_wo_best2", "c3_coin_third", "c4_years", "c5_beats_95pct")


def result_row(r, kind):
    """kind 'weekly' or 'event': that engine's conditions. 'both': every condition of both engines, blank where it
    doesn't apply (for a file that mixes engines, so each column keeps one meaning)."""
    if kind == "both":
        cs = {c: r.get(c, "") for c in CONDS_W + CONDS_E}
    else:
        cs = {c: r.get(c, False) for c in (CONDS_W if kind == "weekly" else CONDS_E)}
    return {"p": r["p"], "p_sens": r.get("p_sens", np.nan), "est": r["est"], "lo": r["lo"], "hi": r["hi"], "n": r["n"],
            "pass_rest": r["pass_rest"], **cs, "log": r.get("log", {})}


# ---------------------------------------------------------------------------------------------- commands
def cmd_precompute(a):
    lab = Lab(hourly=True)
    t = time.time()
    n = lab.E.precompute(progress=lambda d, n: print(f"  day {d}/{len(lab.P.days)}: {n} trades, {time.time() - t:.0f}s", flush=True))
    lab.save_trades()
    sig = lab.signals()
    P = lab.P
    rec = {"run_at": now(), "commit": git_head(), "prereg": prereg.check(REG), "segment": "B",
           "panel": {"pairs": len(P.pairs), "days": len(P.days), "first": str(P.days[0].date()), "last": str(P.days[-1].date()),
                     "first_day_15_eligible": str(P.days[P.first_trade_day()].date()),
                     "eligible_coin_days": int(P.elig.sum()), "median_eligible": float(np.median(P.n_elig[P.n_elig > 0])),
                     "mondays": len(lab.W.mondays), "first_monday": str(P.days[lab.W.mondays[0]].date()),
                     "last_monday": str(P.days[lab.W.mondays[-1]].date()),
                     "b1_weeks": lab.week_range("B1")[1], "b2_weeks": lab.week_range("B2")[1] - lab.week_range("B2")[0]},
           "trades_simulated": n, "trades_filled": int(sum(v["filled"] for v in lab.E.cache.values())),
           "h001r_signals_B": len(sig), "n1_event_rate": lab.n1_rate(),
           "idio_sigma_weekly": lab.idio_sigma(), "setup_s": round(lab.setup_s, 1),
           "precompute_s": round(time.time() - t, 1), "peak_mb": peak_mb()}
    os.makedirs(OUT, exist_ok=True)
    json.dump(rec, open(os.path.join(OUT, "run_setup.json"), "w"), indent=1)
    print(json.dumps(rec, indent=1))


def cmd_guards(a):
    """N5 (planted leak) and N6 (wrong availability) must be refused by the provenance check; the real score accepted."""
    lab = Lab()
    tests = [("N5", "score = next week's return (7-day return ending 7 days after the stamp)",
              PV.ret_feature(lab.close, lab.cavail, 7, lead=7)),
             ("N6a", "30-day dollar volume from bars dated after the stamp (stamp d, bars d+1..d+30)",
              PV.sum_feature(lab.dv, lab.dvavail, 30, lead=30)),
             ("N6b", "registry field dated before it was written (H-012 score, written 14 days after its date)",
              PV.Feature(lab.ret21.values, lab.ret21.available_at + 14 * DAY, "registry field written 14 d late")),
             ("real", "H-012's own 21-day return (must be accepted)", lab.ret21)]
    res = []
    for tag, desc, f in tests:
        try:
            lab.W.run(f, seeds=range(2), scenarios=("base",), weeks=(0, 4))
            got, refused = "accepted (4 weeks run)", False
        except PV.LookAheadError as e:
            got, refused = f"refused: {e}", True
        res.append({"test": tag, "what": desc, "refused": refused, "message": got[:400]})
        print(tag, "->", got[:200], flush=True)
    # event engine: the same guard sits in front of an event rule's inputs
    rec = {"run_at": now(), "commit": git_head(), "tests": res,
           "N5_refused": res[0]["refused"], "N6_refused": res[1]["refused"] and res[2]["refused"],
           "real_score_accepted": not res[3]["refused"]}
    rec["pass"] = rec["N5_refused"] and rec["N6_refused"] and rec["real_score_accepted"]
    os.makedirs(OUT, exist_ok=True)
    json.dump(rec, open(os.path.join(OUT, "guards.json"), "w"), indent=1)


def cmd_nulls(a):
    lab = Lab()
    q = lab.n1_rate()
    sig = lab.signals()
    for null in (a.only.split(",") if a.only else NULLS):
        name = f"nulls_{null}.csv"
        fin = done(name)
        t0 = time.time()
        for i in range(a.n):
            rid = f"{null}:{i}"
            if rid in fin:
                continue
            seed = SEED_BASE[null] + i
            row = {"id": rid, "null": null, "sim": i, "seed": seed}
            if null == "N1-weekly":
                r = lab.weekly_test(lab.random_scores(seed))
            elif null == "N2-weekly":
                f, s, weeks = lab.n2_feature(seed)
                row.update({"shift_days": s})
                if weeks is None:
                    append(name, clean({**row, "covered": False, "covered_weeks": 0, "validity_spearman": np.nan,
                                        **result_row({"p": np.nan, "est": np.nan, "lo": np.nan, "hi": np.nan, "n": 0,
                                                      "pass_rest": False}, "weekly")}))
                    continue
                r = lab.weekly_test(f, weeks=weeks, controls_need_score=True)
                row.update({"covered": True, "covered_weeks": weeks[1] - weeks[0],
                            "validity_spearman": lab.n2_validity(f, r["mondays"])})
            elif null == "N4-weekly":
                r = lab.weekly_test(lab.ret21, replace_coin=lab.swap(seed))
            elif null == "N1-event":
                r = lab.event_test(lab.n1_events(seed, q))
            elif null == "N4-event":
                r = lab.event_test(sig, replace_coin=lab.swap(seed))
            if null != "N2-weekly":
                row.update({"covered": True, "covered_weeks": "", "validity_spearman": ""})
            row.update(result_row(r, "event" if null.endswith("event") else "weekly"))
            append(name, clean(row))
            if i % 25 == 0:
                print(f"{rid} p={r['p']:.3f} est={r['est']:.4f} {time.time() - t0:.0f}s", flush=True)


def holm_pass(ps, rest):
    """F1 decision for one family: Holm step-down at alpha 0.05 over the arms' p-values, plus every pass condition."""
    order = np.argsort(ps, kind="stable")
    rej = np.zeros(len(ps), bool)
    for r, i in enumerate(order):
        if ps[i] <= 0.05 / (len(ps) - r):
            rej[i] = True
        else:
            break
    return rej, rej & np.asarray(rest, bool)


def cmd_family(a):
    lab = Lab()
    q = lab.n1_rate()
    name = "n7_family.csv" if not a.lo else f"n7_family_p{a.lo}.csv"     # partitions write their own file
    fin = done(name)
    t0 = time.time()
    for rep in range(a.lo or 0, a.hi if a.hi is not None else a.n):
        rid = f"family:{rep}"
        if rid in fin:
            continue
        ps, rest, kinds, gens = [], [], [], []
        n2_replaced = 0
        for m in range(6):
            seed = SEED_BASE["family"] + 10 * rep + m
            if m < 3:
                gen = "N2" if m == 1 else "N1"
                if gen == "N2":
                    f, s, weeks = lab.n2_feature(seed)
                    if weeks is None:
                        gen, n2_replaced = "N1 (N2 uncovered)", 1
                        r = lab.weekly_test(lab.random_scores(seed), sens=False)
                    else:
                        r = lab.weekly_test(f, weeks=weeks, sens=False, controls_need_score=True)
                else:
                    r = lab.weekly_test(lab.random_scores(seed), sens=False)
                kinds.append("weekly")
            else:
                gen = "N1"
                r = lab.event_test(lab.n1_events(seed, q), sens=False)
                kinds.append("event")
            ps.append(r["p"] if not np.isnan(r["p"]) else 1.0); rest.append(r["pass_rest"]); gens.append(gen)
        rej, ok = holm_pass(np.array(ps), rest)
        append(name, clean({"id": rid, "rep": rep, "seeds": f"{SEED_BASE['family'] + 10 * rep}+0..5",
                                       "arms": gens, "p": ps, "pass_rest": rest, "holm_reject": rej.tolist(),
                                       "pass": ok.tolist(), "any_holm": bool(rej.any()), "any_pass": bool(ok.any()),
                                       "any_p05": bool((np.array(ps) <= 0.05).any()), "n2_replaced": n2_replaced}))
        if rep % 25 == 0:
            print(f"{rid} min p={min(ps):.3f} {time.time() - t0:.0f}s", flush=True)


def cmd_search(a):
    lab = Lab()
    name = "n7_search.csv" if not a.lo else f"n7_search_p{a.lo}.csv"
    fin = done(name)
    b1, b2 = lab.week_range("B1"), lab.week_range("B2")
    t0 = time.time()
    for rep in range(a.lo or 0, a.hi if a.hi is not None else a.n):
        rid = f"search:{rep}"
        if rid in fin:
            continue
        best, n2_used, n2_replaced = None, 0, 0
        for c in range(50):
            seed = SEED_BASE["search"] + 100 * rep + c
            f = None
            if c % 2 == 1:
                f2, s, weeks = lab.n2_feature(seed, part="B1")
                if weeks is not None:
                    f, n2_used = f2, n2_used + 1
                else:
                    n2_replaced += 1
            if f is None:
                f, weeks = lab.random_scores(seed), b1
            r = lab.weekly_test(f, weeks=weeks, sens=False, controls_need_score=True)   # no effect on N1 (every coin scored)
            key = (r["p"], -r["est"])
            if best is None or key < best[0]:
                best = (key, c, seed, f, r)
        _, c, seed, f, rb1 = best
        r2 = lab.weekly_test(f, weeks=b2, sens=False, controls_need_score=True)
        append(name, clean({"id": rid, "rep": rep, "best_candidate": c, "best_seed": seed,
                                       "best_kind": f.name.split(" ")[0], "n2_used": n2_used, "n2_replaced": n2_replaced,
                                       "b1_p": rb1["p"], "b1_est": rb1["est"], "b2_p": r2["p"], "b2_est": r2["est"],
                                       "b2_pass_rest": r2["pass_rest"],
                                       "pass_05": r2["p"] <= 0.05 and r2["pass_rest"],
                                       "pass_holm1": r2["p"] <= HOLM[0] and r2["pass_rest"],
                                       "b2_p05": r2["p"] <= 0.05}))
        print(f"{rid} B1 p={rb1['p']:.3f} -> B2 p={r2['p']:.3f} {time.time() - t0:.0f}s", flush=True)


def cmd_power(a):
    lab = Lab()
    q = lab.n1_rate()
    sigma, ncoins = lab.idio_sigma()
    fin = done("power.csv")
    for engine, mus in POWER_MU.items():
        for li, mu in enumerate(mus):
            for i in range(a.n):
                rid = f"power:{engine}:{mu}:{i}"
                if rid in fin:
                    continue
                seed = SEED_BASE["power"] + 100_000 * (li + (3 if engine == "event" else 0)) + i
                if engine == "weekly":
                    def planted(k, j, seed=seed):
                        return float(np.random.default_rng([seed, k, j]).normal(mu, sigma))
                    r = lab.weekly_test(lab.random_scores(seed), planted=planted, sens=False)
                else:
                    def planted(e, seed=seed):
                        return float(np.random.default_rng([seed, e]).normal(mu, sigma))
                    r = lab.event_test(lab.n1_events(seed, q), planted=planted, sens=False)
                append("power.csv", clean({"id": rid, "engine": engine, "mu": mu, "sigma": sigma, "sigma_coins": ncoins,
                                           "sim": i, "seed": seed, **result_row(r, "both"),
                                           "detect_holm1": r["p"] <= HOLM[0], "detect_05": r["p"] <= 0.05,
                                           "pass_holm1": r["p"] <= HOLM[0] and r["pass_rest"]}))
                if i % 25 == 0:
                    print(f"{rid} p={r['p']:.4f} est={r['est']:.4f}", flush=True)


def cmd_probes(a):
    lab = Lab()
    P = lab.P
    idx = lab.close.index
    bases = {p: P.base[p] for p in P.pairs}
    alpha = {p: r for r, p in enumerate(sorted(P.pairs, key=lambda x: bases[x]))}
    probes = {"ticker alphabetical rank": ({p: float(alpha[p]) for p in P.pairs}, None),
              "ticker length": ({p: float(len(bases[p])) for p in P.pairs}, None),
              "listing day of week (first Kraken bar)": ({p: float(pd.Timestamp(lab.first_bar[p], unit="s").weekday())
                                                          for p in P.pairs}, "first_bar"),
              "first byte of sha256(ticker)": ({p: float(hashlib.sha256(bases[p].encode()).digest()[0]) for p in P.pairs}, None)}
    ages, bands = {}, {}
    for i in lab.W.mondays:
        for j in np.flatnonzero(P.elig[i]):
            p = P.pairs[j]
            ages.setdefault(i, {})[p] = (P.day_ts[i] - lab.first_bar[p]) / DAY
            bands.setdefault(i, {})[p] = {"L1": 1, "L2": 2, "L3": 3}.get(P.band[i, j], np.nan)
    ever = [P.pairs[j] for j in np.flatnonzero(P.elig.any(0))]
    top_sectors = pd.Series([s for p in ever for s in lab.sectors[p]]).value_counts().head(10).index.tolist()
    fin = done("probes.csv", key="probe")
    for name, (vals, avail) in probes.items():
        if name in fin:
            continue
        at = np.array([lab.first_bar[p] + DAY if avail else 0 for p in P.pairs], float)
        known = at[None, :] <= (P.day_ts + DAY)[:, None]                 # a listing weekday exists only once listed
        v = pd.DataFrame(np.where(known, np.tile([vals[p] for p in P.pairs], (len(idx), 1)), np.nan), index=idx, columns=P.pairs)
        f = PV.Feature(v, pd.DataFrame(np.tile(at, (len(idx), 1)), index=idx, columns=P.pairs), name)
        r = lab.weekly_test(f)
        def sp(d):
            rs = []
            for i, m in d.items():
                x = pd.DataFrame({"a": [vals[p] for p in m], "b": list(m.values())}).dropna()
                if len(x) >= 10 and x["a"].nunique() > 1 and x["b"].nunique() > 1:
                    rs.append(x.rank().corr().iloc[0, 1])
            return float(np.mean(rs)) if rs else float("nan")
        sec = {}
        for s in top_sectors:
            x = pd.DataFrame({"a": [vals[p] for p in ever], "b": [float(s in lab.sectors[p]) for p in ever]})
            sec[s] = float(x.corr().iloc[0, 1]) if x["b"].std() > 0 else float("nan")
        worst = max(sec, key=lambda s: abs(sec[s]) if not np.isnan(sec[s]) else -1)
        append("probes.csv", clean({"probe": name, **result_row(r, "weekly"), "corr_age_spearman": sp(ages),
                                    "corr_band_spearman": sp(bands), "corr_sector_max_abs": sec[worst],
                                    "corr_sector_which": worst}))
        print(name, round(r["p"], 4), flush=True)


def cmd_r14b(a):
    """R-14b known-answer check: random signals (N1 events) graded with the R-14b groups; the excess must be ~ 0 and
    p <= 0.05 should occur about 5% of the time. Also reports relaxation levels, thin pools, replacement, missed fills."""
    lab = Lab()
    P, q = lab.P, lab.n1_rate()
    fin = done("r14b.csv")
    for i in range(a.n):
        rid = f"r14b:{i}"
        if rid in fin:
            continue
        seed = SEED_BASE["r14b"] + i
        sigs = lab.n1_events(seed, q)
        out = lab.E.run(sigs, seeds=())
        by_day = {}
        for j, d in sigs:
            by_day.setdefault(d + 1, set()).add(P.pairs[j])
        g_exc, g_month, flags = {}, {}, {"levels": {}, "thin": {}, "replacement": {}, "control_missed": 0, "draws": 0}
        for e in out["events"]:
            t, pair = e["t"], P.pairs[e["j"]]
            date = P.days[t].strftime("%Y-%m-%d")
            dr = controls.r14b_draw(lab.table(t), pair, f"{pair}|{date}", "research", lab.sectors, by_day.get(t, set()) - {pair})
            for g, x in dr.items():
                flags["levels"].setdefault(g, {}).setdefault(x["level"], 0)
                flags["levels"][g][x["level"]] += 1
                flags["thin"][g] = flags["thin"].get(g, 0) + x["thin_control"]
                flags["replacement"][g] = flags["replacement"].get(g, 0) + x["replacement"]
                rs = []
                for c in x["draws"]:
                    if c is None:
                        continue
                    tr = lab.E.trade(P.pos[c], t)
                    flags["draws"] += 1
                    if tr["filled"]:
                        rs.append(tr["ret_base"])
                    else:
                        flags["control_missed"] += 1
                if rs:
                    g_exc.setdefault(g, []).append(e["ret_base"] - np.mean(rs))
                    g_month.setdefault(g, []).append(e["month"])
        row = {"id": rid, "sim": i, "seed": seed, "events": len(out["events"]), "signal_missed": out["missed"],
               "flags": flags}
        for g in ("same-sector", "cross-sector", "sector-unaware"):
            if g in g_exc and len(g_exc[g]) >= 3:
                est, lo, hi, p = stats.block_bootstrap_p(g_exc[g], g_month[g], n=NBOOT, block=SENS_BLOCK["event"], seed=0)
                row.update({f"{g}_n": len(g_exc[g]), f"{g}_est": est, f"{g}_lo": lo, f"{g}_hi": hi, f"{g}_p": p})
            else:
                row.update({f"{g}_n": len(g_exc.get(g, [])), f"{g}_est": np.nan, f"{g}_lo": np.nan, f"{g}_hi": np.nan,
                            f"{g}_p": np.nan})
        append("r14b.csv", clean(row))
        if i % 25 == 0:
            print(rid, {g: row.get(f"{g}_p") for g in ("same-sector", "cross-sector", "sector-unaware")}, flush=True)


# ---------------------------------------------------------------------------------------------- report
def clopper_pearson(k, n, ci=0.95):
    """Exact binomial interval by bisection on the binomial tails (no scipy)."""
    if n == 0:
        return float("nan"), float("nan")
    a = (1 - ci) / 2

    def cdf(x, p):                                           # P(X <= x)
        if p <= 0:
            return 1.0
        if p >= 1:
            return 0.0 if x < n else 1.0
        return sum(math.exp(math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1) + i * math.log(p)
                            + (n - i) * math.log1p(-p)) for i in range(0, x + 1))

    def solve(f):
        lo, hi = 0.0, 1.0
        for _ in range(60):
            mid = (lo + hi) / 2
            if f(mid):
                hi = mid
            else:
                lo = mid
        return (lo + hi) / 2
    lower = 0.0 if k == 0 else solve(lambda p: 1 - cdf(k - 1, p) >= a)     # smallest p with P(X >= k) >= a
    upper = 1.0 if k == n else solve(lambda p: cdf(k, p) <= a)              # smallest p with P(X <= k) <= a
    return lower, upper


def rate(flags):
    k, n = int(sum(flags)), len(flags)
    lo, hi = clopper_pearson(k, n)
    return k, n, (k / n if n else float("nan")), lo, hi


def fmt_rate(flags):
    k, n, r, lo, hi = rate(flags)
    return f"{k}/{n} = {r:.3f} (95% CI {lo:.3f}-{hi:.3f})" if n else "none"


def hist(ps):
    h, _ = np.histogram(ps, bins=10, range=(0, 1))
    return " ".join(str(int(x)) for x in h)


def cmd_report(a):
    tf = lambda x: str(x) == "True"
    fl = lambda x: float(x) if x not in ("", None) else float("nan")
    lines = []
    setup = json.load(open(os.path.join(OUT, "run_setup.json"))) if os.path.exists(os.path.join(OUT, "run_setup.json")) else {}
    guards = json.load(open(os.path.join(OUT, "guards.json"))) if os.path.exists(os.path.join(OUT, "guards.json")) else {}
    screens = {}
    rows_all = []
    for null in NULLS:
        rows = read(f"nulls_{null}.csv")
        rows_all += rows
        cov = [r for r in rows if tf(r["covered"])]
        ps = [fl(r["p"]) for r in cov]
        p05 = [p <= 0.05 for p in ps]
        passall = [(fl(r["p"]) <= 0.05 and tf(r["pass_rest"])) if null.endswith("weekly") else
                   (tf(r["c1_ci"]) and tf(r["pass_rest"])) for r in cov]
        k, n, rr, lo, hi = rate(p05)
        screens[null] = {"sims": len(rows), "covered": len(cov), "rate_p05": rr, "ci": (lo, hi), "pass_rate": rate(passall)[2],
                         "screen_ok": n >= 200 and rr <= 0.08}
        lines.append((null, len(rows), len(cov), fmt_rate(p05), fmt_rate(passall),
                      fmt_rate([fl(r["p_sens"]) <= 0.05 for r in cov if r["p_sens"] != ""]),
                      hist(ps), np.nanmean([fl(r["validity_spearman"]) for r in cov]) if null == "N2-weekly" else ""))
    fam = [r for f in sorted(os.listdir(OUT)) if f.startswith("n7_family") and f.endswith(".csv") for r in read(f)]
    sea = [r for f in sorted(os.listdir(OUT)) if f.startswith("n7_search") and f.endswith(".csv") for r in read(f)]
    assert len({r["id"] for r in fam}) == len(fam) and len({r["id"] for r in sea}) == len(sea), "duplicate replicate rows"
    pw = read("power.csv")
    pr = read("probes.csv")
    rk = read("r14b.csv")
    fam_rate = rate([tf(r["any_pass"]) for r in fam])
    out = [f"# M-001b false-discovery lab, segment B: results ({now()[:10]})", "",
           f"Code commit at setup: `{setup.get('commit', '?')}`. Registration check: {setup.get('prereg', {})}.", ""]
    out += ["## Screens", "| Screen | Result | Pass? |", "|---|---|---|"]
    for null in ("N1-weekly", "N2-weekly", "N4-weekly", "N1-event", "N4-event"):
        s = screens[null]
        out.append(f"| {null} per-test rate (p <= 0.05) | {s['rate_p05']:.3f} (95% CI {s['ci'][0]:.3f}-{s['ci'][1]:.3f}), "
                   f"{s['covered']} sims | {'yes' if s['screen_ok'] else 'NO'} |")
    out.append(f"| N7 family rate | {fam_rate[2]:.3f} (95% CI {fam_rate[3]:.3f}-{fam_rate[4]:.3f}), {fam_rate[1]} replicates | "
               f"{'yes' if fam_rate[1] >= 200 and fam_rate[2] <= 0.08 else 'NO'} |")
    out.append(f"| N5 refused | {guards.get('N5_refused')} | {'yes' if guards.get('N5_refused') else 'NO'} |")
    out.append(f"| N6 refused | {guards.get('N6_refused')} | {'yes' if guards.get('N6_refused') else 'NO'} |")
    out += ["", "## Nulls", "| Null | Sims | Covered | p <= 0.05 | Passes every condition | Sensitivity block p <= 0.05 | "
            "p histogram (10 bins) | N2 validity (mean Spearman) |", "|---|---|---|---|---|---|---|---|"]
    for ln in lines:
        out.append("| " + " | ".join(str(x) if not isinstance(x, float) else f"{x:.3f}" for x in ln) + " |")
    out += ["", "## N7", f"- Family stage: any arm passes Holm + every condition: {fmt_rate([tf(r['any_pass']) for r in fam])}; "
            f"any Holm rejection: {fmt_rate([tf(r['any_holm']) for r in fam])}; any raw p <= 0.05: "
            f"{fmt_rate([tf(r['any_p05']) for r in fam])}; N2 arms replaced by N1: {sum(int(r['n2_replaced']) for r in fam)}.",
            f"- Search-then-confirm: B2 pass at 0.05: {fmt_rate([tf(r['pass_05']) for r in sea])}; at 0.0083: "
            f"{fmt_rate([tf(r['pass_holm1']) for r in sea])}; B2 p <= 0.05 alone: {fmt_rate([tf(r['b2_p05']) for r in sea])}; "
            f"winners' median B1 p: {np.median([fl(r['b1_p']) for r in sea]) if sea else float('nan'):.4f}.", ""]
    out += ["## Power (planted effects)", "| Engine | mu | sims | p <= 0.0083 | p <= 0.05 | Passes everything at 0.0083 | mean estimate |",
            "|---|---|---|---|---|---|---|"]
    for engine, mus in POWER_MU.items():
        for mu in mus:
            rs = [r for r in pw if r["engine"] == engine and abs(fl(r["mu"]) - mu) < 1e-12]
            if rs:
                out.append(f"| {engine} | {mu:+.3f} | {len(rs)} | {fmt_rate([tf(r['detect_holm1']) for r in rs])} | "
                           f"{fmt_rate([tf(r['detect_05']) for r in rs])} | {fmt_rate([tf(r['pass_holm1']) for r in rs])} | "
                           f"{np.mean([fl(r['est']) for r in rs]):.4f} |")
    if pw:
        out.append(f"\nsigma (median weekly idiosyncratic volatility) = {fl(pw[0]['sigma']):.4f} over {pw[0]['sigma_coins']} coins.")
    out += ["", "## Adversarial probes (excluded from the rate)", "| Probe | p | estimate | passes every condition | "
            "corr age | corr band | max |corr| sector |", "|---|---|---|---|---|---|---|"]
    for r in pr:
        out.append(f"| {r['probe']} | {fl(r['p']):.4f} | {fl(r['est']):.4f} | {tf(r['pass_rest']) and fl(r['p']) <= 0.05} | "
                   f"{fl(r['corr_age_spearman']):.3f} | {fl(r['corr_band_spearman']):.3f} | {fl(r['corr_sector_max_abs']):.3f} "
                   f"({r['corr_sector_which']}) |")
    out += ["", "## R-14b known-answer check (random signals)"]
    for g in ("same-sector", "cross-sector", "sector-unaware"):
        ps = [fl(r[f"{g}_p"]) for r in rk if r.get(f"{g}_p", "") != ""]
        ests = [fl(r[f"{g}_est"]) for r in rk if r.get(f"{g}_est", "") != ""]
        if ps:
            out.append(f"- {g}: p <= 0.05 in {fmt_rate([p <= 0.05 for p in ps])}; mean excess {np.mean(ests):+.4f}.")
    open(os.path.join(OUT, "summary_tables.md"), "w", encoding="utf-8").write("\n".join(out) + "\n")
    # merged nulls.csv as the registration names it
    if rows_all:
        keys = list(dict.fromkeys(k for r in rows_all for k in r))
        with open(os.path.join(OUT, "nulls.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys, lineterminator="\n"); w.writeheader(); w.writerows(rows_all)
    # merged n7.csv as the registration names it (family and search stages, one column says which)
    n7 = [{"stage": "family", **r} for r in fam] + [{"stage": "search", **r} for r in sea]
    if n7:
        keys = list(dict.fromkeys(k for r in n7 for k in r))
        with open(os.path.join(OUT, "n7.csv"), "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=keys, lineterminator="\n"); w.writeheader(); w.writerows(n7)
    json.dump(screens, open(os.path.join(OUT, "screens.json"), "w"), indent=1, default=str)
    print("\n".join(out))


def code_hashes():
    fs = ["research/m001b_false_discovery.py"] + [f"research/lib/{m}.py" for m in
          ("controls", "costs", "data", "events", "exits", "panel", "provenance", "segments", "stats", "symbols", "universe", "weekly")] + ["autopilot.py"]
    return {f: hashlib.sha256(open(os.path.join(ROOT, f), "rb").read()).hexdigest() for f in fs}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["precompute", "guards", "nulls", "family", "search", "power", "probes", "r14b", "report"])
    ap.add_argument("--n", type=int, default=None)
    ap.add_argument("--only", default=None)
    ap.add_argument("--lo", type=int, default=None, help="family/search: first replicate of this partition")
    ap.add_argument("--hi", type=int, default=None, help="family/search: one past the last replicate")
    a = ap.parse_args()
    if a.n is None:
        a.n = {"nulls": 1000, "family": 1000, "search": 200, "power": 200, "r14b": 200}.get(a.cmd, 0)
    if a.cmd != "report":                                  # which code produced which rows
        append("code_runs.csv", {"cmd": a.cmd, "only": (a.only or "") + (f" replicates {a.lo}-{a.hi}" if a.lo is not None else ""), "n": a.n, "started": now(), "git_head": git_head(),
                                 "code_sha256": json.dumps(code_hashes())})
    {"precompute": cmd_precompute, "guards": cmd_guards, "nulls": cmd_nulls, "family": cmd_family, "search": cmd_search,
     "power": cmd_power, "probes": cmd_probes, "r14b": cmd_r14b, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    main()
