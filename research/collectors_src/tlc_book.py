"""Kraken spot WebSocket v2 `book` (depth 10): keep the book from its frames and verify each checksum.

Kraken's guide (docs.kraken.com/api/docs/guides/spot-ws-book-v2, read 2026-12-07): CRC32 over the top 10 asks (price
low to high) then the top 10 bids (high to low); each level is price then qty, each written as the server wrote it
(trailing zeros kept, no exponent), with the decimal point and leading zeros removed; compare as unsigned 32-bit with
the message's `checksum`. Apply every level of a message before checking; qty 0 removes a level; truncate to depth.
Numbers are parsed as Decimal so the server's digits survive (a float drops trailing zeros)."""
import json, zlib
from decimal import Decimal

TOP = 10


def parse(frame):
    """A frame's JSON with every number as Decimal (raises ValueError on malformed JSON)."""
    return json.loads(frame, parse_float=Decimal, parse_int=Decimal)


def digits(x):
    return format(x, "f").replace(".", "").lstrip("0")


def checksum(asks, bids):
    """asks, bids: lists of (price, qty) Decimals, best first."""
    s = "".join(digits(p) + digits(q) for p, q in asks[:TOP]) + "".join(digits(p) + digits(q) for p, q in bids[:TOP])
    return zlib.crc32(s.encode("ascii")) & 0xFFFFFFFF


class Book:
    def __init__(self, depth=10):
        self.depth = depth
        self.bids, self.asks = {}, {}                   # Decimal price -> (price as sent, qty as sent)
        self.ready = False

    def _apply(self, side, levels):
        for lv in levels:
            p, q = lv["price"], lv["qty"]
            if q == 0:
                side.pop(p, None)
            else:
                side[p] = (p, q)

    def _truncate(self):
        for side, rev in ((self.bids, True), (self.asks, False)):
            for p in sorted(side, reverse=rev)[self.depth:]:
                del side[p]

    def top(self):
        asks = [self.asks[p] for p in sorted(self.asks)[:TOP]]
        bids = [self.bids[p] for p in sorted(self.bids, reverse=True)[:TOP]]
        return asks, bids

    def on_data(self, kind, d):
        """Apply one `data` entry of a snapshot or update. Returns (ok, ours, theirs); ok is None when the update
        arrives before any snapshot (it can't be checked and isn't applied)."""
        if kind == "snapshot":
            self.bids, self.asks = {}, {}
            self.ready = True
        elif not self.ready:
            return None, None, int(d.get("checksum", -1))
        self._apply(self.bids, d.get("bids", []))
        self._apply(self.asks, d.get("asks", []))
        self._truncate()
        ours = checksum(*self.top())
        theirs = int(d["checksum"])
        return ours == theirs, ours, theirs

    def reset(self):
        self.bids, self.asks, self.ready = {}, {}, False
