"""Segment-locked data loading (M-001b: "a data loader that raises on any date outside segment B").

Segments (H-001R, H-012-021_COMMON): A = before 2024-12-01 (unseen, confirmatory), B = 2024-12-01 .. 2026-03-31
(seen; method development), C = 2026-04-01 .. archive end (locked holdout). B1/B2 split B for M-001b's N7.

SegmentData reads ONLY rows whose whole bar lies inside the segment: the parquet read itself is filtered on `ts`, so
rows from other segments are never materialised. Any later request for a date outside the segment raises
SegmentError. Lookback windows therefore start at the segment's first day: a coin listed in 2019 looks 'new' on
2024-12-01, and nothing is eligible until it has 90 days of bars inside the segment (stated in every result)."""
import os
import pandas as pd
import pyarrow.parquet as pq

from . import data

DAY = 86400
BOUNDS = {"A": (None, "2024-12-01"), "B": ("2024-12-01", "2026-04-01"), "C": ("2026-04-01", "2026-10-01"),
          "B1": ("2024-12-01", "2025-08-01"), "B2": ("2025-08-01", "2026-04-01")}


class SegmentError(RuntimeError):
    pass


def _ts(x):
    t = pd.Timestamp(x)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    return int(t.timestamp())


class SegmentData:
    def __init__(self, segment, root=None, allowed=("B", "B1", "B2")):
        if segment not in allowed:
            raise SegmentError(f"segment {segment} is not open to this study (allowed: {', '.join(allowed)})")
        lo, hi = BOUNDS[segment]
        self.segment, self.root = segment, root
        self.lo = _ts(lo) if lo else None
        self.hi = _ts(hi) if hi else None

    def check(self, when):
        """Raise unless `when` (a date, timestamp or seconds) lies inside the segment."""
        t = when if isinstance(when, (int, float)) else _ts(when)
        if (self.lo is not None and t < self.lo) or (self.hi is not None and t >= self.hi):
            raise SegmentError(f"{pd.Timestamp(t, unit='s', tz='UTC').date()} is outside segment {self.segment}")
        return t

    def load(self, interval, pairs=None):
        """Like data.load, but only bars that open and close inside the segment are read."""
        p = data.parquet_path(interval, self.root)
        if not os.path.isfile(p):
            raise FileNotFoundError(f"research data missing: {p}")
        filt = []
        if self.lo is not None:
            filt.append(("ts", ">=", self.lo))
        if self.hi is not None:
            filt.append(("ts", "<=", self.hi - interval * 60))            # the bar must close inside the segment
        if pairs is not None:
            filt.append(("pair", "in", list(pairs)))
        df = pq.read_table(p, filters=filt or None).to_pandas()
        if pairs is not None:
            missing = sorted(set(pairs) - set(df["pair"].unique()))
            if missing:
                raise KeyError(f"pairs with no bars in segment {self.segment}: {missing}")
        df = df.sort_values(["pair", "ts"], kind="stable").reset_index(drop=True)
        if len(df):
            self.check(int(df["ts"].min()))
            self.check(int(df["ts"].max()) + interval * 60 - 1)
        df["dv"] = df["c"] * df["v"]
        df["available_at"] = df["ts"] + interval * 60
        return df
