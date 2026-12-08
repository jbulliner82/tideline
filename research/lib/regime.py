"""BTC regime per day, from data up to the PREVIOUS daily close only.

For date D: c = BTC's close of D-1. above_200 = c > the 200-day simple average of closes up to D-1.
ret30 = c / close(D-31) - 1, labelled low/mid/high by terciles that are fixed on the in-sample period only
(thresholds(in_sample_start, in_sample_end) -> (t1, t2)); out-of-sample days use the same thresholds."""
import numpy as np, pandas as pd


class Regime:
    def __init__(self, btc_daily):
        """btc_daily: data.load(1440, ["XBTUSD"]) rows."""
        s = btc_daily.assign(date=pd.to_datetime(btc_daily["ts"], unit="s", utc=True).dt.normalize()).set_index("date")["c"]
        idx = pd.date_range(s.index.min(), s.index.max() + pd.Timedelta(days=1), freq="D", tz="UTC")
        c = s.reindex(idx).ffill()
        prev = c.shift(1)                                           # what was known at the start of D
        self.frame = pd.DataFrame({"prev_close": prev,
                                   "sma200": c.rolling(200, min_periods=200).mean().shift(1),
                                   "ret30": (c / c.shift(30) - 1).shift(1)})
        self.frame["above_200"] = self.frame["prev_close"] > self.frame["sma200"]

    def thresholds(self, start, end):
        r = self.frame.loc[pd.Timestamp(start, tz="UTC"):pd.Timestamp(end, tz="UTC") - pd.Timedelta(days=1), "ret30"].dropna()
        return tuple(np.quantile(r, [1 / 3, 2 / 3]))

    def label(self, date, thresholds):
        row = self.frame.loc[pd.Timestamp(date, tz="UTC").normalize()]
        t1, t2 = thresholds
        r = row["ret30"]
        tier = None if pd.isna(r) else ("low" if r <= t1 else "mid" if r <= t2 else "high")
        return {"above_200": bool(row["above_200"]) if pd.notna(row["sma200"]) else None, "ret30": r, "ret30_tercile": tier}
