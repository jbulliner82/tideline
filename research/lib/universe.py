"""Point-in-time universe: which coins Tideline's momentum rules could have looked at on a given date.

eligible(date) uses ONLY daily bars dated before `date` (a bar dated d covers d 00:00-24:00 UTC, so it is complete by
the start of `date` only if d < date):
  - USD-quoted spot pair (symbols.Mapper), base not BTC/ETH/SOL, not stable/fiat/wrapped/gold
    (autopilot.NOT_COINS + the old script's STABLE set);
  - at least 90 days since its first bar, and at least 80 actual bars in the 90 days before `date`;
  - median daily dollar volume (close x volume) over the 30 days before `date` >= $400k, days without a bar counting
    as $0 (Kraken omits bars with no trades);
  - not stable-like: 90-day stdev of daily close-to-close returns >= 0.5% (excluded coins are listed by stable_like()).
Liquidity band: L1 $0.4-1M, L2 $1-5M, L3 >= $5M.

Can't be applied historically (state this in every result): Kraken's delisting announcements (the live filter skips
coins announced for delisting) and token unlocks (no history)."""
import os, sys
import numpy as np, pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
import autopilot  # noqa: E402  (constants only)

STABLE = {"USDT", "USDC", "DAI", "PYUSD", "USDG", "RLUSD", "EURT", "TUSD", "USDE", "FDUSD", "USDS", "USD1", "EUR", "GBP",
          "AUD", "CAD", "CHF", "USDQ", "USDR", "EURQ", "EURR", "TBTC", "WBTC", "PAXG", "XAUT"}       # the old script's set
EXCLUDED = set(autopilot.NOT_COINS) | STABLE | {"BTC", "ETH", "SOL"}
MIN_DAYS, MIN_BARS, VOL_WINDOW, MIN_DV, STABLE_STD = 90, 80, 30, 400_000.0, 0.005
CAVEAT = ("Delisting announcements and token unlocks have no history in the archive, so the live filters that skip "
          "coins announced for delisting or near an unlock could not be applied.")
DAY = 86400


def band(med_dv):
    if med_dv >= 5e6:
        return "L3"
    if med_dv >= 1e6:
        return "L2"
    if med_dv >= MIN_DV:
        return "L1"
    return None


class Universe:
    def __init__(self, daily, mapper):
        """daily: data.load(1440) output. Precomputes date x pair panels; every statistic for date D is computed on
        rows before D (shifted by one day), so nothing from D or later can leak in."""
        meta = {p: mapper.split(p) for p in daily["pair"].unique()}
        keep = [p for p, (b, q, _) in meta.items() if q == "USD" and b not in EXCLUDED]
        self.base = {p: meta[p][0] for p in keep}
        d = daily[daily["pair"].isin(keep)].copy()
        d["date"] = pd.to_datetime(d["ts"], unit="s", utc=True).dt.normalize()
        idx = pd.date_range(d["date"].min(), d["date"].max() + pd.Timedelta(days=1), freq="D", tz="UTC")
        close = d.pivot(index="date", columns="pair", values="c").reindex(idx)
        dv = d.pivot(index="date", columns="pair", values="dv").reindex(idx)
        present = close.notna()
        first = present.idxmax().where(present.any())
        ret = close.ffill().pct_change(fill_method=None).where(present)
        # shift(1): the value used on date D comes from rows up to D-1 only
        self.n_bars90 = present.rolling(90, min_periods=1).sum().shift(1)
        self.med_dv30 = dv.fillna(0.0).rolling(VOL_WINDOW, min_periods=VOL_WINDOW).median().shift(1)
        self.std90 = ret.rolling(90, min_periods=20).std().shift(1)
        self.first = first
        self.dates = idx

    def table(self, date):
        """All USD candidates on `date` with the numbers that decide eligibility."""
        D = pd.Timestamp(date)
        D = (D.tz_localize("UTC") if D.tzinfo is None else D.tz_convert("UTC")).normalize()
        if D not in self.dates:
            raise KeyError(f"{D.date()} outside the data")
        age = (D - self.first).dt.days
        t = pd.DataFrame({"base": pd.Series(self.base), "age_days": age, "bars_90": self.n_bars90.loc[D],
                          "med_dv30": self.med_dv30.loc[D], "std90": self.std90.loc[D]})
        t["stable_like"] = t["std90"] < STABLE_STD
        t["eligible"] = ((t["age_days"] >= MIN_DAYS) & (t["bars_90"] >= MIN_BARS) & (t["med_dv30"] >= MIN_DV)
                         & ~t["stable_like"].fillna(True))
        t["band"] = t["med_dv30"].map(lambda x: band(x) if pd.notna(x) else None)
        return t

    def eligible(self, date):
        t = self.table(date)
        return t[t["eligible"]].sort_index()

    def stable_like(self, date):
        t = self.table(date)
        return t[(t["age_days"] >= MIN_DAYS) & (t["med_dv30"] >= MIN_DV) & t["stable_like"].fillna(False)]
