"""Gaps (R-13b C1): manifests\\gaps.csv, append-only, never filled in. Columns: symbol, channel, from, to, reason,
detail. from/to are UTC ISO times (the last good and the first good observation around the gap) where known.
Reasons: trade_id jump, reconnect, resync, daily snapshot, crash tail cut, selection failed."""
import csv, datetime as dt, os

COLS = ["symbol", "channel", "from", "to", "reason", "detail"]


def iso_ns(ns):
    return dt.datetime.fromtimestamp(ns / 1e9, dt.timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


class Gaps:
    def __init__(self, root, guard):
        self.path = root.path("manifests", "gaps.csv")
        self.guard = guard
        self.count = 0

    def add(self, symbol, channel, frm, to, reason, detail=""):
        row = {"symbol": symbol, "channel": channel, "from": frm, "to": to, "reason": reason, "detail": detail}
        self.count += 1
        if not self.guard.allow_write(200):
            return False
        def write():
            new = not os.path.exists(self.path)
            with open(self.path, "a", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=COLS, lineterminator="\n")
                if new:
                    w.writeheader()
                w.writerow(row)
            return True
        return self.guard.attempt("gaps.csv", write) is True               # K-2: a refused write is skipped


class TradeIds:
    """Per symbol: the last trade_id seen. A jump records a gap; a repeat or an older id is counted, not a gap."""
    def __init__(self, gaps):
        self.gaps = gaps
        self.last = {}                                   # symbol -> (trade_id, timestamp)
        self.repeats = 0

    def on_trade(self, symbol, trade_id, timestamp):
        prev = self.last.get(symbol)
        if prev is not None:
            if trade_id <= prev[0]:
                self.repeats += 1
                return
            if trade_id > prev[0] + 1:
                self.gaps.add(symbol, "trade", prev[1], timestamp, "trade_id jump",
                              f"trade_id {prev[0] + 1}..{trade_id - 1} missing")
        self.last[symbol] = (trade_id, timestamp)

    def forget(self, symbol=None):
        """After a reconnect the next id can't be checked against the last one (the reconnect gap covers it)."""
        if symbol is None:
            self.last.clear()
        else:
            self.last.pop(symbol, None)
