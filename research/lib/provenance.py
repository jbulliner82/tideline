"""Point-in-time provenance for decision inputs (M-001b N5/N6; T-001 provenance classes).

A Feature is a date x pair table of values plus a same-shaped table of `available_at` (seconds): the time every input
behind that value existed. Features are built only through the helpers here, which DERIVE available_at from the bars
they read (max over the window), so a value stamped day d but computed from later bars carries the later time. At a
decision, Feature.at(decision_ts, row) refuses (LookAheadError) if any value it hands over became available after the
decision. Records from outside the bar table (a registry field, an export) must carry their own available_at, which
is checked the same way. The stamp a value is filed under is never trusted on its own."""
import numpy as np
import pandas as pd

DAY = 86400


class LookAheadError(RuntimeError):
    pass


class Feature:
    def __init__(self, values, available_at, name="feature"):
        if values.shape != available_at.shape or not values.index.equals(available_at.index) \
                or not values.columns.equals(available_at.columns):
            raise ValueError("values and available_at must share index and columns")
        self.values, self.available_at, self.name = values, available_at, name

    def at(self, decision_ts, row):
        """The row filed under `row` (a date), checked against the decision time. NaN values are ignored."""
        v = self.values.loc[row]
        a = self.available_at.loc[row]
        late = v.notna() & (a.isna() | (a > decision_ts))
        if late.any():
            worst = a[late].max()
            raise LookAheadError(f"{self.name}: {int(late.sum())} value(s) filed under {pd.Timestamp(row).date()} became "
                                 f"available at {pd.Timestamp(worst, unit='s', tz='UTC') if pd.notna(worst) else 'unknown'}, "
                                 f"after the decision at {pd.Timestamp(decision_ts, unit='s', tz='UTC')}")
        return v


def panel(daily, field, index=None):
    """date x pair panel of one bar field and its available_at, from a loader frame (pair, ts, ..., available_at)."""
    d = daily.assign(date=pd.to_datetime(daily["ts"], unit="s", utc=True).dt.normalize())
    v = d.pivot(index="date", columns="pair", values=field)
    a = d.pivot(index="date", columns="pair", values="available_at")
    if index is not None:
        v, a = v.reindex(index), a.reindex(index)
    return v, a


def window_available(avail, start_offset, end_offset):
    """available_at of a value at row d computed from rows d+start_offset .. d+end_offset (offsets in rows; negative =
    earlier): the max over that window. Missing bars contribute nothing; a fully missing window gives NaN."""
    lo, hi = min(start_offset, end_offset), max(start_offset, end_offset)
    width = hi - lo + 1
    return avail.rolling(width, min_periods=1).max().shift(-hi)


def ret_feature(close, close_avail, lookback, lead=0, name=None):
    """close[d+lead] / close[d+lead-lookback] - 1, filed under row d. lead > 0 builds a feature from later bars (a
    planted leak); its derived available_at shows it."""
    c = close.ffill(limit=3)
    vals = c.shift(-lead) / c.shift(lookback - lead) - 1
    avail = window_available(close_avail, lead - lookback, lead)
    return Feature(vals, avail.where(vals.notna()), name or f"ret{lookback}" + (f"_lead{lead}" if lead else ""))


def sum_feature(field, field_avail, window, lead=0, name=None):
    """Sum of `field` over rows d+lead-window+1 .. d+lead, filed under row d (missing bars count as 0)."""
    vals = field.fillna(0.0).rolling(window, min_periods=window).sum().shift(-lead)
    avail = window_available(field_avail, lead - window + 1, lead)
    return Feature(vals, avail.where(vals.notna()), name or f"sum{window}" + (f"_lead{lead}" if lead else ""))


def shifted(feature, days, name=None):
    """The feature's values and their available_at moved `days` rows later (row d gets row d-days): an older value,
    known earlier. No wrap-around: the first `days` rows are NaN."""
    return Feature(feature.values.shift(days), feature.available_at.shift(days), name or f"{feature.name}_shift{days}")


def constant(values_by_pair, index, available_at, name="constant"):
    """A per-coin constant (a probe such as name length) known from `available_at` (seconds) on."""
    v = pd.DataFrame(np.tile(np.asarray([values_by_pair[c] for c in values_by_pair], float), (len(index), 1)),
                     index=index, columns=list(values_by_pair))
    a = pd.DataFrame(float(available_at), index=index, columns=v.columns)
    return Feature(v, a, name)
