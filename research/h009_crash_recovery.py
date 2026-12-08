"""H-009: what happens after BTC falls 30% from its 90-day closing high. Spec: research/hypotheses/H-009_crash_recovery.md
(registered, sha256 checked by lib/prereg before anything runs).

  python research/h009_crash_recovery.py                    in-sample (T0 < 2024)
  python research/h009_crash_recovery.py --unlock-holdout   holdout (T0 >= 2024) +
      the open/censored current episode; refuses unless the in-sample result is committed.

Interpretations of the spec (written here before the first run):
  - Day 0 is the day after T0; buys fill at a day's open; the value at day h is marked at the close of day 0 + h.
  - Value = the whole intended amount: cash (0%) + coins at their liquidation value (sell_proceeds: taker + slippage).
    Max drawdown is taken on that value from day 0 to day 180 (Wait: from its fill day).
  - Fill facts (-40%, -50% of H0) and BTC's further fall are measured over T0 .. day 180.
  - Basket coins: a coin with no bar on a buy day buys at its next bar's open; closes are carried forward for marking.
    A coin whose data stops > 7 days before the archive end is delisted: sold at its last close - taker - 2% (base);
    stress = 50% of its last close. Basket results need archive data, so basket horizons past 2026-09-30 are N/A.
  - Controls: 1,000 dates drawn with replacement from the pool, seeded per episode; the pool for an asset also requires
    that asset's data for the 180 days after the date (so a control and its strategy see the same kind of window).
  - Q1 and Q2 are answered per asset (BTC first); costs are the 'base' scenario.
  - Arming: the trigger state machine runs over all of BTC's daily history (from its first defined 90-day high) and
    only triggers dated 2018-01-01 or later count, so a crash already under way on Jan 1, 2018 is not a new trigger.
    (Added after the first run, which started armed on 2018-01-01 and so made Jan 1, 2018 a trigger.)
  - Wait's 'price paid vs day-0 price' = the asset's open on Wait's fill day / its day-0 open - 1."""
import argparse, csv, hashlib, json, math, os, random, subprocess, sys, datetime as dt
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from lib import costs, data, prereg, symbols, universe  # noqa: E402

HYP = os.path.join(HERE, "hypotheses", "H-009_crash_recovery.md")
REST = os.path.join(ROOT, "data", "research", "rest_ohlc_2026-12-06")
OUT_MD = os.path.join(HERE, "results", "2026-12-06-H009-crash-recovery.md")
OUT_HOLD = os.path.join(HERE, "results", "2026-12-06-H009-holdout.md")
OUT_FIRST = os.path.join(HERE, "results", "2026-12-07-H009-9-episode-addendum.md")
OUT_DIR = os.path.join(HERE, "results", "2026-12-06-H009")
DATA_END = "2026-12-05"                      # last complete REST day (Dec 6 still in progress at download)
ARCHIVE_END = "2026-09-30"
START, SPLIT = "2018-01-01", "2024-01-01"
HORIZONS = (7, 30, 90, 180)
H = 180
N_CONTROLS, N_PERM = 1000, 10_000
DAY = 86400
MAJORS = {"BTC": "XBTUSD", "ETH": "ETHUSD", "SOL": "SOLUSD"}
ASSETS = ("BTC", "ETH", "SOL", "BASKET")
STRATS = ("Lump", "Staged", "Wait")
Z90 = 1.6448536269514722


def dnum(s):
    return int(pd.Timestamp(s, tz="UTC").timestamp()) // DAY


def dstr(d):
    return dt.datetime.fromtimestamp(d * DAY, dt.timezone.utc).strftime("%Y-%m-%d")


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ---------------------------------------------------------------- data
class Series:
    """One pair on the global day axis: opens (NaN where no bar), closes carried forward, first/last bar day."""
    def __init__(self, days, o, c, d0, n):
        self.O = np.full(n, np.nan); self.C = np.full(n, np.nan)
        idx = np.asarray(days) - d0
        ok = (idx >= 0) & (idx < n)
        self.O[idx[ok]] = np.asarray(o)[ok]; self.C[idx[ok]] = np.asarray(c)[ok]
        self.has = ~np.isnan(self.O)
        self.first = int(idx[ok].min()); self.last = int(idx[ok].max())
        self.Cf = pd.Series(self.C).ffill().to_numpy()

    def next_open(self, i, upto):
        """Index of the first bar at or after i (<= upto), else None."""
        j = i
        while j <= min(upto, self.last):
            if self.has[j]:
                return j
            j += 1
        return None


