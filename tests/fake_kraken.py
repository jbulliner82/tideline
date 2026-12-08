"""A small simulated Kraken spot exchange for testing live.py. Never talks to the network."""
import time
from decimal import Decimal

import live

# altname: (pair id, base asset, lot_decimals, pair_decimals, tick, ordermin, costmin)
PAIRS = {
    "XBTUSD": ("XXBTZUSD", "XXBT", 8, 1, "0.1", 0.00005, 0.5),
    "ETHUSD": ("XETHZUSD", "XETH", 8, 2, "0.01", 0.002, 0.5),
    "SOLUSD": ("SOLUSD", "SOL", 8, 2, "0.01", 0.02, 0.5),
    "ZECUSD": ("XZECZUSD", "XZEC", 8, 2, "0.01", 0.01, 0.5),
    "HYPEUSD": ("HYPEUSD", "HYPE", 8, 3, "0.001", 0.1, 0.5),
    "STRKUSD": ("STRKUSD", "STRK", 8, 5, "0.00001", 5.0, 0.5),
    "ALGOUSD": ("ALGOUSD", "ALGO", 8, 5, "0.00001", 5.0, 0.5),
    "NEARUSD": ("NEARUSD", "NEAR", 8, 4, "0.0001", 0.5, 0.5),
    "TAOUSD": ("TAOUSD", "TAO", 8, 2, "0.01", 0.01, 0.5),
}
FEE = 0.004


