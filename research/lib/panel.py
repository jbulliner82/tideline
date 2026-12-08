"""Shared day x coin panel for the weekly-portfolio and event engines (H-012-021_COMMON; M-001b).

Built from ONE segment's daily bars (segments.SegmentData), so every statistic comes from that segment only. Uses
universe.Universe.table() for eligibility and bands (the registered code path), adds the 30-day realized-volatility
tercile COMMON's volatility matching needs, and keeps each pair's bars as dicts for autopilot's pure helpers."""
import numpy as np
import pandas as pd

from . import universe as U

DAY = 86400


class Panel:
    def __init__(self, daily, mapper, seg):
        self.seg = seg
        self.u = U.Universe(daily, mapper)
        self.pairs = sorted(self.u.base)
        self.base = pd.Series(self.u.base)[self.pairs]
        d = daily[daily["pair"].isin(self.pairs)].copy()
        d["date"] = pd.to_datetime(d["ts"], unit="s", utc=True).dt.normalize()
        days = pd.date_range(d["date"].min(), d["date"].max(), freq="D", tz="UTC")
        self.days = days
        # seconds since the epoch, whatever the index's resolution (pandas 3 builds this one in microseconds)
        self.day_ts = np.asarray((days - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(seconds=1), dtype=np.int64)
        self.ix = {t: i for i, t in enumerate(self.day_ts)}
        piv = lambda f: d.pivot(index="date", columns="pair", values=f).reindex(index=days, columns=self.pairs)
        self.O, self.H, self.L, self.C, self.DV = (piv(f).to_numpy(float) for f in ("o", "h", "l", "c", "dv"))
        self.close_df = piv("c")
        self.avail_df = piv("available_at")
        self.present = ~np.isnan(self.C)
        self.C_ffill = pd.DataFrame(self.C).ffill().to_numpy()
        last = d.groupby("pair")["ts"].max()
        seg_last = int(d["ts"].max())
        # a pair whose bars stop more than 7 days before the segment's last bar stopped trading (delisted) inside it
        self.delisted = np.array([last.get(p, seg_last) < seg_last - 7 * DAY for p in self.pairs])
        self.last_day = np.array([self.ix.get(int(last.get(p, seg_last)), len(days) - 1) for p in self.pairs])
        # eligibility, band, 30-day vol tercile per day (decision at that day's 00:00 UTC: bars before it only)
        n, m = len(days), len(self.pairs)
        self.elig = np.zeros((n, m), bool)
        self.band = np.full((n, m), "", dtype=object)
        ret = self.close_df.ffill().pct_change(fill_method=None).where(self.close_df.notna())
        vol30 = ret.rolling(30, min_periods=20).std().shift(1).to_numpy()
        self.vol_tercile = np.full((n, m), -1, int)
        pos = {p: j for j, p in enumerate(self.pairs)}
        for i, day in enumerate(days):
            t = self.u.table(day)
            el = t[t["eligible"]]
            js = [pos[p] for p in el.index]
            self.elig[i, js] = True
            self.band[i, js] = el["band"].to_numpy()
            v = vol30[i, js]
            ok = ~np.isnan(v)
            if ok.sum():
                r = pd.Series(v[ok]).rank(pct=True, method="average").to_numpy()
                tv = np.where(r <= 1 / 3, 0, np.where(r <= 2 / 3, 1, 2))
                self.vol_tercile[i, np.array(js)[ok]] = tv
        self.n_elig = self.elig.sum(1)
        self.pos = pos
        self.bars = {p: [{"ts": int(r.ts), "o": r.o, "h": r.h, "l": r.l, "c": r.c, "dv": r.dv}
                         for r in g.itertuples(index=False)] for p, g in d.groupby("pair")}
        self.bar_ix = {p: {b["ts"]: k for k, b in enumerate(bs)} for p, bs in self.bars.items()}

    def day(self, ts):
        return self.ix[int(ts)]

    def table(self, i):
        """That day's eligible coins as a frame (index pair; base, band, vol_tercile)."""
        js = np.flatnonzero(self.elig[i])
        return pd.DataFrame({"base": self.base.to_numpy()[js], "band": self.band[i, js],
                             "vol_tercile": self.vol_tercile[i, js]}, index=[self.pairs[j] for j in js])

    def first_trade_day(self, min_eligible=15):
        ok = np.flatnonzero(self.n_elig >= min_eligible)
        return int(ok[0]) if len(ok) else None