def load_all():
    daily = data.load(1440)
    daily = daily[daily["ts"] < (dnum(ARCHIVE_END) + 1) * DAY]
    d0 = dnum("2013-10-01"); n = dnum(DATA_END) - d0 + 1
    series = {}
    for p, g in daily.groupby("pair"):
        series[p] = Series(g["ts"].to_numpy() // DAY, g["o"].to_numpy(), g["c"].to_numpy(), d0, n)
    rest_hashes = {}
    for base, p in MAJORS.items():                                  # extend the majors with REST bars after the archive
        f = os.path.join(REST, p + ".json")
        rest_hashes[p + ".json"] = sha(f)
        j = json.load(open(f))["result"]; k = [x for x in j if x != "last"][0]
        r = pd.DataFrame(j[k], columns="ts o h l c vwap v n".split()).astype({"ts": int, "o": float, "c": float})
        a = daily[daily["pair"] == p]
        m = a.merge(r, on="ts", suffixes=("_a", "_r"))
        dev = float((m["c_r"] / m["c_a"] - 1).abs().max())
        if len(m) < 30 or dev > 0.005:
            raise SystemExit(f"STOP: archive vs REST closes for {p} differ by {dev:.4%} (spec: stop and report)")
        ext = r[(r["ts"] > a["ts"].max()) & (r["ts"] <= dnum(DATA_END) * DAY)]
        g = pd.concat([a[["ts", "o", "c"]], ext[["ts", "o", "c"]]])
        series[p] = Series(g["ts"].to_numpy() // DAY, g["o"].to_numpy(), g["c"].to_numpy(), d0, n)
        rest_hashes[p + ":overlap"] = f"{len(m)} days, max |close diff| {dev:.6%}"
    btc = series["XBTUSD"]
    s, e = dnum("2017-06-01") - d0, dnum(DATA_END) - d0
    if not btc.has[s:e + 1].all():
        raise SystemExit("STOP: BTC has missing daily bars in the sample")
    u = universe.Universe(daily, symbols.Mapper(sorted(daily["pair"].unique())))
    return daily, series, u, d0, n, rest_hashes


# ---------------------------------------------------------------- episodes
def drawdown(btcC):
    hi = pd.Series(btcC).rolling(90, min_periods=90).max().to_numpy()
    return btcC / hi - 1, hi


def episodes(D, hi, d0, rearm="-15", lo=None, hi_day=None, first_run_rule=False):
    """T0 indices. rearm: '-15' (primary), '-10', or 'newhigh'. first_run_rule: the first run's scan, which started
    armed on the sample's first day (kept only to report that run beside the corrected one)."""
    out, armed, last = [], True, None
    for i in range(lo if first_run_rule else 0, hi_day + 1):                 # the state machine runs over all of BTC's history ...
        if np.isnan(D[i]):
            continue
        if not armed and i - last >= 30:
            if (rearm == "-15" and D[i] > -0.15) or (rearm == "-10" and D[i] > -0.10) or (rearm == "newhigh" and D[i] >= 0):
                armed = True
        if armed and D[i] <= -0.30:
            out.append({"t0": i, "H0": hi[i]}); armed, last = False, i
    return [e for e in out if e["t0"] >= lo]       # ... and only triggers from the sample start count


# ---------------------------------------------------------------- strategies
def schedules(btcC, t0, H0, end):
    i0 = t0 + 1
    def first(cond_from):
        for k in range(t0, min(i0 + H, end + 1)):
            if cond_from(k):
                return k
        return None
    k40 = first(lambda k: btcC[k] <= 0.60 * H0)
    k50 = first(lambda k: btcC[k] <= 0.50 * H0)
    kw = first(lambda k: k >= 20 and btcC[k] > btcC[k - 20:k].max())
    def buy(k):
        return None if k is None or k + 1 > i0 + H else k + 1
    return {"Lump": [(i0, 1.0)],
            "Staged": [(i0, 1 / 3)] + [(buy(k), 1 / 3) for k in (k40, k50) if buy(k) is not None],
            "Wait": [(buy(kw), 1.0)] if buy(kw) is not None else []}, {"k40": k40, "k50": k50, "kw": kw}


def path(sr, cls, buys, i0, end, delist_end):
    """Liquidation value of the whole amount at the close of day i0+k, k = 0..H, base and stress; None past `end`.
    delist_end: index of the coin's last bar if it is delisted, else None."""
    pend = sorted(buys); cash = cash_s = 1.0; units = 0.0; out_b, out_s, first_fill = [], [], None
    gone = False
    for k in range(H + 1):
        d = i0 + k
        if d > end:
            out_b.append(None); out_s.append(None); continue
        if not gone:
            while pend and pend[0][0] <= d:
                day, frac = pend[0]
                if d > sr.last or not sr.has[d]:
                    break                                              # no bar today: the buy waits for the next bar
                px = sr.O[d]
                units += frac / costs.buy_price(px, cls, "base"); cash -= frac; cash_s -= frac
                first_fill = k if first_fill is None else first_fill
                pend.pop(0)
            if delist_end is not None and d >= delist_end:
                last = sr.C[delist_end]
                cash += units * costs.sell_proceeds(last, cls, "base", "taker", 0.02)
                cash_s += units * last * 0.5
                units = 0.0; gone = True; pend = []
        mark = costs.sell_proceeds(sr.Cf[d], cls, "base") if units else 0.0
        out_b.append(cash + units * mark); out_s.append(cash_s + units * mark)
    return out_b, out_s, first_fill


def maxdd(vals, start):
    v = [x for x in vals[start or 0:] if x is not None]
    if not v:
        return None
    peak, worst = v[0], 0.0
    for x in v:
        peak = max(peak, x); worst = min(worst, x / peak - 1)
    return worst


# ---------------------------------------------------------------- assets
class Book:
    def __init__(self, series, u, d0, n):
        self.s, self.u, self.d0, self.n = series, u, d0, n
        self.arch_end = dnum(ARCHIVE_END) - d0
        self.data_end = n - 1
        self._basket = {}

    def end(self, asset):
        return self.arch_end if asset == "BASKET" else self.data_end

    def available(self, asset, t0):
        if asset in ("BTC", "ETH"):
            return True
        if asset == "SOL":
            return t0 >= self.s["SOLUSD"].first + 90
        return self.basket(t0) is not None

    def basket(self, t):
        if t in self._basket:
            return self._basket[t]
        res = None
        el = self.u.eligible(dstr(t + self.d0)) if t <= self.arch_end else []     # basket = archive only
        if len(el) >= 10:
            top = el.sort_values("med_dv30", ascending=False).head(20)
            res = [(p, costs.cost_class(self.u.mapper.split(p)[0] if hasattr(self.u, "mapper") else p, b))
                   for p, b in zip(top.index, top["band"])]
        self._basket[t] = res
        return res

    def delist_end(self, p):
        sr = self.s[p]
        return sr.last if sr.last < self.arch_end - 7 else None

    def strategy(self, asset, t0, buys, i0):
        """Paths (base, stress) of one strategy for one asset; basket = equal-weight average of its coins."""
        if asset != "BASKET":
            p = MAJORS[asset]
            cls = costs.cost_class(asset, None)
            b, s, ff = path(self.s[p], cls, buys, i0, self.end(asset), None)
            return b, s, ff, []
        coins = self.basket(t0)
        paths = [path(self.s[p], cls, buys, i0, self.arch_end, self.delist_end(p)) for p, cls in coins]
        avg = lambda idx: [None if any(pp[idx][k] is None for pp in paths) else sum(pp[idx][k] for pp in paths) / len(paths)
                           for k in range(H + 1)]
        ffs = [pp[2] for pp in paths if pp[2] is not None]
        return avg(0), avg(1), (min(ffs) if ffs else None), [p for p, _ in coins if self.delist_end(p) is not None
                                                             and self.delist_end(p) <= i0 + H]

    def lump_returns(self, asset, t):
        """Control: Lump at the open after date t. Returns {h: ret} (base) or None if not fully available."""
        i = t + 1
        if i + H > self.end(asset) or not self.available(asset, t):
            return None
        b, _, _, _ = self.strategy(asset, t, [(i, 1.0)], i)
        return {h: b[h] - 1 for h in HORIZONS}


# ---------------------------------------------------------------- inference
def wilson(k, n, z=Z90):
    if n == 0:
        return (None, None)
    p = k / n; den = 1 + z * z / n; c = (p + z * z / (2 * n)) / den; h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return (max(0.0, c - h), min(1.0, c + h))


def perm_share(strategy_vals, control_lists, seed):
    rng = np.random.default_rng(seed)
    obs = float(np.mean(strategy_vals))
    arrs = [np.asarray(c) for c in control_lists]
    draws = np.mean([a[rng.integers(0, len(a), N_PERM)] for a in arrs], axis=0)
    return float(np.mean(draws >= obs)), obs


def pct(x, nd=1):
    return "N/A" if x is None or (isinstance(x, float) and math.isnan(x)) else f"{x * 100:+.{nd}f}%"


# ---------------------------------------------------------------- run
def analyse(book, D, btcC, eps, d0):
    rows, ctrl_rows, ctrl_store = [], [], {}
    end = book.data_end
    for e in eps:
        t0, H0 = e["t0"], e["H0"]; i0 = t0 + 1
        sched, keys = schedules(btcC, t0, H0, end)
        e["censored"] = i0 + H > end
        w = btcC[t0:min(i0 + H, end) + 1]
        e.update(T0=dstr(t0 + d0), H0=H0, T0_close=btcC[t0], D_T0=D[t0],
                 k40=keys["k40"], k50=keys["k50"], kw=keys["kw"],
                 further_fall=float(w.min() / btcC[t0] - 1), days_to_bottom=int(np.argmin(w)))
        pools = {}
        for name, cond in (("calm", lambda t: D[t] > -0.30), ("any", lambda t: True)):
            pools[name] = [t for t in range(max(t0 - 365, 90), t0 + 366) if t + 1 + H <= end and not np.isnan(D[t]) and cond(t)]
        for asset in ASSETS:
            if not book.available(asset, t0):
                continue
            for st in STRATS:
                if not sched[st] and st == "Wait":
                    b = s = [1.0 if i0 + k <= book.end(asset) else None for k in range(H + 1)]; ff = None; dl = []
                else:
                    b, s, ff, dl = book.strategy(asset, t0, sched[st], i0)
                wp = None
                if st == "Wait" and sched["Wait"] and asset != "BASKET":
                    sr = book.s[MAJORS[asset]]; wp = float(sr.O[sched["Wait"][0][0]] / sr.O[i0] - 1)
                r = {"episode": e["T0"], "asset": asset, "strategy": st, "censored": e["censored"], "wait_price_vs_day0": wp,
                     "first_fill_day": ff, "maxdd_0_180": maxdd(b, ff if st == "Wait" else 0) if b[H] is not None else None,
                     "delisted_coins": ";".join(dl)}
                for h in HORIZONS:
                    r[f"ret{h}"] = None if b[h] is None else b[h] - 1
                    r[f"ret{h}_stress"] = None if s[h] is None else s[h] - 1
                rows.append(r)
                if asset == "BTC" and st == "Wait":
                    e["wait_px"] = wp
            if e["censored"]:
                continue
            for pool_name, pool in pools.items():
                seed = f"H-009|{e['T0']}|{asset}|{pool_name}"
                rng = random.Random(seed)
                cand = [t for t in pool if book.available(asset, t) and t + 1 + H <= book.end(asset)]
                draws = [rng.choice(cand) for _ in range(N_CONTROLS)] if cand else []
                res = {h: [] for h in HORIZONS}
                cache = {}
                for t in draws:
                    if t not in cache:
                        cache[t] = book.lump_returns(asset, t)
                    if cache[t] is not None:
                        for h in HORIZONS:
                            res[h].append(cache[t][h])
                ctrl_store[(e["T0"], asset, pool_name)] = res
                ctrl_rows.append({"episode": e["T0"], "asset": asset, "pool": pool_name, "seed": seed, "pool_days": len(cand),
                                  "draws": len(res[180]), **{f"mean{h}": (float(np.mean(res[h])) if res[h] else None) for h in HORIZONS}})
    return rows, ctrl_rows, ctrl_store


def answer(eps, rows, ctrl, label):
    """Q1-Q3 for the given (non-censored) episodes. Returns markdown lines and a dict of signs for the holdout check."""
    L, signs = [], {}
    names = [e["T0"] for e in eps if not e["censored"]]
    get = lambda a, st, ep, h: next((r[f"ret{h}"] for r in rows if r["asset"] == a and r["strategy"] == st and r["episode"] == ep), None)
    L.append(f"\n### Q1: is a -30% entry (Lump) better than a nearby ordinary day? ({label}, calm-day controls)")
    L.append("| Asset | Horizon | Episodes | Excess > 0 | Median excess | Mean strategy | Permutation share | Answer | Sensitivity: median excess vs any-day pool |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for a in ASSETS:
        for h in (180, 90):
            ex, sv, cl, ex_any = [], [], [], []
            for ep in names:
                v = get(a, "Lump", ep, h); c = ctrl.get((ep, a, "calm"), {}).get(h)
                if v is None or not c:
                    continue
                ex.append(v - float(np.mean(c))); sv.append(v); cl.append(c)
                c2 = ctrl.get((ep, a, "any"), {}).get(h)
                if c2:
                    ex_any.append(v - float(np.mean(c2)))
            if not ex:
                continue
            k = sum(x > 0 for x in ex); med = float(np.median(ex))
            p, obs = perm_share(sv, cl, seed=9009 + h)
            yes = k / len(ex) >= 0.70 and med > 0 and p <= 0.10
            ans = ("**Yes**" if yes else "not shown") + ("" if h == 180 else " (secondary)")
            signs[("Q1", a, h)] = med > 0
            L.append(f"| {a} | {h}d | {len(ex)} | {k} of {len(ex)} | {pct(med)} | {pct(obs)} | {p:.3f} | {ans} | "
                     f"{pct(float(np.median(ex_any))) if ex_any else 'N/A'} |")
    L.append(f"\n### Q2: Staged vs Lump vs Wait, 180-day return and max drawdown ({label})")
    L.append("| Asset | Comparison | Episodes | A higher return | Median A / B | Return verdict | A shallower drawdown | Median DD A / B | Drawdown verdict |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for a in ASSETS:
        for A, B in (("Staged", "Lump"), ("Wait", "Lump"), ("Wait", "Staged")):
            ra, rb, da, db = [], [], [], []
            for ep in names:
                x, y = get(a, A, ep, 180), get(a, B, ep, 180)
                if x is None or y is None:
                    continue
                ra.append(x); rb.append(y)
                gx = next(r["maxdd_0_180"] for r in rows if r["asset"] == a and r["strategy"] == A and r["episode"] == ep)
                gy = next(r["maxdd_0_180"] for r in rows if r["asset"] == a and r["strategy"] == B and r["episode"] == ep)
                da.append(gx if gx is not None else 0.0); db.append(gy if gy is not None else 0.0)
            if not ra:
                continue
            n = len(ra); k = sum(x > y for x, y in zip(ra, rb)); kd = sum(x > y for x, y in zip(da, db))
            v = (f"{A} beats {B}" if k / n >= 0.70 and np.median(ra) > np.median(rb) else
                 f"{B} beats {A}" if (n - k) / n >= 0.70 and np.median(rb) > np.median(ra) else "no difference shown")
            vd = (f"{A} shallower" if kd / n >= 0.70 and np.median(da) > np.median(db) else
                  f"{B} shallower" if (n - kd) / n >= 0.70 and np.median(db) > np.median(da) else "no difference shown")
            signs[("Q2", a, A, B)] = np.median(ra) > np.median(rb)
            L.append(f"| {a} | {A} vs {B} | {n} | {k} of {n} | {pct(float(np.median(ra)))} / {pct(float(np.median(rb)))} | {v} | "
                     f"{kd} of {n} | {pct(float(np.median(da)))} / {pct(float(np.median(db)))} | {vd} |")
    L.append(f"\n### Q3: after -30%, did BTC go on to -40% / -50% of H0 within 180 days? ({label})")
    n = len(names)
    for lvl, key in (("-40% (0.60 x H0)", "k40"), ("-50% (0.50 x H0)", "k50")):
        k = sum(1 for e in eps if not e["censored"] and e[key] is not None)
        lo, hi = wilson(k, n)
        L.append(f"- {lvl}: **{k} of {n}** episodes" + (f" (Wilson 90% interval {lo:.0%}-{hi:.0%})" if n else ""))
    return L, signs


def write_csv(path_, rows):
    if not rows:
        return
    with open(path_, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0])); w.writeheader(); w.writerows(rows)


def episode_table(eps, d0):
    L = ["| T0 | H0 (90-day closing high) | T0 close | -40% hit (day) | -50% hit (day) | Wait entry (day) | Wait price vs day 0 (BTC) | Further fall to bottom | Days to bottom | Status |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for e in eps:
        day = lambda k: "no" if k is None else f"yes ({k - e['t0']})"
        L.append(f"| {e['T0']} | {e['H0']:,.0f} | {e['T0_close']:,.0f} | {day(e['k40'])} | {day(e['k50'])} | "
                 f"{'none' if e['kw'] is None else e['kw'] + 1 - (e['t0'] + 1)} | {pct(e.get('wait_px'))} | {pct(e['further_fall'])} | {e['days_to_bottom']} | "
                 f"{'open/censored' if e['censored'] else 'complete'} |")
    return L


def returns_table(rows, eps):
    L = ["| T0 | Asset | Strategy | 7d | 30d | 90d | 180d | 180d stress | Max DD 0-180 | Delisted basket coins |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for e in eps:
        for r in rows:
            if r["episode"] == e["T0"]:
                L.append(f"| {r['episode']} | {r['asset']} | {r['strategy']} | {pct(r['ret7'])} | {pct(r['ret30'])} | {pct(r['ret90'])} | "
                         f"{pct(r['ret180'])} | {pct(r['ret180_stress']) if r['asset'] == 'BASKET' else ''} | {pct(r['maxdd_0_180'])} | "
                         f"{r['delisted_coins']} |")
    return L


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--unlock-holdout", action="store_true")
    ap.add_argument("--first-run-rule", action="store_true", help="in-sample with the first run's arming (addendum only)")
    a = ap.parse_args(argv)
    reg = prereg.check(HYP, root=ROOT)                                  # refuses a changed / unregistered hypothesis
    unlock = prereg.unlock_holdout(OUT_MD, root=ROOT) if a.unlock_holdout else None
    daily, series, u, d0, n, rest_hashes = load_all()
    u.mapper = symbols.Mapper(sorted(daily["pair"].unique()))
    book = Book(series, u, d0, n)
    btcC = series["XBTUSD"].C
    D, hi = drawdown(btcC)
    lo, split, end = dnum(START) - d0, dnum(SPLIT) - d0, n - 1
    if a.unlock_holdout:
        eps = episodes(D, hi, d0, lo=lo, hi_day=end)
        eps = [e for e in eps if e["t0"] >= split]
        label = "holdout, T0 2024+"
    else:
        eps = [e for e in episodes(D, hi, d0, lo=lo, hi_day=end, first_run_rule=a.first_run_rule) if e["t0"] < split]
        label = "in-sample, T0 before 2024" + (", FIRST-RUN arming rule" if a.first_run_rule else "")
    rows, ctrl_rows, ctrl = analyse(book, D, btcC, eps, d0)
    os.makedirs(OUT_DIR, exist_ok=True)
    tag = "holdout" if a.unlock_holdout else ("insample_firstrun" if a.first_run_rule else "insample")
    write_csv(os.path.join(OUT_DIR, f"{tag}_episodes.csv"),
              [{k: v for k, v in e.items() if k not in ("t0",)} for e in eps])
    write_csv(os.path.join(OUT_DIR, f"{tag}_strategies.csv"), rows)
    write_csv(os.path.join(OUT_DIR, f"{tag}_controls_summary.csv"), ctrl_rows)
    Q, signs = answer(eps, rows, ctrl, label)
    rob = []
    for rule in ("-10", "newhigh"):
        alt = episodes(D, hi, d0, rearm=rule, lo=lo, hi_day=end)
        alt = [e for e in alt if (e["t0"] >= split) == bool(a.unlock_holdout)]
        rob.append(f"- Re-arm at `{rule}`: {len(alt)} episodes: " + ", ".join(dstr(e['t0'] + d0) for e in alt))
    git = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    manifest = [f"- Hypothesis `{os.path.relpath(HYP, ROOT)}` sha256 `{reg['sha256']}`, registered in commit `{reg['commit'][:10]}`",
                f"- Code: git HEAD `{git[:10]}` + `research/h009_crash_recovery.py` sha256 `{sha(os.path.abspath(__file__))}`",
                f"- `data/research/kraken/parquet/ohlcvt_1440.parquet` sha256 `{sha(data.parquet_path(1440))}`"]
    manifest += [f"- REST `{k}`: {v}" for k, v in rest_hashes.items()]
    if unlock:
        manifest.append(f"- Holdout unlocked against in-sample result sha256 `{unlock['sha256']}`")
    L = [f"# H-009 {('holdout' if a.unlock_holdout else 'in-sample')}: after BTC falls 30% from its 90-day high (run {dt.date.today()})", "",
         "Descriptive evidence for an investment decision, **not a trading rule** (spec). Costs: base scenario "
         "(BTC/ETH 0.05%, SOL 0.10%, basket by band, + 0.80% taker each way). Uninvested cash earns 0%.", "",
         f"**Episodes ({label}): {len(eps)}**, of which {sum(e['censored'] for e in eps)} open/censored (excluded from every aggregate).", ""]
    L += episode_table(eps, d0)
    L += ["", "Robustness (reported, not chosen by):"] + rob
    L += Q
    L += ["", "### Per-episode returns (whole intended amount, net of costs)"] + returns_table(rows, eps)
    L += ["", "### Controls (Lump on random dates within T0 +/- 365 days, 1,000 each; mean return)",
          "| T0 | Asset | Pool | Pool days | Mean 7d | Mean 30d | Mean 90d | Mean 180d |", "|---|---|---|---|---|---|---|---|"]
    L += [f"| {c['episode']} | {c['asset']} | {c['pool']} | {c['pool_days']} | {pct(c['mean7'])} | {pct(c['mean30'])} | "
          f"{pct(c['mean90'])} | {pct(c['mean180'])} |" for c in ctrl_rows]
    L += ["", "### Biases (stated whatever the result)",
          "- Kraken's own history: 2018-2020 has very few liquid altcoins; early basket results are thin.",
          "- The basket is point-in-time from the archive (delisted coins included). The choice of BTC, ETH and **SOL** was made "
          "today: SOL especially is a hindsight pick.",
          "- Every episode in the sample eventually recovered on a long horizon; that is the sample, not a law.",
          "- ETFs (2024+) changed the market; the holdout split shows whether the old episodes still describe it.",
          f"- {universe.CAVEAT}", "", "### Data manifest"] + manifest
    out = OUT_HOLD if a.unlock_holdout else (OUT_FIRST if a.first_run_rule else OUT_MD)
    with open(out, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(L) + "\n")
    print("\n".join(L))
    json.dump({str(k): bool(v) for k, v in signs.items()}, open(os.path.join(OUT_DIR, f"{tag}_signs.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