class FakeKraken:
    def __init__(self, prices, usd=20000.0, withdraw=False, spread=0.001, holdings=None):
        self.last = {live.altname(s): float(p) for s, p in prices.items()}
        self.spread = spread
        self.bal = {"ZUSD": float(usd)}
        for alt, v in PAIRS.items():
            self.bal[v[1]] = 0.0
        for sym, q in (holdings or {}).items():
            self.bal[PAIRS[live.altname(sym)][1]] += q
        self.withdraw = withdraw
        self.pair_status = {}               # altname -> 'online' | 'cancel_only' | 'reduce_only' ...
        self.orders = {}
        self.n = 0
        self.calls = []
        self.drop_after_add = False         # order lands, then the connection drops
        self.ioc_fill_fraction = 1.0        # thin book: IOC orders fill only this share
        self.permission_denied = set()      # method names that answer "Permission denied"
        self.ohlc = {}                      # altname -> list of Kraken OHLC rows (the last one is the day in progress)
        self.dv24 = {}                      # altname -> 24h dollar volume for the ticker
        self.fee_tier = {"taker": 0.008, "maker": 0.004, "volume30": 0.0, "next_taker": 0.006, "next_maker": 0.003, "next_volume": 2500.0}
        self.post_only_cancels = 0
        self.realistic = False              # audit: fills on the lot grid, maker 0.4% / taker 0.8% like Kraken's first tier

    # ---------------- helpers
    def _deny(self, method):
        if method in self.permission_denied:
            raise live.KrakenError(["EGeneral:Permission denied"])

    def ask(self, alt):
        return self.last[alt] * (1 + self.spread)

    def bid(self, alt):
        return self.last[alt] * (1 - self.spread)

    def _holds(self):
        h = {k: 0.0 for k in self.bal}
        for o in self.orders.values():
            if o["status"] != "open":
                continue
            left = o["vol"] - o["vol_exec"]
            if o["type"] == "buy":
                h["ZUSD"] += left * o["price"] * (1 + FEE)
            else:
                h[PAIRS[o["pair"]][1]] += left
        return h

    def _fill(self, o, px, vol=None, taker=False):
        vol = o["vol"] - o["vol_exec"] if vol is None else vol
        base = PAIRS[o["pair"]][1]
        if self.realistic:
            lot = PAIRS[o["pair"]][2]
            q = Decimal(1).scaleb(-lot)
            left = Decimal(repr(o["vol"])) - Decimal(repr(o["vol_exec"]))
            v = min(Decimal(repr(vol)).quantize(q, rounding="ROUND_DOWN"), left)
            if left - v < q:
                v = left
            if v <= 0:
                return
            vol = float(v)
        cost = vol * px
        fee = cost * ((0.008 if taker else 0.004) if self.realistic else FEE)
        if o["type"] == "buy":
            self.bal["ZUSD"] -= cost + fee; self.bal[base] += vol
        else:
            self.bal[base] -= vol; self.bal["ZUSD"] += cost - fee
        o["cost"] += cost; o["fee"] += fee
        o["vol_exec"] += vol
        o["avg"] = o["cost"] / o["vol_exec"]
        if o["vol_exec"] >= o["vol"] - 1e-12:
            o["vol_exec"] = o["vol"] if self.realistic else o["vol_exec"]
            o["status"] = "closed"; o["closetm"] = time.time(); o["reason"] = None

    def _info(self, o):
        return {"status": o["status"], "vol": f"{o['vol']:.8f}", "vol_exec": f"{o['vol_exec']:.8f}", "cost": f"{o['cost']:.5f}",
                "fee": f"{o['fee']:.5f}", "price": f"{o.get('avg', 0):.5f}", "opentm": o["opentm"], "closetm": o.get("closetm"),
                "cl_ord_id": o.get("cl_ord_id"), "reason": o.get("reason"),
                "descr": {"pair": o["pair"], "type": o["type"], "ordertype": o["ordertype"], "price": o["price_s"]}}

    # ---------------- the interface live.py uses
    def pairs(self, syms):
        out = {}
        for s in syms:
            alt = live.altname(s)
            if alt in PAIRS:
                pid, base, lot, pd, tick, omin, cmin = PAIRS[alt]
                out[alt] = {"id": pid, "base": base, "lot_decimals": lot, "pair_decimals": pd, "tick": tick,
                            "ordermin": omin, "costmin": cmin, "status": self.pair_status.get(alt, "online")}
        return out

    def ticker(self, pairs_info):
        return {alt: {"ask": self.ask(alt), "bid": self.bid(alt), "last": self.last[alt], "dv24": self.dv24.get(alt, 1e7)}
                for alt in pairs_info if alt in self.last}

    def fees(self):
        self._deny("TradeVolume")
        return dict(self.fee_tier)

    def public(self, method, **params):
        """The public endpoints the autopilot reads directly (daily bars, all pairs, all tickers)."""
        if method == "OHLC":
            alt = params["pair"]
            if alt not in self.ohlc:
                raise live.KrakenError(["EQuery:Unknown asset pair"])
            return {PAIRS[alt][0] if alt in PAIRS else alt: self.ohlc[alt], "last": 0}
        if method == "AssetPairs":
            out = {}
            for alt, (pid, base, lot, pd, tick, omin, cmin) in PAIRS.items():
                out[pid] = {"altname": alt, "base": base, "quote": "ZUSD", "lot_decimals": lot, "pair_decimals": pd, "tick_size": tick,
                            "ordermin": str(omin), "costmin": str(cmin), "status": self.pair_status.get(alt, "online"),
                           "aclass_base": "currency"}
            return out
        if method == "Ticker":
            out = {}
            for alt, (pid, *_rest) in PAIRS.items():
                if alt in self.last:
                    px = self.last[alt]; dv = self.dv24.get(alt, 1e7)
                    out[pid] = {"a": [str(self.ask(alt)), "1", "1"], "b": [str(self.bid(alt)), "1", "1"], "c": [str(px), "1"],
                                "v": ["0", str(dv / px)], "p": ["0", str(px)]}
            return out
        raise live.KrakenError(["EGeneral:Unknown method"])

    def balances(self):
        self._deny("BalanceEx")
        h = self._holds()
        return {a: {"balance": b, "hold": h.get(a, 0.0)} for a, b in self.bal.items()}

    def add_order(self, **p):
        self._deny("AddOrder")
        self.calls.append(("AddOrder", dict(p)))
        alt = p["pair"]
        pid, base, lot, pd, tick, omin, cmin = PAIRS[alt]
        vol = float(p["volume"]); price = float(p["price"])
        flags = (p.get("oflags") or "").split(",")
        assert "fciq" in flags, "fee must be charged in dollars"
        assert set(flags) <= {"fciq", "post"}, flags
        assert "post" not in flags or (p["ordertype"] == "limit" and p.get("timeinforce", "GTC") == "GTC"), "post-only must be a resting limit"
        assert Decimal(p["volume"]) == Decimal(p["volume"]).quantize(Decimal(1).scaleb(-lot)), "volume has too many decimals"
        assert (Decimal(p["price"]) / Decimal(tick)) == (Decimal(p["price"]) / Decimal(tick)).to_integral_value(), "price off the tick"
        if vol < omin:
            raise live.KrakenError(["EOrder:Order minimum not met"])
        if p.get("validate") in (True, "true"):
            return {"descr": {"order": f"{p['type']} {p['volume']} {alt} @ {p['ordertype']} {p['price']}"}}
        cl = p.get("cl_ord_id")
        assert cl and len(cl) <= 18 and cl.startswith(live.CL_PREFIX)
        if any(o.get("cl_ord_id") == cl and o["status"] == "open" for o in self.orders.values()):
            raise live.KrakenError(["EOrder:Duplicate order"])
        h = self._holds()
        if p["type"] == "buy" and vol * price * (1 + FEE) > self.bal["ZUSD"] - h["ZUSD"] + 1e-9:
            raise live.KrakenError(["EOrder:Insufficient funds"])
        if p["type"] == "sell" and vol > self.bal[base] - h[base] + 1e-12:
            raise live.KrakenError(["EOrder:Insufficient funds"])
        self.n += 1
        txid = f"O{self.n:05d}-FAKE"
        o = {"txid": txid, "pair": alt, "type": p["type"], "ordertype": p["ordertype"], "vol": vol, "vol_exec": 0.0, "cost": 0.0,
             "fee": 0.0, "price": price, "price_s": p["price"], "status": "open", "opentm": time.time(), "cl_ord_id": cl,
             "tif": p.get("timeinforce", "GTC"), "post": "post" in flags, "reason": None}
        self.orders[txid] = o
        if o["post"] and ((o["type"] == "buy" and price >= self.ask(alt)) or (o["type"] == "sell" and price <= self.bid(alt))):
            o["status"] = "canceled"; o["closetm"] = time.time(); o["reason"] = "Post only order"   # Kraken cancels it: it would take
            self.post_only_cancels += 1
        elif o["ordertype"] == "limit":
            if o["type"] == "buy" and price >= self.ask(alt):
                self._fill(o, self.ask(alt), vol * (self.ioc_fill_fraction if o["tif"] == "IOC" else 1), taker=True)
            elif o["type"] == "sell" and price <= self.bid(alt):
                self._fill(o, self.bid(alt), vol * (self.ioc_fill_fraction if o["tif"] == "IOC" else 1), taker=True)
            if o["tif"] == "IOC" and o["status"] == "open":
                o["status"] = "canceled"; o["closetm"] = time.time(); o["reason"] = "IOC"
        if self.drop_after_add:
            self.drop_after_add = False
            raise live.NetworkError("connection reset")
        return {"txid": [txid], "descr": {"order": f"{p['type']} {p['volume']} {alt} @ {p['ordertype']} {p['price']}"}}

    def move(self, sym, price):
        """The market moves: resting orders fill or trigger."""
        alt = live.altname(sym)
        self.last[alt] = float(price)
        for o in list(self.orders.values()):
            if o["status"] != "open" or o["pair"] != alt:
                continue
            if o["ordertype"] == "limit":
                if o["type"] == "buy" and self.ask(alt) <= o["price"]:
                    self._fill(o, o["price"])
                elif o["type"] == "sell" and self.bid(alt) >= o["price"]:
                    self._fill(o, o["price"])
            elif o["ordertype"] == "stop-loss":
                if o["type"] == "sell" and price <= o["price"]:
                    self._fill(o, self.bid(alt), taker=True)
                elif o["type"] == "buy" and price >= o["price"]:
                    self._fill(o, self.ask(alt), taker=True)

    def cancel(self, txid=None, cl_ord_id=None):
        self.calls.append(("CancelOrder", {"txid": txid, "cl_ord_id": cl_ord_id}))
        for o in self.orders.values():
            if o["status"] == "open" and ((txid and o["txid"] == txid) or (cl_ord_id and o.get("cl_ord_id") == cl_ord_id)):
                o["status"] = "canceled"; o["closetm"] = time.time(); o["reason"] = "User requested"
                return {"count": 1}
        raise live.KrakenError(["EOrder:Unknown order"])

    def query(self, txids):
        return {t: self._info(self.orders[t]) for t in txids if t in self.orders}

    def open_orders(self, cl_ord_id=None):
        self._deny("OpenOrders")
        return {t: self._info(o) for t, o in self.orders.items() if o["status"] == "open" and (cl_ord_id is None or o.get("cl_ord_id") == cl_ord_id)}

    def closed_orders(self, cl_ord_id=None):
        self._deny("ClosedOrders")
        return {t: self._info(o) for t, o in self.orders.items() if o["status"] != "open" and (cl_ord_id is None or o.get("cl_ord_id") == cl_ord_id)}

    def withdraw_check(self, method="WithdrawInfo"):
        if not self.withdraw:
            raise live.KrakenError(["EGeneral:Permission denied"])
        raise live.KrakenError(["EFunding:Unknown withdraw key"])

    # ---------------- test helpers
    def open_list(self, sym=None):
        return [o for o in self.orders.values() if o["status"] == "open" and (sym is None or o["pair"] == live.altname(sym))]

    def fill_resting(self, sym=None, fraction=1.0, side=None):
        """Someone trades against our waiting (maker) orders at their price."""
        n = 0
        for o in list(self.orders.values()):
            if o["status"] != "open" or o["ordertype"] != "limit" or (sym and o["pair"] != live.altname(sym)) or (side and o["type"] != side):
                continue
            self._fill(o, o["price"], (o["vol"] - o["vol_exec"]) * fraction)
            n += 1
        return n

    def set_bars(self, sym, closes, end_ts=None, dv=1e6, ranges=0.04, vols=None):
        """Daily bars ending with yesterday's close (plus today's bar in progress). closes: oldest first."""
        alt = live.altname(sym)
        day = 86400
        end_ts = end_ts or time.time()
        today0 = int(end_ts // day) * day
        rows = []
        n = len(closes)
        for i, c in enumerate(closes):
            ts = today0 - (n - i) * day
            v = (vols[i] if vols else dv) / c
            rows.append([ts, str(c), str(c * (1 + ranges / 2)), str(c * (1 - ranges / 2)), str(c), str(c), str(v), 100])
        rows.append([today0, str(closes[-1]), str(closes[-1]), str(closes[-1]), str(closes[-1]), str(closes[-1]), "0", 1])
        self.ohlc[alt] = rows
