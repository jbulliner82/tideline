"""Momentum breakout + trailing exit, with the coin universe chosen POINT-IN-TIME (no hindsight). H-001, Dec 5.

Portable since R-01 (Dec 6): bars come through research/lib/data.py, never from the old cloud folder.
  python research/pit_backtest_momentum.py
      the Dec 5 test on Kraken's archive: currently listed USD pairs (Kraken's AssetPairs of 2026-12-06), each pair's
      history cut to the REST window (720 daily bars back from 2026-12-05 starts 2024-12-16), to the archive's end.
  ... --rest-dir data/research/rest_ohlc_2026-12-06   REST JSON files (re-fetched Dec 6; the originals are gone).
The trade logic below is the Dec 5 logic, unchanged (1.5% flat cost, 90-day limit, its own stop arithmetic); the
proper test is H-001R. The old symbol filter dropped every base starting with "Z" (ZEC, ZRO...): `legacy` keeps that
bug so the Dec 5 numbers can be compared; `fixed` doesn't."""
import argparse, glob, json, os, sys, datetime as dt, warnings
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from lib import data as D, symbols  # noqa: E402
warnings.filterwarnings("ignore")
STABLE = {"USDT","USDC","DAI","PYUSD","USDG","RLUSD","EURT","TUSD","USDE","FDUSD","USDS","USD1","EUR","GBP","AUD","CAD","CHF","USDQ","USDR","EURQ","EURR","TBTC","WBTC","PAXG","XAUT"}
REST_START = "2024-12-16"


def keep(s, legacy):
    if s in STABLE or s.endswith("USD"):
        return False
    return not (legacy and s.startswith("Z"))


def coins_from_archive(legacy, start=REST_START):
    mapper = symbols.Mapper([])
    pairs = sorted(p for p, (b, q) in mapper.ap.items() if q == "USD")
    df = D.load(1440)
    df = df[df["pair"].isin(pairs) & (df["ts"] >= int(dt.datetime.fromisoformat(start).replace(tzinfo=dt.timezone.utc).timestamp()))]
    coins = {}
    for p, g in df.groupby("pair"):
        s = p[:-3]                                     # the altname base, as the old file names had it
        if not keep(s, legacy) or len(g) < 100:
            continue
        coins[s] = tuple(g[k].to_numpy(dtype=float if k != "ts" else np.int64) for k in ("ts", "o", "h", "l", "c")) + (g["dv"].to_numpy(),)
    return coins


def coins_from_rest(folder, legacy):
    coins = {}
    for p in glob.glob(os.path.join(folder, "*USD.json")):
        s = os.path.basename(p)[:-8]
        if not keep(s, legacy):
            continue
        j = json.load(open(p)); j = j.get("result", j)       # whole API response or just its result
        k = [x for x in j if x != "last"][0]; rows = j[k]
        t = np.array([r[0] for r in rows]); o, h, l, c, v = (np.array([float(r[i]) for r in rows]) for i in (1, 2, 3, 4, 6))
        if len(c) >= 100:
            coins[s] = (t, o, h, l, c, v * c)
    if not coins:
        raise FileNotFoundError(f"no REST files in {folder}")
    return coins


def run(coins):
    def atr(h,l,c,i,n=14): return sum(max(h[j]-l[j], abs(h[j]-c[j-1]), abs(l[j]-c[j-1]))/c[j-1] for j in range(i-n+1,i+1))/n
    def trail(s, i, k=3.0, lo=0.10, hi=0.35, cost=0.015, maxd=90):
        t,o,h,l,c,dv = coins[s]; e = o[i+1]; dist = min(max(k*atr(h,l,c,i),lo),hi)
        stop = e*(1-dist); hard = e*(1-min(dist*1.6,0.45)); peak = e; part = 0.0; left = 1.0
        for j in range(i+1, min(i+1+maxd, len(c))):
            if l[j] <= hard: return part + left*(hard/e-1) - cost
            if c[j] <= stop: return part + left*(c[j]/e-1) - cost
            if left == 1.0 and h[j] >= e*1.5: part += (1/3)*0.5; left = 2/3
            peak = max(peak, c[j])
            if peak >= e*(1+dist*1.5): stop = max(stop, e*1.02)
            stop = max(stop, peak*(1-min(max(k*atr(h,l,c,j),lo),hi))); hard = max(hard, stop*0.85)
        j = min(i+maxd, len(c)-1); return part + left*(c[j]/e-1) - cost
    sig = []
    for s,(t,o,h,l,c,dv) in coins.items():
        for i in range(90, len(c)-1):
            if np.median(dv[i-30:i]) < 400_000: continue              # liquid AT THE TIME (the live rule)
            if c[i] > max(h[i-20:i]) and dv[i] > 2.5*np.median(dv[i-20:i]) and c[i] > np.mean(c[i-50:i]):
                sig.append((s, i, dt.datetime.fromtimestamp(int(t[i]), dt.timezone.utc).year))
    r = {y: [trail(s,i) for s,i,yy in sig if yy == y] for y in (2025, 2026)}
    rng = np.random.default_rng(7); rnd = []
    names = sorted(coins)
    while len(rnd) < len(sig):
        s = rng.choice(names); t,o,h,l,c,dv = coins[s]
        if len(c) < 120: continue
        i = int(rng.integers(90, len(c)-2))
        if np.median(dv[i-30:i]) >= 400_000: rnd.append(trail(s, i))
    return {"coins": coins, "sig": sig, "trail": trail, "by_year": r, "random": rnd}


def m(xs):
    xs = np.sort(np.array(xs)); n = len(xs)
    if n < 3:
        return f"n={n:4d}"
    return f"n={n:4d}  avg {xs.mean()*100:+5.1f}%  without best 2 {(xs.sum()-xs[-1]-xs[-2])/n*100:+5.1f}%  median {np.median(xs)*100:+5.1f}%  win {np.mean(xs>0)*100:3.0f}%"


def report(res, label):
    print(f"POINT-IN-TIME universe ({label}; {len(res['coins'])} coins):")
    for y in (2025, 2026):
        print(f"  {y}: {m(res['by_year'][y])}")
    print(f"  all : {m(res['by_year'][2025] + res['by_year'][2026])}")
    print(f"  random liquid days, same exits: {m(res['random'])}")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--rest-dir", help="the original REST JSON files (*USD.json)")
    a = ap.parse_args(argv)
    for legacy in (True, False):
        coins = coins_from_rest(a.rest_dir, legacy) if a.rest_dir else coins_from_archive(legacy)
        report(run(coins), ("legacy symbol filter (drops Z...)" if legacy else "fixed symbol filter")
               + (", REST files" if a.rest_dir else f", archive {REST_START} to 2026-09-30, listed 2026-12-06"))


if __name__ == "__main__":
    main()
