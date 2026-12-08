"""Bars from the Parquet tables built by research/build_kraken_data.py. Fails loudly: a missing file or a pair
that isn't there raises, never a silent skip. The last bar of a pair is dropped if it wasn't complete at `complete_at`
(default: the archive's end, so every archive bar counts). Reads only data/research/; never execs other scripts."""
import os
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DATA = os.environ.get("TIDELINE_RESEARCH_DATA") or os.path.join(ROOT, "data", "research")
ARCHIVE_COMPLETE_AT = int(pd.Timestamp("2026-10-01", tz="UTC").timestamp())   # the Sep 30 daily bar closes here
DAY = 86400


def parquet_path(interval, root=None):
    return os.path.join(root or DATA, "kraken", "parquet", f"ohlcvt_{interval}.parquet")


def load(interval, pairs=None, root=None, complete_at=ARCHIVE_COMPLETE_AT):
    """DataFrame [pair, ts, o, h, l, c, v, trades, dv, available_at] sorted by pair, ts. dv = close x volume (USD for
    USD pairs). available_at = ts + interval: a bar is known only once it has closed. Kraken's archive was downloaded
    later; that its bars equal what was known at each close is supported by QUEUE 2e (REST bars equal the archive)."""
    p = parquet_path(interval, root)
    if not os.path.isfile(p):
        raise FileNotFoundError(f"research data missing: {p} (run research/build_kraken_data.py)")
    filters = [("pair", "in", list(pairs))] if pairs is not None else None
    df = pd.read_parquet(p, filters=filters)
    if pairs is not None:
        missing = sorted(set(pairs) - set(df["pair"].unique()))
        if missing:
            raise KeyError(f"pairs not in {os.path.basename(p)}: {missing}")
    df = df.sort_values(["pair", "ts"], kind="stable").reset_index(drop=True)
    df = drop_incomplete(df, interval, complete_at)
    df["dv"] = df["c"] * df["v"]
    df["available_at"] = df["ts"] + interval * 60          # when the bar's numbers existed: its close (M-001b N6)
    return df


def drop_incomplete(df, interval, complete_at):
    """A bar is complete once ts + interval has passed. Only a pair's last bar can be incomplete."""
    done = df["ts"] + interval * 60 <= complete_at
    if done.all():
        return df
    last = df.groupby("pair")["ts"].transform("max") == df["ts"]
    bad = (~done) & ~last
    if bad.any():
        raise ValueError("bars after an incomplete bar: the table is out of order or complete_at is wrong")
    return df[done].reset_index(drop=True)


def bars(df, pair):
    """One pair as a list of dicts {ts, o, h, l, c, v, dv} (the shape autopilot's functions take)."""
    sub = df[df["pair"] == pair]
    if sub.empty:
        raise KeyError(pair)
    return [{"ts": int(r.ts), "o": r.o, "h": r.h, "l": r.l, "c": r.c, "v": r.v, "dv": r.dv} for r in sub.itertuples(index=False)]
