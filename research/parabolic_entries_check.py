"""Breakouts during parabolic moves (>= 2.5x the 30-day low on >= 10x volume): D-017's check.

Portable since R-01 (Dec 6): it no longer runs the missing final.py; the signals, coins and exits come from
pit_backtest_momentum.py (the same Dec 5 logic).
  python research/parabolic_entries_check.py [--rest-dir DIR] [--legacy]"""
import argparse, collections, datetime as dt, os, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pit_backtest_momentum as P  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--rest-dir")
    ap.add_argument("--legacy", action="store_true", help="keep the old filter that dropped Z... coins")
    a = ap.parse_args(argv)
    coins = P.coins_from_rest(a.rest_dir, a.legacy) if a.rest_dir else P.coins_from_archive(a.legacy)
    res = P.run(coins)
    sig, trail, m = res["sig"], res["trail"], P.m

    def parabolic(s, i, mult=2.5, volx=10.0):
        t, o, h, l, c, dv = coins[s]
        if i < 31: return False
        low30 = min(c[i-30:i]); med = np.median(dv[i-30:i]) or 1
        return c[i] >= mult*low30 and dv[i] >= volx*med

    for mult, volx in ((2.5, 10.0), (2.0, 10.0), (2.5, 5.0), (3.0, 10.0)):
        yes = [(s,i,y) for s,i,y in sig if parabolic(s,i,mult,volx)]; no = [(s,i,y) for s,i,y in sig if not parabolic(s,i,mult,volx)]
        r_yes = [trail(s,i) for s,i,y in yes]; r_no = [trail(s,i) for s,i,y in no]
        print(f"parabolic >= {mult}x 30-day low on >= {volx:.0f}x volume: {len(yes)} of {len(sig)} signals")
        if r_yes: print("   those trades:      ", m(r_yes), " best:", f"{max(r_yes)*100:+.0f}%")
        print("   everything else:   ", m(r_no))
    allr = [trail(s,i) for s,i,y in sig]
    top = sorted(zip(allr, [(s,i) for s,i,y in sig]), reverse=True)[:8]
    print("biggest winners and whether they'd be filtered (2.5x/10x):")
    for r,(s,i) in top: print(f"   {s:6s} {r*100:+6.0f}%  parabolic at entry: {parabolic(s,i)}")
    print("---- 2.5x / 10x by coin ----")
    by = collections.defaultdict(list)
    for s,i,y in sig:
        if parabolic(s,i): by[s].append((dt.datetime.fromtimestamp(int(coins[s][0][i]), dt.timezone.utc).date().isoformat(), round(trail(s,i)*100)))
    for s, v in sorted(by.items(), key=lambda kv: -len(kv[1])): print(f"  {s:8s} {v}")
    yes = [(s,i,y) for s,i,y in sig if parabolic(s,i)]
    for yr in (2025, 2026): print(yr, m([trail(s,i) for s,i,y in yes if y==yr]), "n=", sum(1 for s,i,y in yes if y==yr))
    first = {}
    for s,i,y in yes: first.setdefault(s, (s,i))       # one trade per coin: the first parabolic signal only
    print("first signal per coin only:", m([trail(s,i) for s,i in first.values()]), "n=", len(first))


if __name__ == "__main__":
    main()
