#!/usr/bin/env python3
"""Tideline live trading on Kraken (Bluegill Labs).

Trades your real Kraken account: Claude's plan from the paper challenge, plus the autopilot's rules
(autopilot.py: exits that hold through noise, momentum buys, news-theme buys, the circuit breaker).

  * Two modes. APPROVE: every new buy waits for your OK. AUTO (you switch it on yourself by typing AUTO):
    orders go out on their own, inside the hard limits below.
  * Always automatic, whatever the mode: exits (hard stops resting on Kraken, soft stops on daily closes,
    trailing, a third sold at +50%), recovery buys, and the rest of an order that only partly filled.
  * Orders that aren't urgent go out as "maker" orders that wait on the order book: Kraken's lower fee and no
    paying across the spread. They follow the price for a while, then the rest goes out as a capped quick order.
    Momentum and theme buys never chase past a set price. Stops and stop-outs are always quick orders.
  * Hard limits checked before every buy: total budget, per order, per day (buy-now orders), $1,400 per
    non-core coin of Claude's plan, momentum/theme limits, spot only (no margin, no leverage).
  * Dip orders stay "armed" on this PC and only go to Kraken when the price comes within 8%, so they don't tie
    up cash. Recovery (stop-buy) orders fire from this PC when the price gets there.
  * The Kraken key must NOT be able to withdraw money. Setup refuses a key that can.
  * Stocks can't be traded through Kraken's API here, so stock orders show up as manual steps.
  * Every fill goes into data/live_trades.csv (for taxes). Phone alerts through the free ntfy app are optional.

Commands (run from the tideline folder):
  python live.py setup               enter and check your Kraken key (typed into this window, hidden)
  python live.py test-order          buy $10 of Bitcoin to prove everything works
  python live.py start               load Claude's plan; in APPROVE mode every buy then waits for your OK
  python live.py mode auto|approve   switch modes (auto asks you to type AUTO)
  python live.py status
  python live.py approve all|ID [ID ...]
  python live.py reject ID [ID ...]
  python live.py pause               pause BUYING; stop-losses stay on Kraken and exits keep working
  python live.py resume
  python live.py cancel-buys         take every waiting buy off Kraken (stops untouched)
  python live.py kill                EMERGENCY: cancel every Tideline order on Kraken, STOP-LOSSES TOO, back to APPROVE
  python live.py reset-breaker       allow new buys again after the circuit breaker
  python live.py alerts on|off       phone alerts through the ntfy app
  python live.py scan                run the daily momentum scan now (takes a few minutes)
  python live.py news                read the news feeds and show which themes are hot
  python live.py sync                one update pass (the dashboard does this every minute)
  python live.py done ID | skip ID   mark a manual stock step as done or skipped
  python live.py forget-key          delete the saved key from this PC
"""
import argparse, base64, csv, getpass, hashlib, hmac, json, os, sys, threading, time, urllib.error, urllib.parse, urllib.request
import datetime as dt
from decimal import Decimal, ROUND_DOWN, ROUND_UP, ROUND_HALF_UP

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import challenge as C  # noqa: E402
import autopilot as A  # noqa: E402

LIVE_PATH = os.path.join(HERE, "data", "live.json")
SECRETS = os.path.join(HERE, "data", "secrets")
KEY_PATH = os.path.join(SECRETS, "kraken_key.json")
NONCE_PATH = os.path.join(SECRETS, "nonce.txt")
PASTE_PATH = os.path.join(SECRETS, "paste_here.txt")
API = "https://api.kraken.com"
CL_PREFIX = "tl"                      # every Tideline order on Kraken has a client id starting with this
CORE = {"BTC", "ETH", "SOL"}
OPEN_STATES = ("sent", "placed", "partial")
WAITING = ("awaiting_approval", "approved")
DONE_STATES = ("filled", "cancelled", "rejected", "expired", "error", "done (manual)", "skipped")
# Example limits for this published copy; a real install sets its own in config.json -> live.
DEFAULTS = {"budget_usd": 14000.0, "scale": 1.0, "per_order_max_usd": 4000.0, "per_day_max_usd": 10000.0,
            "noncore_max_usd": 1400.0, "slippage_pct": 0.5, "test_order_usd": 10.0,
            "allow": ["BTC", "ETH", "SOL", "ZEC", "HYPE", "STRK", "ALGO", "NEAR", "TAO"],
            "maker_first": True, "maker_patience_s": 600, "reprice_s": 90, "arm_pct": 8.0,
            "ntfy_server": "https://ntfy.sh", "heartbeat_url": ""}
FEE_FALLBACK = {"taker": 0.008, "maker": 0.004}
FLAT = 1e-9                                                # quantities are kept to 10 decimals; below this a coin is gone             # Kraken Pro's starting tier; read from your account every 6 hours
PAUSED = "buying paused"
MAINT_FLAG = "MAINTENANCE"                                     # data/MAINTENANCE: the installer is working; no trading pass
UNKNOWN_AFTER_S = 120                                       # not on Kraken's lists this long after sending: unknown
UNSURE = ("rate limit", "eservice:unavailable", "eservice:busy", "temporary lockout", "deadline elapsed")   # may or may not have landed
REFUSED = ("eorder:", "eapi:", "equery:", "egeneral:invalid", "egeneral:permission")   # Kraken definitely didn't take it


def _surely_refused(e):
    """Only errors that clearly mean 'not placed' count as a refusal; anything else (e.g. an internal error) may
    have landed, so the order stays 'sent' and is looked up by its client id (D-021)."""
    return all(any(x.lower().startswith(p) for p in REFUSED) for x in e.errors) and not any(e.has(u) for u in UNSURE)
_PAIRS_CACHE = {"ts": 0.0, "all": None}
_NONCE_LOCK = threading.Lock()
_PING = {"ts": 0.0}
_BARS = {}


class SetupError(Exception):
    pass


class KrakenError(Exception):
    def __init__(self, errors):
        self.errors = [str(e) for e in (errors if isinstance(errors, (list, tuple)) else [errors])]
        super().__init__("; ".join(self.errors))

    def has(self, text):
        return any(text.lower() in e.lower() for e in self.errors)


class NetworkError(Exception):
    pass


def settings():
    s = dict(DEFAULTS)
    s.update(C.config().get("live", {}))
    return s


def now_ts():
    return int(time.time())


def money(x):
    return C.money(x)


def altname(sym):
    return {"BTC": "XBTUSD", "XBT": "XBTUSD", "DOGE": "XDGUSD"}.get(sym, f"{sym}USD")


def side_path(path, name):
    """Files that live next to the live ledger (so tests can use a temporary folder)."""
    return os.path.join(os.path.dirname(os.path.abspath(path or LIVE_PATH)), name)


def fee_rate(L, kind):
    v = (L.get("fees") or {}).get(kind)
    return FEE_FALLBACK[kind] if v is None else float(v)          # a real 0% fee is not "missing"


# ---------------------------------------------------------------- numbers in Kraken's format
def floor_to(x, decimals):
    return float(Decimal(str(x)).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_DOWN))


def fmt_vol(x, decimals):
    return format(Decimal(str(x)).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_DOWN), "f")


def round_tick(x, tick, mode):
    t = Decimal(str(tick))
    return (Decimal(str(x)) / t).to_integral_value(rounding=mode) * t


def fmt_price(v, info):
    q = Decimal(1).scaleb(-info["pair_decimals"])
    return format(Decimal(str(v)).quantize(q, rounding=ROUND_HALF_UP).normalize(), "f")


# ---------------------------------------------------------------- the saved key (Windows-locked)
def _dpapi(data, protect):
    """Windows DPAPI: only this Windows account on this PC can unlock what it locks."""
    import ctypes
    from ctypes import wintypes

    class BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = BLOB()
    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    if protect:
        ok = crypt32.CryptProtectData(ctypes.byref(blob_in), "Tideline Kraken key", None, None, None, 0x1, ctypes.byref(blob_out))
    else:
        ok = crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out))
    if not ok:
        raise SetupError("Windows could not %s the saved key (error %d)." % ("lock" if protect else "unlock", ctypes.GetLastError()))
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def save_key(api_key, api_secret, path=None):
    path = path or KEY_PATH
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.name == "nt":
        enc = lambda s: base64.b64encode(_dpapi(s.encode(), True)).decode()
        rec = {"protected": "windows", "key": enc(api_key), "secret": enc(api_secret)}
    elif os.environ.get("TIDELINE_TEST"):   # tests on non-Windows machines only: NOT encryption
        enc = lambda s: base64.b64encode(s.encode()).decode()
        rec = {"protected": "none (tests only)", "key": enc(api_key), "secret": enc(api_secret)}
    else:
        raise SetupError("This computer has no supported way to lock the key (Windows DPAPI). Tideline won't store a "
                         "Kraken key unencrypted. See docs/POLICIES.md before running it anywhere but your Windows PC.")
    rec["saved_ts"] = now_ts()
    C.save(rec, path)


def load_key(path=None):
    rec = C.load(path or KEY_PATH)
    if not rec:
        return None
    raw = lambda s: base64.b64decode(s)
    if rec.get("protected") == "windows":
        return _dpapi(raw(rec["key"]), False).decode(), _dpapi(raw(rec["secret"]), False).decode()
    if not os.environ.get("TIDELINE_TEST"):
        raise SetupError("The saved key isn't locked by Windows. Delete it and run LIVE_SETUP.cmd on your Windows PC.")
    return raw(rec["key"]).decode(), raw(rec["secret"]).decode()


def forget_key(path=None):
    path = path or KEY_PATH
    if os.path.exists(path):
        os.remove(path)
        return True
    return False


# ---------------------------------------------------------------- Kraken REST client
def sign(uri_path, postdata, nonce, secret_b64):
    """Kraken API-Sign: HMAC-SHA512 of (URI path + SHA256(nonce + POST data)), keyed with the decoded private key."""
    digest = hashlib.sha256((str(nonce) + postdata).encode()).digest()
    mac = hmac.new(base64.b64decode(secret_b64), uri_path.encode() + digest, hashlib.sha512)
    return base64.b64encode(mac.digest()).decode()


class Kraken:
    def __init__(self, key, secret, timeout=15, nonce_path=None, pause=0.4):
        self.key, self.secret, self.timeout, self.pause = key, secret, timeout, pause
        self.nonce_path = nonce_path or NONCE_PATH

    def _nonce(self):
        with _NONCE_LOCK:                                  # one signer at a time in this process
            last = 0
            try:
                with open(self.nonce_path) as f:
                    last = int(f.read().strip() or 0)
            except (OSError, ValueError):
                pass
            n = max(time.time_ns() // 1000, last + 1)       # microseconds; always increases, even if the clock steps back
            os.makedirs(os.path.dirname(self.nonce_path), exist_ok=True)
            tmp = self.nonce_path + ".tmp"
            with open(tmp, "w") as f:
                f.write(str(n)); f.flush(); os.fsync(f.fileno())
            for i in range(40):
                try:
                    os.replace(tmp, self.nonce_path)
                    break
                except PermissionError:
                    time.sleep(0.05)
            return n

    def _call(self, req):
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                j = json.load(r)
        except urllib.error.HTTPError as e:
            raise NetworkError(f"Kraken answered HTTP {e.code}")
        except Exception as e:
            raise NetworkError(f"could not reach Kraken ({e})")
        if j.get("error"):
            raise KrakenError(j["error"])
        return j.get("result", {})

    def public(self, method, **params):
        q = urllib.parse.urlencode(params)
        url = f"{API}/0/public/{method}" + (f"?{q}" if q else "")
        return self._call(urllib.request.Request(url, headers={"User-Agent": "Tideline/1.0"}))

    def private(self, method, **params):
        path = f"/0/private/{method}"
        data = {"nonce": self._nonce()}
        data.update({k: (str(v).lower() if isinstance(v, bool) else v) for k, v in params.items() if v is not None})
        body = urllib.parse.urlencode(data)
        headers = {"API-Key": self.key, "API-Sign": sign(path, body, data["nonce"], self.secret),
                   "Content-Type": "application/x-www-form-urlencoded; charset=utf-8", "User-Agent": "Tideline/1.0"}
        try:
            return self._call(urllib.request.Request(API + path, data=body.encode(), headers=headers, method="POST"))
        finally:
            if self.pause:
                time.sleep(self.pause)

    # -- convenience wrappers used by the engine (the test fake has the same methods)
    def pairs(self, syms):
        """Kraken's trading rules for these coins (all pairs are read at most every 30 minutes, so an unknown
        coin can never break a pass)."""
        if not _PAIRS_CACHE["all"] or time.time() - _PAIRS_CACHE["ts"] > 1800:
            res = self.public("AssetPairs")
            allp = {}
            for pid, i in res.items():
                pd = int(i.get("pair_decimals", 2))
                allp[i.get("altname", pid)] = {"id": pid, "base": i.get("base"), "lot_decimals": int(i.get("lot_decimals", 8)),
                                               "pair_decimals": pd, "tick": i.get("tick_size") or ("1e-%d" % pd),
                                               "ordermin": float(i.get("ordermin") or 0), "costmin": float(i.get("costmin") or 0),
                                               "status": i.get("status", "online")}
            _PAIRS_CACHE.update(ts=time.time(), all=allp)
        want = {altname(s) for s in syms}
        return {alt: v for alt, v in _PAIRS_CACHE["all"].items() if alt in want}

    def ticker(self, pairs_info):
        if not pairs_info:
            return {}
        ids = {v["id"]: alt for alt, v in pairs_info.items()}
        res = self.public("Ticker", pair=",".join(sorted(pairs_info)))
        out = {}
        for pid, t in res.items():
            last = float(t["c"][0])
            out[ids.get(pid, pid)] = {"ask": float(t["a"][0]), "bid": float(t["b"][0]), "last": last,
                                      "dv24": float(t["v"][1]) * float(t["p"][1]) if t.get("v") and t.get("p") else 0.0}
        return out

    def balances(self):
        res = self.private("BalanceEx")
        return {a: {"balance": float(v.get("balance", 0) or 0), "hold": float(v.get("hold_trade", 0) or 0)} for a, v in res.items()}

    def fees(self):
        """Your current fee tier (percent from Kraken -> fractions) and 30-day volume."""
        res = self.private("TradeVolume", pair="XBTUSD")
        f = next(iter((res.get("fees") or {}).values()), {})
        fm = next(iter((res.get("fees_maker") or {}).values()), {})
        num = lambda x: float(x) if x not in (None, "") else None
        return {"taker": (num(f.get("fee")) or FEE_FALLBACK["taker"] * 100) / 100,
                "maker": (num(fm.get("fee")) or FEE_FALLBACK["maker"] * 100) / 100,
                "volume30": num(res.get("volume")) or 0.0,
                "next_taker": (num(f.get("nextfee")) / 100) if num(f.get("nextfee")) else None,
                "next_maker": (num(fm.get("nextfee")) / 100) if num(fm.get("nextfee")) else None,
                "next_volume": num(f.get("nextvolume"))}

    def add_order(self, **p):
        return self.private("AddOrder", **p)

    def cancel(self, txid=None, cl_ord_id=None):
        return self.private("CancelOrder", txid=txid, cl_ord_id=cl_ord_id)

    def query(self, txids):
        out, txids = {}, list(txids)
        for i in range(0, len(txids), 50):
            out.update(self.private("QueryOrders", txid=",".join(txids[i:i + 50])))
        return out

    def open_orders(self, cl_ord_id=None):
        return self.private("OpenOrders", cl_ord_id=cl_ord_id).get("open", {})

    def closed_orders(self, cl_ord_id=None):
        return self.private("ClosedOrders", cl_ord_id=cl_ord_id).get("closed", {})

    def withdraw_check(self, method="WithdrawInfo"):
        if method == "WithdrawInfo":
            return self.private("WithdrawInfo", asset="XBT", key="tideline-permission-check", amount="0.001")
        return self.private(method)


def client_from_key(path=None):
    k = load_key(path)
    return Kraken(*k) if k else None


# ---------------------------------------------------------------- the live ledger (data/live.json)
def new_live(budget=None, scale=None):
    s = settings()
    return migrate({"version": 2, "enabled": False, "budget_usd": float(budget or s["budget_usd"]), "scale": float(scale or s["scale"]),
                    "started_ts": None, "test": None, "orders": [], "events": [], "exits": {}, "prices": {}, "kraken_usd": None,
                    "last_sync": None})


def migrate(L):
    """Older ledgers get the fields this version uses; nothing already there changes."""
    if not L:
        return L
    L.setdefault("mode", "approve")
    L.setdefault("outbox", [])
    L.setdefault("exits", {})
    L.setdefault("last_exit_ts", {})
    if "fill_log" not in L:                       # put fills from before this version into the trade log once
        L["fill_log"], L["fill_n"], L["csv_n"] = [], 0, 0
        for r in sorted((r for r in L.get("orders", []) if r.get("filled_qty", 0) > 0), key=lambda r: r.get("filled_ts") or r["created_ts"]):
            record_fill(L, r, r["filled_qty"], r["filled_cost"], r["fee"], r.get("filled_ts") or r["created_ts"])
    L["version"] = 2
    return L


def load_live(path=None):
    return migrate(C.load(path or LIVE_PATH))


def save_live(L, path=None):
    C.save(L, path or LIVE_PATH)


def log(L, text, ts=None):
    L["events"].append({"ts": ts or now_ts(), "text": text})
    del L["events"][:-400]


def notify(L, title, body="", urgent=False):
    """Queued for your phone (sent only if alerts are on)."""
    L.setdefault("outbox", []).append({"ts": now_ts(), "title": title[:120], "body": body[:600], "urgent": bool(urgent)})
    del L["outbox"][:-40]


def record_fill(L, r, qty, cost, fee, ts):
    L["fill_n"] = L.get("fill_n", 0) + 1
    if not r.get("first_fill_n"):
        r["first_fill_n"] = L["fill_n"]            # fills are always counted in the order they happened
    L.setdefault("fill_log", []).append({
        "n": L["fill_n"], "ts": float(ts), "id": r["id"], "book": r.get("book") or "plan", "kind": r.get("kind"), "side": r["side"],
        "sym": r["sym"], "qty": qty, "price": cost / qty if qty else 0.0, "cost": cost, "fee": fee, "txid": r.get("txid") or "",
        "reason": (r.get("reason") or "")[:200]})


def write_csv(L, path):
    """Writes data/live_trades.csv (every Tideline trade, for taxes) from the permanent fill journal. The whole file is
    rebuilt and swapped in, so a crash part-way can never leave duplicate or missing rows."""
    log_ = L.get("fill_log", [])
    new = [f for f in log_ if f["n"] > L.get("csv_n", 0)]
    if not new and os.path.exists(path):
        return 0
    rows = sorted(log_, key=lambda f: f["n"])
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["date_utc", "time_utc", "side", "coin", "quantity", "price_usd", "cost_usd", "fee_usd",
                    "net_usd", "tideline_id", "book", "kind", "kraken_order", "reason"])
        for f in rows:
            t = dt.datetime.fromtimestamp(f["ts"], dt.timezone.utc)
            net = -(f["cost"] + f["fee"]) if f["side"] == "buy" else f["cost"] - f["fee"]
            w.writerow([t.date().isoformat(), t.strftime("%H:%M:%S"), f["side"], f["sym"], f"{f['qty']:.10g}", f"{f['price']:.10g}",
                        f"{f['cost']:.2f}", f"{f['fee']:.4f}", f"{net:.2f}", f["id"], f["book"], f["kind"], f["txid"], f["reason"]])
    for i in range(40):
        try:
            os.replace(tmp, path)
            break
        except PermissionError:                    # Windows: the file is open in Excel or a viewer this instant
            time.sleep(0.05)
    else:
        raise OSError(f"{path} is open in another program")
    L["csv_n"] = rows[-1]["n"] if rows else 0
    return len(new)


def flush_alerts(L, s, opener=None):
    """Sends queued alerts to your phone through ntfy (only if you switched alerts on)."""
    topic = (L.get("alerts") or {}).get("topic")
    if not (L.get("alerts") or {}).get("on") or not topic:
        L["outbox"] = []
        return 0
    opener = opener or urllib.request.urlopen
    sent = 0
    for item in list(L.get("outbox", [])):
        if now_ts() - item["ts"] > 6 * 3600:
            L["outbox"].remove(item); continue
        req = urllib.request.Request(f"{s['ntfy_server'].rstrip('/')}/{topic}", data=item["body"].encode("utf-8"), method="POST",
                                     headers={"Title": item["title"].encode("ascii", "replace").decode(),
                                              "Priority": "5" if item["urgent"] else "3", "Tags": "chart_with_upwards_trend"})
        try:
            with opener(req, timeout=8):
                pass
        except Exception:
            break                                   # try again next pass
        L["outbox"].remove(item); sent += 1
    return sent


def new_rec(L, **kw):
    have = {r["id"] for r in L["orders"]}
    while True:
        rid = "lv-" + os.urandom(3).hex()
        if rid not in have:
            break
    r = {"id": rid, "created_ts": now_ts(), "status": "awaiting_approval", "filled_qty": 0.0, "filled_cost": 0.0, "fee": 0.0,
         "attempts": 0, "paper_id": None, "price": None, "usd": None, "qty": None, "note": "", "kind": "plan", "book": "plan"}
    r.update(kw)
    L["orders"].append(r)
    return r


def describe(r):
    sym, how, p = r["sym"], r.get("how"), r.get("price")
    if r["side"] == "buy":
        what = f"Buy {money(r['usd'])} {sym}" if r.get("usd") is not None else f"Buy {sym}"
        cond = ("now" if how == "now" else f"if it drops to {C.px(p)}" if how == "limit" and p
                else f"if it climbs to {C.px(p)}" if how == "stop" and p else "")
    else:
        q = r.get("qty")
        amt = ("all" if q == "all" else "half" if q == "50%" else "a third" if isinstance(q, str) and q.startswith("33.3")
               else (q if isinstance(q, str) else f"{q:g}"))
        what = f"Sell {amt} {sym}"
        cond = ("now" if how == "now" else f"at {C.px(p)}" if how == "limit" and p
                else f"if it falls to {C.px(p)}" if how == "stop" and p else "")
    if r.get("venue"):
        cond = "at market" if how == "now" else cond
        cond += f" at {r['venue']}"
    s = f"{what} {cond}".strip()
    if r.get("active_ts") and r["active_ts"] > now_ts():
        s += f", starting {C.short_date(r['active_ts'])}"
    if r.get("expires_ts"):
        s += f", until {C.short_date(r['expires_ts'])}"
    return s


def positions(L):
    """Coins bought by Tideline (never anything else in your account), with what they cost including fees.
    Rebuilt from every individual fill in the order it happened (the permanent fill journal), so a sale between two
    parts of a buy is costed correctly. A position that sells out and is bought again is a new generation (D-020).
    'book' is who opened the position: Claude's plan, the momentum scan or a news theme."""
    fills = [dict(f) for f in L.get("fill_log", [])]
    logged = {}
    for f in fills:
        logged[f["id"]] = logged.get(f["id"], 0.0) + f["qty"]
    for r in L["orders"]:                               # fills older than the journal (very old ledgers): one entry each
        miss = round(r.get("filled_qty", 0.0) - logged.get(r["id"], 0.0), 10)
        if miss > FLAT and r.get("filled_qty", 0) > 0:
            share = miss / r["filled_qty"]
            fills.append({"n": r.get("first_fill_n") or 0, "ts": float(r.get("filled_ts") or r["created_ts"]), "id": r["id"],
                          "book": r.get("book") or "plan", "side": r["side"], "sym": r["sym"], "qty": miss,
                          "cost": r["filled_cost"] * share, "fee": r["fee"] * share})
    pos = {}
    mins = L.get("min_qty") or {}
    for f in sorted(fills, key=lambda f: (f.get("n") or 0, f.get("ts") or 0.0)):
        p = pos.setdefault(f["sym"], {"qty": 0.0, "cost": 0.0, "book": None, "gen": None})
        q = f["qty"]
        if f["side"] == "buy":
            if abs(p["qty"]) <= FLAT:                      # a new position: new generation, fresh stops (D-020)
                p.update(qty=0.0, cost=0.0, book=f.get("book") or "plan", gen=f["n"] or f["id"])
            elif p["qty"] < (mins.get(f["sym"]) or 0.0):   # only a sliver below Kraken's minimum was left: also new (R4)
                p.update(book=f.get("book") or "plan", gen=f["n"] or f["id"])
            p["qty"] = round(p["qty"] + q, 10); p["cost"] += f["cost"] + f["fee"]
        else:
            if p["qty"] > 0:
                p["cost"] *= max(0.0, 1 - min(1.0, q / p["qty"]))
            p["qty"] = round(p["qty"] - q, 10)
    out = {s: p for s, p in pos.items() if p["qty"] > FLAT}
    for s, p in out.items():
        p["dust"] = p["qty"] < (mins.get(s) or 0.0)       # too small to sell on Kraken: treated as closed (R4)
    return out


def spent(L):
    """Dollars that went out on purchases, minus dollars that came back from sales."""
    tot = 0.0
    for r in L["orders"]:
        if r.get("filled_qty", 0) > 0:
            tot += (r["filled_cost"] + r["fee"]) if r["side"] == "buy" else -(r["filled_cost"] - r["fee"])
    return tot


def _left_usd(r):
    return max(0.0, float(r.get("usd") or 0) - r.get("filled_cost", 0.0) - r.get("fee", 0.0))


def reserved(L, sym=None):
    """Dollars held by Tideline buy orders sitting on Kraken."""
    return sum(_left_usd(r) for r in L["orders"] if r["side"] == "buy" and r["status"] in OPEN_STATES and (sym is None or r["sym"] == sym))


def now_spent_today(L):
    today = dt.date.today()
    tot = 0.0
    for r in L["orders"]:
        if r["side"] == "buy" and r.get("first_now_ts") and dt.date.fromtimestamp(r["first_now_ts"]) == today:
            spent_ = r.get("filled_cost", 0.0) + r.get("fee", 0.0)
            tot += spent_ if r["status"] in ("rejected", "error", "cancelled", "expired") else max(float(r.get("usd") or 0), spent_)
    return tot


def pnl(L):
    prices = L.get("prices", {})
    value = sum(p["qty"] * prices.get(sym, p["cost"] / p["qty"]) for sym, p in positions(L).items())
    return value - spent(L)


# ---------------------------------------------------------------- following Claude's plan
def make_mirror(L, o, P, new_buys=None):
    base = dict(paper_id=o["id"], sym=o["sym"], side=o["side"], expires_ts=o.get("expires_ts"), active_ts=o.get("active_ts"),
                reason=o["reason"], kind="plan", book="plan")
    price = o.get("limit") or o.get("stop")
    how = {"market": "now", "limit": "limit", "stop": "stop"}[o["type"]]
    usd = round(o["usd"] * L["scale"], 2) if o["side"] == "buy" else None
    qty = None
    if o["side"] == "sell":
        qty = o["qty"]
        if not isinstance(qty, str):                    # a paper quantity -> the same share of Tideline's position
            _, ppos, _ = C.state(P)
            held = ppos.get(C.key(o), {}).get("qty", 0)
            if o["status"] == "filled":                 # already sold in the paper: its position is smaller now
                held += float(qty)
            qty = "all" if not held else f"{min(100.0, float(qty) / held * 100):.4f}%"
    if o["kind"] == "stock":
        return new_rec(L, status="manual", how=how, price=price, usd=usd, qty=qty, venue="your broker", **base)
    wait_for = None
    if o["side"] == "sell" and o["sym"] not in positions(L):
        wait_for = list((new_buys or {}).get(o["sym"], [])) + [         # placed with it, or a catch-up buy of the very
            x["id"] for x in L["orders"] if x["sym"] == o["sym"] and x["side"] == "buy" and x.get("kind") == "catchup"   # position
            and x["status"] in ("awaiting_approval",) + WAITING + OPEN_STATES]                                        # it protects
        if not wait_for:                                # no position and no buy placed with it: nothing for it to sell (C2, V7)
            return new_rec(L, status="cancelled", how=how, price=price, qty=qty, closed_ts=now_ts(),
                           note=f"nothing to sell: Tideline holds no {o['sym']}", **base)
    status, by, at = "awaiting_approval", None, None
    parent = None
    if o.get("origin") == "sweep":
        parent = next((r for r in L["orders"] if r.get("paper_id") == o.get("swept_from")), None)
        if parent and parent.get("approved_ts") and not _revoked(parent):
            status, by, at = "approved", "rule: recovery trigger (you approved the dip order it replaces)", now_ts()
        if parent and usd is not None:                  # only what the dip order was still allowed to spend
            usd = round(min(usd, _authorized_left(parent)), 2)
            if usd < 5 and parent["status"] in DONE_STATES:
                return new_rec(L, status="cancelled", how=how, price=price, usd=usd, qty=qty, closed_ts=now_ts(),
                               note="the dip order it replaces already bought these dollars", **base)
    if status != "approved" and L.get("mode") == "auto" and settings().get("auto_new_plan_orders", False):
        status, by, at = "approved", "auto mode", now_ts()           # off by default: new ideas from Claude wait for the owner (D-019)
    r = new_rec(L, status=status, approved_by=by, approved_ts=at, how=how, price=price, usd=usd, qty=qty, **base)
    if wait_for:
        r["wait_for"] = wait_for                        # a stop placed with its buy: kept until that buy is done (R3)
    if parent is not None:
        r["parent_id"] = parent["id"]                   # waits until the dip order is off Kraken, then re-sizes (P0-06)
    return r


def sell_armed(r, t):
    """A plan sell waiting for its price: a take-profit while the bid is under its level, or a stop while the price is
    above it, partly filled or not. While armed it is NOT a sale going out, so the stop-loss keeps covering the coins
    (D-020, V1). The autopilot's own exits never arm."""
    if r["side"] != "sell" or r.get("kind") in ("exit-hard", "exit-stop", "exit-tp") or not t:
        return False
    lvl = r.get("price")
    if not lvl:
        return False
    if r.get("how") == "limit":
        return t.get("bid", 0.0) < float(lvl)
    if r.get("how") == "stop":
        return t.get("last", float("inf")) > float(lvl)
    return False


def pending_buy(L, sym):
    return any(x["sym"] == sym and x["side"] == "buy" and x["status"] in ("awaiting_approval",) + WAITING + OPEN_STATES
               and not x.get("venue") for x in L["orders"])


def waits_for_its_buy(L, r):
    """A sell placed together with its buy (R3) keeps waiting while THAT buy is still on its way, and only then (V7)."""
    ids = set(r.get("wait_for") or ())
    return bool(ids) and any(x["id"] in ids and x["status"] in ("awaiting_approval",) + WAITING + OPEN_STATES for x in L["orders"])


def _revoked(r):
    """An approval that no longer stands: you cancelled or rejected the order, Kraken refused it, or it lapsed."""
    if r["status"] in ("rejected", "expired", "error"):
        return True
    return r["status"] == "cancelled" and "in Claude's plan" not in (r.get("note") or "")


def _authorized_left(r):
    """Dollars an approved buy may still spend: its approved amount minus what it already bought, fees included."""
    return max(0.0, float(r.get("usd") or 0) - r.get("filled_cost", 0.0) - r.get("fee", 0.0))


def mirror(L, P, now):
    """Copy new orders from Claude's plan and drop the ones Claude cancelled."""
    by_paper = {}
    for r in L["orders"]:
        if r.get("paper_id"):
            by_paper.setdefault(r["paper_id"], r)
    new_buys = {}
    for o in sorted(P.get("orders", []), key=lambda o: o["side"] != "buy"):   # buys first: a stop placed with its buy waits for it (R3)
        if o.get("origin") == "rule":                   # exits are managed here from your real fills
            continue
        r = by_paper.get(o["id"])
        if r is None:
            if o["status"] == "open" or (o["status"] == "filled" and o["fill"]["ts"] >= L["started_ts"]):
                r = make_mirror(L, o, P, new_buys)
                if r["side"] == "buy" and r["status"] not in DONE_STATES:
                    new_buys.setdefault(r["sym"], []).append(r["id"])
                tail = ("" if r["status"] == "manual" else f" (not needed: {r.get('note')})" if r["status"] == "cancelled"
                        else " (approved: auto mode)" if r.get("approved_by") == "auto mode"
                        else " (approved by your recovery rule)" if r["status"] == "approved" else " (waiting for your OK)")
                log(L, f"New from Claude's plan: {describe(r)}{tail}")
                if r["status"] == "awaiting_approval":
                    notify(L, "Tideline: a new order needs your OK", describe(r))
        elif o["status"] in ("cancelled", "expired", "rejected"):
            if r["status"] in WAITING + ("manual",):
                r.update(status="cancelled", note=f"{o['status']} in Claude's plan", closed_ts=now)
                log(L, f"Dropped: {describe(r)} ({o['status']} in Claude's plan)")
            elif r["status"] in OPEN_STATES and not r.get("cancel_wanted"):
                r["cancel_wanted"] = f"{o['status']} in Claude's plan"


def expire(L, now):
    for r in L["orders"]:
        if r.get("expires_ts") and r["expires_ts"] < now:
            if r["status"] in WAITING + ("manual",):
                _finish(L, r, now, "expired", expired=True)
            elif r["status"] in OPEN_STATES and not r.get("cancel_wanted"):
                r["cancel_wanted"] = "expired"


# ---------------------------------------------------------------- reading Kraken back
def _meaningful_rest(r):
    if r["side"] == "buy":
        return _left_usd(r) >= max(5.0, 0.02 * float(r.get("usd") or 0))
    tq = r.get("target_qty")
    return tq is None or tq - r.get("filled_qty", 0.0) > 1e-12


def _finish(L, r, now, note=None, expired=False):
    filled = r.get("filled_qty", 0) > 0
    r["status"] = "filled" if filled else ("expired" if expired else "cancelled")
    r["closed_ts"] = now
    if note:
        r["note"] = note
    for x in ("cancel_wanted", "requeue", "next_leg"):
        r.pop(x, None)
    if filled and r.get("kind") != "test":
        verb = "Bought" if r["side"] == "buy" else "Sold"
        amt = r["filled_cost"] + (r["fee"] if r["side"] == "buy" else -r["fee"])
        notify(L, f"{verb} {r['sym']}: {money(amt)}", f"{r['filled_qty']:g} {r['sym']} at about {C.px(r['avg_price'])}. "
               f"{r.get('reason', '')}", urgent=r.get("kind") in ("exit-stop", "exit-hard"))


def _fold(r):
    """This Kraken order (leg) is over: its fills are already in the totals; clear it so the next leg can go."""
    r["prev"] = {"qty": r.get("filled_qty", 0.0), "cost": r.get("filled_cost", 0.0), "fee": r.get("fee", 0.0)}
    r["txid"] = None
    r["cl_ord_id"] = None


def _requeue(L, r, why, now):
    if not _meaningful_rest(r):
        return _finish(L, r, now, "done (the rest was too small to send)")
    r.update(status="approved", next_leg={"taker": "taker", "reprice": "maker", "maker": "maker", "unarm": None}[why])
    r.pop("cancel_wanted", None)
    if why == "taker" and r.get("leg") == "maker":
        log(L, f"{r['sym']}: the waiting order didn't fill in time; sending the rest as a quick order (capped).")
    elif why == "unarm":
        r["note"] = "armed again: the price moved well away"
        log(L, f"{r['sym']}: price moved well away from {C.px(r.get('price'))}; order taken off Kraken and armed again on this PC.")


def apply_info(L, r, info, now, seen=None):
    """Reads one Kraken order (the current leg of a Tideline order) back into the record. A fill of an order that is
    still open is timed when Tideline saw it (Kraken gives no time for it), never earlier (R6)."""
    prev = r.get("prev") or {"qty": 0.0, "cost": 0.0, "fee": 0.0}
    before = (r.get("filled_qty", 0.0), r.get("filled_cost", 0.0), r.get("fee", 0.0))
    lq, lc, lf = (float(info.get(x) or 0) for x in ("vol_exec", "cost", "fee"))
    r["filled_qty"], r["filled_cost"], r["fee"] = round(prev["qty"] + lq, 10), prev["cost"] + lc, prev["fee"] + lf
    if r["filled_qty"] > 0:
        r["avg_price"] = r["filled_cost"] / r["filled_qty"]
        if not r.get("filled_ts"):
            r["filled_ts"] = float(info.get("closetm") or 0) or now      # Kraken's own time, to 1/10,000 s
    dq = r["filled_qty"] - before[0]
    if dq > 1e-12:
        dc, df = r["filled_cost"] - before[1], r["fee"] - before[2]
        log(L, f"{'Bought' if r['side'] == 'buy' else 'Sold'} {dq:g} {r['sym']} at about {C.px(dc / dq)} ({describe(r)})")
        record_fill(L, r, dq, dc, df, _kraken_time(info, seen or (time.time() + (L.get("clock_offset") or 0.0))))
    st = info.get("status")
    if st in ("open", "pending"):
        r["status"] = "partial" if r["filled_qty"] > 0 else "placed"
        return
    if st == "closed":
        return _finish(L, r, now)
    if st not in ("canceled", "expired"):
        return
    why = str(info.get("reason") or "")
    _fold(r)
    if r.get("cancel_wanted") == PAUSED:            # taken off for the pause: waits on this PC until you resume
        r.pop("cancel_wanted", None)
        r.update(status="approved", note="off Kraken while buying is paused; goes back when you resume")
        r.pop("next_leg", None)
        return
    if r.get("cancel_wanted"):
        w = r["cancel_wanted"]
        return _finish(L, r, now, (f"partly filled, rest cancelled ({w})" if r["filled_qty"] > 0 else w), expired=(w == "expired"))
    if r.get("requeue"):
        return _requeue(L, r, r.pop("requeue"), now)
    if "post only" in why.lower():
        r["post_bounces"] = r.get("post_bounces", 0) + 1
        r["not_before"] = now + 1                      # the price it used is stale: post again on the next pass
        return _requeue(L, r, "taker" if r["post_bounces"] >= 5 else "reprice", now)
    if r.get("leg") == "taker" and _meaningful_rest(r) and r.get("legs", 0) < 40:
        tries = r.get("taker_tries", 0)
        if (r["side"] == "sell" and tries < 30) or (r["side"] == "buy" and tries < 3):
            return _requeue(L, r, "taker", now)
    return _finish(L, r, now, ("Kraken let the order lapse" if st == "expired" else
                               "not filled within the price limit" if r.get("leg") == "taker" else
                               f"Kraken cancelled it{': ' + why if why else ''}"), expired=(st == "expired"))


def _kraken_time(inf, now):
    """When Kraken last filled or closed this order (its own clock): the close time, else the last update, else now."""
    for k_ in ("closetm",):
        try:
            v = float(inf.get(k_) or 0)
        except (TypeError, ValueError):
            v = 0.0
        if v:
            return v
    return float(now)


def _fill_order(inf, r):
    """Sort key for the orders one reconcile finds, so their fills are booked in the order they happened (V2, W1).
    Closed orders go by Kraken's close time. An order still open has no time of its own for the part that filled
    (only that it was before we looked), so it goes after every closed one: comparing it by our clock (R6) can put it
    first, since Kraken's Time answer is whole seconds. Same moment (Kraken stamps to 0.1 ms, Python 3.12 on
    Windows to 15.6 ms): the sale first. A sale was sized before this pass, so it can only have sold coins held
    before it, and a falling price reaches a stop before the dip buy below it."""
    return (_kraken_time(inf, float("inf")), r["side"] != "sell")


def _same_order(r, inf):
    """Is this Kraken order the one we sent? By our client id. If Kraken left the id out: only an exact match on the
    coin pair, side, volume, price and time (never a guess across coins)."""
    if inf.get("cl_ord_id"):
        return inf["cl_ord_id"] == r.get("cl_ord_id")
    d = inf.get("descr") or {}
    try:
        pair = str(d.get("pair") or "").replace("/", "").upper()
        return (pair == altname(r["sym"]).upper() and d.get("type") == r["side"]
                and abs(float(inf.get("vol", 0)) - float(r.get("sent_volume", -1))) < 1e-12
                and abs(float(d.get("price", 0)) - float(r.get("sent_price", -1))) < 1e-9
                and r.get("sent_ts", 0) - 120 <= float(inf.get("opentm") or 0) <= r.get("sent_ts", 0) + 600)
    except (TypeError, ValueError):
        return False


def reconcile(L, k, now, pairs=None):
    known = [r for r in L["orders"] if r.get("txid") and r["status"] in OPEN_STATES]
    if known:
        info = k.query([r["txid"] for r in known])
        seen = time.time() + (L.get("clock_offset") or 0.0)     # Kraken's clock when we looked (R6)
        for r in sorted((r for r in known if r["txid"] in info), key=lambda r: _fill_order(info[r["txid"]], r)):
            apply_info(L, r, info[r["txid"]], now, seen)
    for r in [r for r in L["orders"] if r["status"] == "sent" and not r.get("txid") and r.get("cl_ord_id")]:
        hits = []
        for fetch in (k.open_orders, k.closed_orders):
            hits += [(txid, inf) for txid, inf in fetch(cl_ord_id=r["cl_ord_id"]).items() if _same_order(r, inf)]
        if len({h[0] for h in hits}) == 1:
            r["txid"] = hits[0][0]
            r.pop("unknown_since", None)
            log(L, f"{r['sym']}: found the order Kraken received before the connection dropped.")
            apply_info(L, r, hits[0][1], now)
        elif len({h[0] for h in hits}) > 1:
            _unknown(L, r, now, "more than one Kraken order matches it")
        elif now - r.get("sent_ts", now) > (60 if r.get("kind") == "exit-hard" else UNKNOWN_AFTER_S):
            r["absent_checks"] = r.get("absent_checks", 0) + 1
            if r.get("cancel_wanted") and _cancel_unconfirmed(L, r, k, now, pairs):
                continue
            if not _never_landed(L, r, k, now, pairs):
                _unknown(L, r, now, "Kraken hasn't shown it yet")


def _no_trace(L, r, k, pairs=None):
    """Kraken has nothing that could be this order: no open order with the same pair, side, volume and price, and the
    coin's balance hasn't moved the way a fill would have moved it."""
    try:
        info = (pairs or {}).get(altname(r["sym"])) or k.pairs([r["sym"]]).get(altname(r["sym"]))
        bal = k.balances()
        opens = k.open_orders()
    except (KrakenError, NetworkError):
        return False
    if not info or L.get("personal") is None:
        return False
    for inf in opens.values():
        d = inf.get("descr") or {}
        if (str(d.get("pair") or "").replace("/", "").upper() == altname(r["sym"]).upper() and d.get("type") == r["side"]
                and abs(float(inf.get("vol") or 0) - float(r.get("sent_volume") or -1)) < 1e-9):
            return False                                # something like it is resting on Kraken: don't guess
    held = positions(L).get(r["sym"], {}).get("qty", 0.0)
    return abs(own_on_kraken(L, info, bal) - held) <= 0.5 * float(r.get("sent_volume") or 0)


def _cancel_unconfirmed(L, r, k, now, pairs=None):
    """An order we want cancelled that Kraken never confirmed: cancel it by its id; if Kraken says it doesn't know it and
    there's no trace of it, nothing of it can be live, so it's finished (V3/V4). Otherwise it stays unknown."""
    try:
        k.cancel(cl_ord_id=r["cl_ord_id"])
        return False                                    # Kraken knew it and cancelled it: its record will show up
    except KrakenError as e:
        if not e.has("unknown order"):
            return False
    except NetworkError:
        return False
    if not _no_trace(L, r, k, pairs):
        return False
    w = r["cancel_wanted"]
    for x in ("unknown_since", "unknown_alert_ts", "absent_checks"):
        r.pop(x, None)
    _finish(L, r, now, f"{w} (it never reached Kraken)")
    log(L, f"{r['sym']}: {describe(r)} never reached Kraken; nothing to cancel.")
    return True


def _never_landed(L, r, k, now, pairs=None):
    """Re-send only on evidence that the order never reached Kraken: 15 minutes and 3 lookups by its id with no trace,
    its 45-second deadline long past, it's the only unconfirmed order for the coin, and the coin's balance on Kraken
    hasn't moved the way a fill would have moved it. Anything less stays unknown (D-021)."""
    wait, checks = (120, 2) if r.get("kind") == "exit-hard" else (900, 3)   # a stop-loss: a resting one shows in
    if now - r.get("sent_ts", now) < wait or r.get("absent_checks", 0) < checks:   # OpenOrders, a filled one moves the
        return False                                                               # balance; so 2 minutes is enough
    if any(x is not r for x in unknown_orders(L, r["sym"])):
        return False
    if L.get("personal") is None or r.get("cancel_wanted") or not _no_trace(L, r, k, pairs):
        return False
    r.update(status="approved", cl_ord_id=None, note="Kraken never received it (no trace for 15 minutes and the balance "
                                                     "didn't change): sending it again")
    for x in ("unknown_since", "unknown_alert_ts", "absent_checks"):
        r.pop(x, None)
    log(L, f"{r['sym']}: {describe(r)} never reached Kraken (checked its history and the balance); sending it again.")
    return True


def _unknown(L, r, now, why):
    """We can't tell whether this order went through. It is NEVER sent again on its own (a missed trade beats a double
    one): it stays 'sent', so its money and coins stay set aside, and new buys of this coin wait. Tideline keeps
    looking for it by its id; you can settle it on the dashboard after checking Kraken (D-021)."""
    if not r.get("unknown_since"):
        r["unknown_since"] = now
        r["note"] = f"can't confirm with Kraken yet ({why}); not sending it again"
        log(L, f"{r['sym']}: {describe(r)}: {r['note']}.")
    if now - r["unknown_since"] >= 600 and now - r.get("unknown_alert_ts", 0) >= 86400:
        r["unknown_alert_ts"] = now
        notify(L, f"Tideline: can't confirm a {r['sym']} order", f"{describe(r)}. It may or may not have gone through. "
               f"New {r['sym']} buys wait until Kraken shows it, or until you check Kraken and settle it on the dashboard.",
               urgent=True)


def unknown_orders(L, sym=None):
    return [r for r in L["orders"] if r["status"] == "sent" and r.get("unknown_since") and (sym is None or r["sym"] == sym)]


def settle_unknown(rid, went_through, path=None):
    """You checked Kraken's order history for an order Tideline couldn't confirm. Not there: it is sent again (with a new
    id). There: it stays set aside until Kraken's history shows it, and Tideline keeps looking."""
    def fn(L):
        r = next((x for x in unknown_orders(L) if x["id"] == rid), None)
        if r is None:
            raise SetupError("That order isn't waiting for confirmation.")
        if went_through:
            r["note"] = "you saw it on Kraken: waiting for Kraken's history to show the details"
            log(L, f"{r['sym']}: you confirmed {describe(r)} is on Kraken; still looking it up.")
        else:
            r.update(status="approved", cl_ord_id=None, note="you confirmed it never reached Kraken: sending it again")
            for x in ("unknown_since", "unknown_alert_ts"):
                r.pop(x, None)
            log(L, f"{r['sym']}: you confirmed {describe(r)} never reached Kraken; it will be sent again.")
    return _update(path, fn)


def process_cancels(L, k, now):
    asked = []
    for r in L["orders"]:
        want = r.get("cancel_wanted") or r.get("requeue")
        if want and r["status"] in OPEN_STATES and (r.get("txid") or r.get("cl_ord_id")):
            try:
                if r.get("txid"):
                    k.cancel(txid=r["txid"])
                else:
                    k.cancel(cl_ord_id=r["cl_ord_id"])
            except KrakenError as e:
                if not e.has("unknown order"):
                    raise
            asked.append(r)
            if r.get("cancel_wanted"):
                log(L, f"Cancelled on Kraken: {describe(r)} ({r['cancel_wanted']})")
        elif r["status"] in WAITING:
            if r.get("cancel_wanted"):
                _finish(L, r, now, r["cancel_wanted"], expired=r["cancel_wanted"] == "expired")
            r.pop("requeue", None)
    with_txid = [r for r in asked if r.get("txid")]
    if with_txid:
        info = k.query([r["txid"] for r in with_txid])
        for r in with_txid:
            if r["txid"] in info:
                apply_info(L, r, info[r["txid"]], now)


# ---------------------------------------------------------------- waiting orders: follow the price, switch, re-arm
def manage_legs(L, pairs, tick, now, s):
    """Maker orders follow the best price every ~90 s and switch to a capped quick order after their patience runs out;
    dip orders that went to Kraken come back off it if the price runs far away (so the cash is free again)."""
    for r in L["orders"]:
        if r["status"] not in ("placed", "partial") or r.get("cancel_wanted") or r.get("requeue"):
            continue
        alt = altname(r["sym"])
        t, info = tick.get(alt), pairs.get(alt)
        if not t or not info:
            continue
        tk = float(info["tick"])
        leg, buy = r.get("leg"), r["side"] == "buy"
        if leg == "maker":
            patience = r.get("patience") or s["maker_patience_s"]
            our = float(r.get("sent_price") or 0)
            if now - r.get("maker_started_ts", now) >= patience:
                r["requeue"] = "taker"
            elif now - r.get("sent_ts", now) >= s["reprice_s"]:
                cap = r.get("max_price")
                if buy and t["bid"] > our + tk / 2 and not (cap and our >= cap - tk / 2):
                    r["requeue"] = "reprice"
                elif not buy and t["ask"] < our - tk / 2:
                    r["requeue"] = "reprice"
        elif leg == "rest" and buy and r.get("how") == "limit" and r.get("filled_qty", 0) == 0:
            if t["ask"] > float(r["price"]) * (1 + 2 * s["arm_pct"] / 100):
                r["requeue"] = "unarm"


# ---------------------------------------------------------------- sending orders
def _default_leg(r, s):
    if r.get("exec"):
        return r["exec"]
    if r.get("kind") in ("test", "exit-stop") or not s.get("maker_first", True):
        return "taker"
    return "maker"


def _book_cap(r, s, aps):
    book = r.get("book") or "plan"
    if r.get("kind") == "add":
        return aps["add_cap_usd"]
    if book == "momentum":
        return aps["mom_max_usd"]
    if book == "theme":
        return aps["theme_max_usd"]
    return None if r["sym"] in CORE else s["noncore_max_usd"]


def place_one(L, r, k, pairs, tick, bal, now, s, save, aps=None):
    aps = aps or A.settings(s)
    sym = r["sym"]; alt = altname(sym)
    info, t = pairs.get(alt), tick.get(alt)
    buy = r["side"] == "buy"
    book = r.get("book") or "plan"
    first = not r.get("first_sent_ts")

    def hold(msg):
        if r.get("note") != msg:
            r["note"] = msg
            log(L, f"Waiting: {describe(r)} ({msg})")
        return False

    def refuse(msg):
        if r.get("filled_qty", 0) > 0:                  # part of it already happened: keep it counted
            _finish(L, r, now, f"partly done, the rest refused: {msg}")
        else:
            r.update(status="rejected", note=msg, closed_ts=now)
        log(L, f"Refused: {describe(r)} ({msg})")
        if r.get("kind") == "exit-hard":
            notify(L, f"{sym} has NO stop-loss on Kraken", f"Kraken refused the stop: {msg}. Tideline will retry.", urgent=True)
        return False

    if (not L.get("enabled") or L.get("kill_pending")) and r.get("kind") != "test":
        return hold("trading is stopped (not started, or the emergency stop is on)")
    if sym in A.NOT_COINS:
        return refuse(f"{sym} is a stablecoin or cash, not a coin to trade")
    if buy:                                             # the one gate every buy passes, whatever created it (P0-02)
        mode = "live" if book == "plan" else A.book_mode(aps, book)
        if mode != "live":
            return refuse(f"the {book} book is in {mode} mode: it never buys with real money")
        if not r.get("approved_ts") or not r.get("approved_by"):
            return refuse("no approval on record")
        if unknown_orders(L, sym) and r not in unknown_orders(L, sym):
            return hold(f"waiting to confirm an earlier {sym} order with Kraken")
        if r.get("parent_id"):                          # a recovery order: only once the dip order it replaces is done
            parent = next((x for x in L["orders"] if x["id"] == r["parent_id"]), None)
            if parent is not None and parent["status"] not in DONE_STATES:
                return hold("waiting for the dip order it replaces to come off Kraken")
            if parent is not None and not r.get("first_sent_ts"):
                left = _authorized_left(parent)
                if left < 5:
                    return _finish(L, r, now, "the dip order it replaces already bought these dollars")
                r["usd"] = round(min(float(r["usd"]), left), 2)
    if book == "plan" and sym not in s["allow"]:
        return refuse(f"{sym} is not on the allowed list")
    if not info or not t:
        return hold("no Kraken price for this coin right now")
    if info["status"] != "online":
        msg = f"Kraken has {alt} on '{info['status']}'"
        if r["side"] == "sell" and r.get("note") != msg:
            notify(L, f"{sym}: Kraken restricted trading", f"{msg}; {describe(r)} can't go out yet.", urgent=True)
        return hold(msg)
    how, level = r["how"], r.get("price")
    leg = r.get("next_leg")
    tk = Decimal(str(info["tick"]))
    if buy:
        if sym in set(C.config().get("guards", {}).get("scheduled_delistings", [])):
            return refuse(f"{sym} is scheduled for delisting")
        if L.get("buying_paused"):
            return hold("buying is paused; stops and exits keep working")
        if L.get("breaker") and not A.spared_by_breaker(L, r, aps):
            return hold("circuit breaker is on: no new buys until you reset it")
        if first and float(r["usd"]) > s["per_order_max_usd"] + 0.01:
            return refuse(f"over the {money(s['per_order_max_usd'])} per-order limit")
        if how == "limit" and r.get("filled_qty", 0) == 0 and t["ask"] > float(level) * (1 + s["arm_pct"] / 100):
            return hold(f"armed: goes to Kraken when the price is within {s['arm_pct']:g}% of {C.px(level)}")
        if how == "stop":
            if t["last"] < float(level) and not r.get("prev"):
                return hold(f"armed: buys when the price reaches {C.px(level)}")
            leg = leg or "taker"
        need = _left_usd(r)
        if not _meaningful_rest(r) or need < max(info["costmin"], 1.0):
            if r.get("prev"):
                return _finish(L, r, now, "done (the rest was too small to send)")
        if first and how in ("now", "stop") and now_spent_today(L) + float(r["usd"]) > s["per_day_max_usd"] + 0.01:
            return hold(f"today's {money(s['per_day_max_usd'])} limit for buy-now orders is used up; tries again tomorrow")
        if spent(L) + reserved(L) + need > L["budget_usd"] + 1:
            return hold(f"would go over the {money(L['budget_usd'])} budget; waits until money comes back from a sale")
        cap = _book_cap(r, s, aps)
        if cap is not None and positions(L).get(sym, {}).get("cost", 0) + reserved(L, sym) + need > cap + 1:
            return refuse(f"would put more than {money(cap)} into {sym}")
        if book in ("momentum", "theme"):
            share = aps["mom_alloc_pct" if book == "momentum" else "theme_alloc_pct"] / 100 * L["budget_usd"]
            used = sum(p["cost"] for p in positions(L).values() if p.get("book") == book) + sum(
                _left_usd(x) for x in L["orders"] if x is not r and x.get("book") == book and x["side"] == "buy" and x["status"] in OPEN_STATES)
            if used + need > share + 1:
                return hold(f"the {book} share of the budget ({money(share)}) is used up")
        z = bal.get("ZUSD", {})
        free = z.get("balance", 0.0) - z.get("hold", 0.0)
        if need > free + 0.01:
            return hold(f"waiting for money on Kraken: {money(free)} free")
    else:
        held = positions(L).get(sym, {}).get("qty", 0.0)
        others = [x for x in L["orders"] if x is not r and x["sym"] == sym and x["side"] == "sell" and x["status"] in OPEN_STATES]
        if (L.get("ownership", {}).get(sym) or {}).get("confirmed") and r.get("kind") not in ("exit-hard", "exit-stop"):
            return hold(f"Kraken holds less {sym} than Tideline's records: settle it on the dashboard first")
        if held <= FLAT and not others:
            if waits_for_its_buy(L, r) and r.get("filled_qty", 0) == 0:    # R3: the buy it was placed with hasn't filled yet
                return hold(f"waiting for the {sym} buy to fill first")
            return _finish(L, r, now, f"nothing to sell: Tideline holds no {sym}")
        if sell_armed(r, t) and how == "limit":
            return hold(f"armed: sells when the price reaches {C.px(level)} (the stop-loss stays on Kraken meanwhile)")
        if sell_armed(r, t) and how == "stop":
            return hold(f"armed: sells if the price falls to {C.px(level)} (the stop-loss stays on Kraken meanwhile)")
        committed = sum(max(0.0, float(x.get("sent_volume") or 0) - (x.get("filled_qty", 0.0) - (x.get("prev") or {}).get("qty", 0.0)))
                        for x in others)
        if r.get("target_qty") is None:
            q = r.get("qty")
            target = held if q == "all" else held * float(q[:-1]) / 100 if isinstance(q, str) else min(float(q), held)
        else:
            target = r["target_qty"]
        base = bal.get(info["base"], {})
        own = own_on_kraken(L, info, bal)               # never more than Tideline can prove is its own (P0-08)
        want = min(target - r.get("filled_qty", 0.0), held - committed, own - committed,
                   base.get("balance", 0.0) - base.get("hold", 0.0))
        vol = floor_to(max(0.0, want), info["lot_decimals"])
        if how == "stop" and t["last"] <= float(level):
            how, leg = "now", "taker"                   # already below the stop: sell now
        elif how == "limit" and r.get("kind") != "exit-hard":
            how, leg = "now", "taker"                   # an armed take-profit that's reached: sell now, never below its price
    if how == "limit":
        leg = "rest"
    elif how == "stop" and not buy:
        leg = "stop"
    else:
        leg = leg or _default_leg(r, s)
    slip = s["slippage_pct"] / 100
    cap_px = r.get("max_price") if buy else None
    if leg == "taker" and buy and cap_px and t["ask"] > cap_px:
        leg = "maker-cap"                              # the price ran past the most we'll pay: wait there, don't chase
    oflags = "fciq"
    if leg in ("maker", "maker-cap"):
        bid, ask = Decimal(str(t["bid"])), Decimal(str(t["ask"]))
        if buy:
            px = bid + tk if ask - bid > tk * Decimal("1.5") else bid
            if cap_px:
                px = min(px, round_tick(cap_px, info["tick"], ROUND_DOWN))
            px = min(px, ask - tk)
        else:
            px = ask - tk if ask - bid > tk * Decimal("1.5") else ask
            px = max(px, bid + tk)
        px = round_tick(px, info["tick"], ROUND_DOWN if buy else ROUND_UP)
        params = {"ordertype": "limit"}
        oflags = "post,fciq"
        fee = fee_rate(L, "maker")
    elif leg == "taker":
        ref = Decimal(str(t["ask"] if buy else t["bid"]))
        px = ref * Decimal(str(1 + slip)) if buy else ref * Decimal(str(1 - slip))
        if buy and cap_px:
            px = min(px, Decimal(str(cap_px)))
        if not buy and r["how"] == "limit" and level:
            px = max(px, Decimal(str(level)))            # a take-profit never sells below its price
        px = round_tick(px, info["tick"], ROUND_UP if buy else ROUND_DOWN)
        if buy and cap_px and px > Decimal(str(cap_px)):
            px -= tk
        params = {"ordertype": "limit", "timeinforce": "IOC"}
        fee = fee_rate(L, "taker")
    elif leg == "rest":
        px = round_tick(level, info["tick"], ROUND_DOWN if buy else ROUND_UP)
        fee = fee_rate(L, "taker")                      # it may fill at once as a taker: size for that
        if buy and t["ask"] < float(level):            # already below the dip price: it fills now, at about the market
            px = min(px, round_tick(t["ask"] * (1 + slip), info["tick"], ROUND_DOWN))
            fee = fee_rate(L, "taker")
        elif not buy and t["bid"] > float(level):
            px = max(px, round_tick(t["bid"] * (1 - slip), info["tick"], ROUND_UP))
            fee = fee_rate(L, "taker")
        params = {"ordertype": "limit"}
    else:                                              # resting stop-loss sell on Kraken
        px = round_tick(level, info["tick"], ROUND_HALF_UP)
        params = {"ordertype": "stop-loss"}
        fee = fee_rate(L, "taker")
    if px <= 0:
        return hold("no sensible price right now")
    if buy:
        vol = floor_to(need / (float(px) * (1 + fee)), info["lot_decimals"])
    if vol <= 0 or vol < info["ordermin"]:
        if r.get("prev"):
            return _finish(L, r, now, "done (the rest was below Kraken's minimum)")
        if not buy and vol <= 0:
            return hold("nothing free to sell yet")
        return refuse(f"below Kraken's minimum order size ({info['ordermin']:g} {sym})")
    if vol * float(px) < info["costmin"]:
        if r.get("prev"):
            return _finish(L, r, now, "done (the rest was below Kraken's minimum)")
        return refuse(f"below Kraken's minimum order value ({money(info['costmin'])})")
    cl = CL_PREFIX + os.urandom(8).hex()                    # 18 characters, Kraken's limit for free-text ids
    params.update(pair=alt, type=r["side"], volume=fmt_vol(vol, info["lot_decimals"]), price=fmt_price(px, info),
                  oflags=oflags, cl_ord_id=cl)
    if _deadline(L):
        params["deadline"] = _deadline(L)
    if not buy and r.get("target_qty") is None:
        r["target_qty"] = target
    upd = dict(status="sent", cl_ord_id=cl, txid=None, sent_ts=now, attempts=r.get("attempts", 0) + 1, sent_how=how, leg=leg,
               sent_volume=params["volume"], sent_price=params["price"], note="", legs=r.get("legs", 0) + 1)
    if first:
        upd["first_sent_ts"] = now
    if buy and how in ("now", "stop") and not r.get("first_now_ts"):
        upd["first_now_ts"] = now
    if leg == "maker" and not r.get("maker_started_ts"):
        upd["maker_started_ts"] = now
    if leg == "taker":
        upd["taker_tries"] = r.get("taker_tries", 0) + 1
    r.update(upd)
    r.pop("next_leg", None)
    save()                       # written down BEFORE sending, so a crash can never lead to a blind second order
    try:
        res = k.add_order(**params)
    except NetworkError as e:
        log(L, f"{sym}: the connection dropped while sending ({e}); checking with Kraken on the next pass.")
        return False
    except KrakenError as e:
        if not _surely_refused(e) or any(e.has(x) for x in UNSURE):
            log(L, f"{sym}: Kraken gave an unclear answer ({e}); checking whether the order went through on the next pass.")
            return False                                  # stays 'sent': found by its id, or retried after 2 minutes
        if e.has("post only"):
            r.update(status="approved", cl_ord_id=None, post_bounces=r.get("post_bounces", 0) + 1, not_before=now + 1)
            if r["post_bounces"] >= 5:
                r["next_leg"] = "taker"
            return False
        if e.has("insufficient funds"):
            r.update(status="approved", cl_ord_id=None,
                     note="waiting for money on Kraken" if buy else "waiting for the coins to be free on Kraken")
            return False
        return refuse(f"Kraken refused it: {e}")
    r.update(status="placed", txid=(res.get("txid") or [None])[0])
    if buy:      # count the money as held so the next order in this pass sees it, without asking Kraken again
        bal.setdefault("ZUSD", {"balance": 0.0, "hold": 0.0})["hold"] += need
    else:
        bal.setdefault(info["base"], {"balance": 0.0, "hold": 0.0})["hold"] += vol
    tag = {"maker": " (waiting on the order book: maker fee, no spread)", "maker-cap": " (waiting at the most it will pay)",
           "taker": " (quick order, price capped)", "rest": "", "stop": ""}.get(leg, "")
    if leg != "maker" or r.get("legs") == 1:
        log(L, f"Sent to Kraken: {(res.get('descr') or {}).get('order') or describe(r)}{tag}")
    return True


def _deadline(L, seconds=30):
    """Kraken rejects the order if it reaches the matching engine after this (no late fills from a stuck request).
    Only used once Kraken's clock is known (a PC clock that's off can't make every order invalid)."""
    if not L.get("clock_ts"):
        return None
    t = time.time() + (L.get("clock_offset") or 0.0) + seconds
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def own_on_kraken(L, info, bal):
    """Coins of this kind on Kraken that can be Tideline's: the balance minus what you held yourself when Tideline
    started (D-026). Before that is recorded, the whole balance."""
    b = (bal.get(info["base"]) or {}).get("balance", 0.0)
    return max(0.0, round(b - (L.get("personal") or {}).get(info["base"], 0.0), 10))     # exact to 10 decimals, like positions


def check_ownership(L, pairs, bal, now):
    """Records what you hold yourself on the first pass after start; afterwards, a coin whose Kraken balance is lower
    than your coins plus Tideline's means something was sold outside Tideline. That coin is put on hold (only its
    stop-loss, sized to what Tideline can prove is its own, stays) and you're told (D-026)."""
    pos = positions(L)
    if L.get("personal") is None:
        mine = {}
        for asset, v in bal.items():
            theirs = sum(p["qty"] for sym, p in pos.items() if (pairs.get(altname(sym)) or {}).get("base") == asset)
            mine[asset] = round(max(0.0, v.get("balance", 0.0) - theirs), 10)
        L["personal"] = mine
        log(L, "Recorded the coins you hold yourself on Kraken; Tideline never sells those.")
        return
    issues = L.setdefault("ownership", {})
    for sym in list(issues):
        if sym not in pos:
            del issues[sym]
    for sym, p in pos.items():
        info = pairs.get(altname(sym))
        if not info:
            continue
        tol = max(10 ** -info["lot_decimals"], 1e-9)
        short = round(p["qty"] - own_on_kraken(L, info, bal), 10)
        if short > tol:
            it = issues.get(sym)
            if it is None or (not it.get("confirmed") and it["ts"] >= now):
                issues[sym] = {"short": short, "ts": now, "base": info["base"], "confirmed": False}
                continue                                # could be a fill this pass hasn't read yet: check again next pass
            if not it.get("confirmed") or abs(it["short"] - short) > tol:
                issues[sym] = {"short": short, "ts": now, "base": info["base"], "confirmed": True}
                log(L, f"{sym}: Kraken holds {short:g} {sym} less than your coins plus Tideline's. {sym} is on hold.")
                notify(L, f"Tideline: {sym} balance is lower than expected",
                       f"Kraken holds {short:g} {sym} less than your own coins plus Tideline's. Did you sell {sym} on Kraken "
                       f"yourself? Tideline won't sell any {sym} except its stop-loss (sized to what it can prove is its own) "
                       f"until you settle it on the dashboard.", urgent=True)
        elif sym in issues:
            del issues[sym]
            log(L, f"{sym}: balance matches again.")


def settle_ownership(sym, who, path=None, price=None):
    """You sold coins on Kraken yourself. who='mine': they were your own (your recorded holding goes down).
    who='tideline': they were Tideline's (its position goes down by that much, at today's price)."""
    def fn(L):
        it = (L.get("ownership") or {}).get(sym)
        if not it or not it.get("confirmed"):
            raise SetupError(f"Nothing to settle for {sym}.")
        if who == "mine":
            L["personal"][it["base"]] = round(max(0.0, L["personal"].get(it["base"], 0.0) - it["short"]), 10)
            log(L, f"{sym}: you sold {it['short']:g} of your own; your recorded holding is lower now.")
        elif who == "tideline":
            px = float(price or (L.get("prices") or {}).get(sym) or 0.0)
            r = new_rec(L, kind="external", book=positions(L).get(sym, {}).get("book") or "plan", sym=sym, side="sell", how="now",
                        qty=it["short"], status="done (manual)", closed_ts=now_ts(), reason="You sold these on Kraken yourself.")
            r.update(filled_qty=it["short"], filled_cost=it["short"] * px, fee=0.0, avg_price=px, filled_ts=now_ts())
            record_fill(L, r, it["short"], it["short"] * px, 0.0, now_ts())
            log(L, f"{sym}: recorded {it['short']:g} of Tideline's {sym} as sold by you on Kraken.")
        else:
            raise SetupError("who must be 'mine' or 'tideline'")
        del L["ownership"][sym]
    return _update(path, fn)


def coverage(L, sym, qty):
    """How much of a position is protected right now: covered by a stop-loss resting on Kraken, or being sold."""
    cov = 0.0
    for r in L["orders"]:
        if r["sym"] == sym and r["side"] == "sell" and r["status"] in ("placed", "partial") and r.get("sent_volume"):
            leg_done = r.get("filled_qty", 0.0) - (r.get("prev") or {}).get("qty", 0.0)
            cov += max(0.0, float(r["sent_volume"]) - leg_done)
    return min(1.0, cov / qty) if qty > 0 else 1.0


def check_coverage(L, now, grace=900):
    """Every position should be fully covered (stop-loss on Kraken, or being sold). Uncovered for 15 minutes: alert."""
    unc = L.setdefault("uncovered", {})
    pos = positions(L)
    for sym in list(unc):
        if sym not in pos:
            del unc[sym]
    for sym, p in pos.items():
        if coverage(L, sym, p["qty"]) >= 0.999:
            unc.pop(sym, None)
            continue
        first = unc.setdefault(sym, {"since": now})
        if now - first["since"] >= grace and not first.get("alerted"):
            first["alerted"] = now
            notify(L, f"{sym}: part of the position has NO stop-loss on Kraken",
                   f"Uncovered for {int((now - first['since']) // 60)} minutes. Tideline keeps trying; check the dashboard.", urgent=True)


def place_ready(L, k, pairs, tick, bal, now, s, save, aps=None):
    bal = json.loads(json.dumps(bal))                       # a working copy: place_one marks what each new order holds
    ready = [r for r in L["orders"] if r["status"] == "approved" and not r.get("venue") and not (r.get("active_ts") and r["active_ts"] > now)
             and r.get("not_before", 0) <= now]
    for r in sorted(ready, key=lambda r: (r["side"] == "buy", r["created_ts"])):     # sells first
        place_one(L, r, k, pairs, tick, bal, now, s, save, aps)


# ---------------------------------------------------------------- one full pass
def bars_for(k, alt, now):
    """Completed daily bars, fetched at most once per coin per day."""
    key = (alt, int(now // A.DAY))
    if key not in _BARS:
        if len(_BARS) > 400:
            _BARS.clear()
        _BARS[key] = A.completed_daily(k, alt, now)
    return _BARS[key]


def _pairs_and_prices(L, k, s, extra=()):
    live_syms = {r["sym"] for r in L["orders"] if not r.get("venue") and r["status"] in WAITING + OPEN_STATES}
    syms = (set(s["allow"]) | live_syms | set(positions(L)) | set(extra)) - A.NOT_COINS
    pairs = k.pairs(syms)
    return pairs, k.ticker(pairs)


def _unlocks():
    return C.config().get("guards", {}).get("unlock_blackouts", {})


def _themes():
    return C.config().get("themes", {})


def quoter(k):
    """sym -> Kraken's last price right now (None if unavailable). One lookup per coin per pass."""
    cache = {}

    def q(sym):
        if sym not in cache:
            try:
                pr = k.pairs([sym])
                cache[sym] = (k.ticker(pr).get(altname(sym)) or {}).get("last") if pr else None
            except (KrakenError, NetworkError):
                cache[sym] = None
        return cache[sym]
    return q


def shadow_pass(L, k, now, s, aps, path):
    """No money: the buy rules run in shadow on public data only (no key needed), and signals get graded daily.
    Any book set to 'live' is treated as shadow here, because live trading hasn't been started."""
    this = sys.modules[__name__]
    ap = dict(aps, books={b: ("off" if m == "off" else "shadow") for b, m in aps["books"].items()})
    news = C.load(side_path(path, "news_heat.json")) or {}
    theme_due = (ap["books"].get("theme") == "shadow" and ap["theme_on"] and news.get("hot") and now - news.get("ts", 0) < 2 * 3600
                 and now - L.get("theme_check_ts", 0) >= ap["theme_check_every_s"])
    q = quoter(k)
    A.plan_momentum(L, this, A.load_scan(side_path(path, "momentum_scan.json")), now, ap, L["budget_usd"], False, _unlocks(), quote=q)
    if theme_due:
        L["theme_check_ts"] = now
        syms = {c for name in news["hot"] for c in _themes().get(name, {}).get("coins", [])} - A.NOT_COINS
        pairs = k.pairs(syms)
        A.plan_theme_buys(L, this, now, ap, L["budget_usd"], False, _themes(), news["hot"], pairs, k.ticker(pairs),
                          lambda alt: bars_for(k, alt, now), _unlocks(), set(C.config().get("guards", {}).get("scheduled_delistings", [])),
                          quote=q)
    day = dt.datetime.fromtimestamp(now, dt.timezone.utc).date().isoformat()
    if L.get("shadow") and L.get("shadow_graded_day") != day:
        A.grade_shadow(L, now, lambda alt: bars_for(k, alt, now), ap)
    L["shadow_pass_ts"] = now


def sync(path=None, paper_path=None, client=None, now=None, opener=None):
    """Read Kraken, follow Claude's plan, run the autopilot, keep the exits in place, send approved orders.
    Safe to run any time."""
    path = path or LIVE_PATH
    if os.path.exists(side_path(path, MAINT_FLAG)):     # an update is being installed: no pass until it's done
        return load_live(path)
    s = settings()
    aps = A.settings(s)
    this = sys.modules[__name__]
    with C.Lock(path, wait=60):
        L = load_live(path)
        if not L:
            return L
        now = now or now_ts()

        def save():
            save_live(L, path)

        if not L.get("started_ts"):                  # live trading not started: still log and grade shadow signals
            if os.path.exists(side_path(path, KILL_FLAG)):
                L.update(enabled=False, mode="approve")
                log(L, "EMERGENCY STOP (pressed before Start): trading stays off and in APPROVE mode.")
                save(); os.remove(side_path(path, KILL_FLAG))
            try:
                shadow_pass(L, client or Kraken("", "", pause=0), now, s, aps, path)
            except (KrakenError, NetworkError) as e:
                L["shadow_error"] = str(e)[:200]
            if any(r["status"] in OPEN_STATES for r in L["orders"]):      # e.g. a test order not yet confirmed: look it up
                try:
                    k0 = client or client_from_key()
                    if k0:
                        reconcile(L, k0, now)
                except (KrakenError, NetworkError, SetupError) as e:
                    L["shadow_error"] = str(e)[:200]
            heartbeat(path, now, True)
            save()
            return L

        k = client or client_from_key()
        if not k:
            L["last_sync"] = {"ts": now, "ok": False, "error": "No Kraken key saved on this PC. Run LIVE_SETUP.cmd."}
            if os.path.exists(side_path(path, KILL_FLAG)):
                L.update(enabled=False, mode="approve", kill_pending=True)
            save(); return L
        if now - L.get("clock_ts", 0) > 6 * 3600:      # Kraken's clock first: order deadlines depend on it
            try:
                L["clock_offset"] = round(float(k.public("Time")["unixtime"]) - time.time(), 1)
                L["clock_ts"] = now
                if abs(L["clock_offset"]) > 20:
                    notify(L, "Tideline: this PC's clock is off", f"By {L['clock_offset']:+.0f} seconds versus Kraken. "
                           "Tideline uses Kraken's time for order deadlines, but fix Windows time sync.")
            except (KrakenError, NetworkError, KeyError, TypeError, ValueError, AttributeError):
                pass
        flag = side_path(path, KILL_FLAG)
        if os.path.exists(flag) or L.get("kill_pending"):
            _, errors = _kill_locked(L, k, now)         # stop everything; place nothing
            L["last_sync"] = ({"ts": now, "ok": False, "error": f"emergency stop still cancelling: {errors[0]}"[:300]} if errors
                              else {"ts": now, "ok": True, "note": "emergency stop" + (" (still cancelling)" if L.get("kill_pending") else "")})
            save()
            if os.path.exists(flag):
                os.remove(flag)                         # only once the stop itself is saved
            return L
        try:
            P = C.load(paper_path)
            news = C.load(side_path(path, "news_heat.json")) or {}
            theme_due = (L["enabled"] and aps["theme_on"] and news.get("hot") and now - news.get("ts", 0) < 2 * 3600
                         and now - L.get("theme_check_ts", 0) >= aps["theme_check_every_s"])
            theme_syms = {c for name in (news.get("hot") or []) for c in _themes().get(name, {}).get("coins", [])} if theme_due else set()
            pairs, tick = _pairs_and_prices(L, k, s, extra=theme_syms)
            mq = L.setdefault("min_qty", {})              # a leftover below Kraken's minimum is not a position (R4)
            for sym_ in {r["sym"] for r in L["orders"]} | set(s["allow"]):
                if pairs.get(altname(sym_)):
                    mq[sym_] = float(pairs[altname(sym_)]["ordermin"])
            L["prices"] = {sym: tick[altname(sym)]["last"] for sym in {x for x in positions(L)} | set(s["allow"]) | theme_syms
                           | {r["sym"] for r in L["orders"] if r["status"] in WAITING + OPEN_STATES} if altname(sym) in tick}
            reconcile(L, k, now, pairs)
            if P:
                mirror(L, P, now)
            expire(L, now)
            manage_legs(L, pairs, tick, now, s)
            process_cancels(L, k, now)
            bal = k.balances()
            check_ownership(L, pairs, bal, now)         # your own coins are never Tideline's to sell (D-026)
            if now - (L.get("fees") or {}).get("ts", 0) > 6 * 3600:
                try:
                    L["fees"] = dict(k.fees(), ts=now)
                except (KrakenError, NetworkError, AttributeError):   # keep the last known fees; marked stale; retry soon
                    L["fees"] = dict(L.get("fees") or FEE_FALLBACK, ts=now - 6 * 3600 + 900, stale=True)

            if L["enabled"]:
                auto = L.get("mode") == "auto"
                A.check_breaker(L, this, L["budget_usd"], aps, now)
                q = quoter(k)
                A.plan_momentum(L, this, A.load_scan(side_path(path, "momentum_scan.json")), now, aps, L["budget_usd"], auto, _unlocks(),
                                quote=q)
                if theme_due:
                    L["theme_check_ts"] = now
                    A.plan_theme_buys(L, this, now, aps, L["budget_usd"], auto, _themes(), news["hot"], pairs, tick,
                                      lambda alt: bars_for(k, alt, now), _unlocks(),
                                      set(C.config().get("guards", {}).get("scheduled_delistings", [])), quote=q)
                place_ready(L, k, pairs, tick, bal, now, s, save, aps)
                reconcile(L, k, now, pairs)
                A.manage_exits(L, k, this, pairs, tick, k.balances(), now, aps, lambda alt: bars_for(k, alt, now), _unlocks())
                A.plan_adds(L, this, now, aps, L["budget_usd"], auto, tick, lambda alt: bars_for(k, alt, now), _unlocks())
                day = dt.datetime.fromtimestamp(now, dt.timezone.utc).date().isoformat()
                if L.get("shadow") and L.get("shadow_graded_day") != day:
                    A.grade_shadow(L, now, lambda alt: bars_for(k, alt, now), aps)
                process_cancels(L, k, now)
                place_ready(L, k, pairs, tick, k.balances(), now, s, save, aps)
                reconcile(L, k, now, pairs)
                check_coverage(L, now)
            bal = k.balances()
            z = bal.get("ZUSD", {})
            L["kraken_usd"] = {"balance": z.get("balance", 0.0), "free": z.get("balance", 0.0) - z.get("hold", 0.0)}
            L["last_sync"] = {"ts": now, "ok": True}
        except (KrakenError, NetworkError) as e:
            prev = (L.get("last_sync") or {}).get("error")
            L["last_sync"] = {"ts": now, "ok": False, "error": str(e)[:300]}
            if prev != L["last_sync"]["error"]:
                log(L, f"Problem talking to Kraken: {e}")
                notify(L, "Tideline: problem talking to Kraken", str(e)[:300])
        except Exception as e:                          # never stall silently (S5)
            if os.environ.get("TIDELINE_TEST"):
                raise
            import traceback
            prev = (L.get("last_sync") or {}).get("error")
            L["last_sync"] = {"ts": now, "ok": False, "error": f"{type(e).__name__}: {e}"[:300], "trace": traceback.format_exc()[-2000:]}
            if prev != L["last_sync"]["error"]:
                log(L, f"Tideline hit an unexpected error and skipped this pass: {type(e).__name__}: {e}")
                notify(L, "Tideline: unexpected error", f"{type(e).__name__}: {e}"[:300], urgent=True)
        try:
            write_csv(L, side_path(path, "live_trades.csv"))
        except OSError as e:
            log(L, f"Couldn't write the trade log ({e}); will try again.")
        flush_alerts(L, s, opener)
        heartbeat(path, now, bool((L.get("last_sync") or {}).get("ok")), opener)
        save()
        return L


def heartbeat(path, now, ok, opener=None):
    """A small file the watchdog reads: when the last pass finished (D-027). A process that's alive but stuck stops
    writing it. If you set live.heartbeat_url (a free healthchecks.io check), each good pass also pings it, at most every
    5 minutes, so YOUR PHONE hears about it when the PC or Tideline stops, even with nobody at home."""
    try:
        C.save({"ts": now, "ok": ok, "pid": os.getpid()}, side_path(path, "heartbeat.json"))
    except OSError:
        pass
    url = (settings().get("heartbeat_url") or "").strip()
    if not (ok and url.startswith("https://")) or now - _PING["ts"] < 300:
        return
    _PING["ts"] = now
    try:
        (opener or urllib.request.urlopen)(urllib.request.Request(url, headers={"User-Agent": "Tideline"}), timeout=5)
    except Exception:
        pass                                            # monitoring must never disturb trading


# ---------------------------------------------------------------- your steps
def check_key(k, read=input, out=print):
    """Proves the key can read and trade, and CANNOT withdraw. Raises SetupError with a plain fix otherwise."""
    def need(fn, perm):
        try:
            return fn()
        except KrakenError as e:
            if e.has("permission denied"):
                raise SetupError(f"The key is missing the '{perm}' permission. Edit the key on Kraken, tick it, and run setup again.")
            if e.has("invalid key") or e.has("invalid signature") or e.has("invalid nonce"):
                raise SetupError("Kraken didn't accept the key. Copy both parts again, in full, and run setup again.")
            raise
    bal = need(k.balances, "Query Funds")
    need(k.open_orders, "Query Open Orders & Trades")
    need(k.closed_orders, "Query Closed Orders & Trades")
    pairs = k.pairs({"BTC"}); info = pairs["XBTUSD"]
    last = k.ticker(pairs)["XBTUSD"]["last"]
    px = round_tick(last * 0.5, info["tick"], ROUND_DOWN)
    vol = max(info["ordermin"], 5.0 / float(px))
    try:      # validate=true: Kraken checks this order and does NOT place it
        k.add_order(pair="XBTUSD", type="buy", ordertype="limit", volume=fmt_vol(vol, info["lot_decimals"]),
                    price=fmt_price(px, info), oflags="fciq", validate=True)
    except KrakenError as e:
        if e.has("permission denied"):
            raise SetupError("The key is missing the 'Create & Modify Orders' permission. Edit the key on Kraken, tick it, and run setup again.")
    try:
        k.cancel(cl_ord_id=CL_PREFIX + "0" * 16)
    except KrakenError as e:
        if e.has("permission denied"):
            raise SetupError("The key is missing the 'Cancel/Close Orders' permission (needed for stop-losses and the emergency "
                             "stop). Edit the key on Kraken, tick it, and run setup again.")
    for method in ("WithdrawInfo", "WithdrawMethods"):
        try:
            k.withdraw_check(method)
        except KrakenError as e:
            if e.has("permission denied"):
                out("Good: this key cannot withdraw money.")
                return bal
            if e.has("unknown method"):
                continue
        raise SetupError("This key CAN withdraw money. Delete it on Kraken, make a new key with 'Withdraw Funds' unticked, and run setup again.")
    ans = read("Kraken no longer answers the withdrawal check. Type NO WITHDRAW if you left 'Withdraw Funds' unticked: ")
    if ans.strip().upper() != "NO WITHDRAW":
        raise SetupError("Setup stopped. Make sure 'Withdraw Funds' is unticked, then run setup again.")
    return bal


SETUP_TEXT = """
Tideline live trading: Kraken key setup
---------------------------------------
On kraken.com: Settings > API > Create API key. Tick ONLY these:
   Query Funds
   Query Open Orders & Trades
   Query Closed Orders & Trades
   Create & Modify Orders
   Cancel/Close Orders
Leave EVERYTHING else unticked, especially Withdraw Funds and Deposit Funds.
Copy the API key and the private key Kraken shows you, then paste them below.
They're saved on this PC only, locked to your Windows account. Never paste them into a chat.
"""


def setup(client_factory=Kraken, read=input, secret_read=getpass.getpass, out=print, key_path=None, from_file=False):
    out(SETUP_TEXT)
    if from_file:
        with open(PASTE_PATH, encoding="utf-8") as f:
            lines = [x.strip() for x in f.read().splitlines() if x.strip()]
        with open(PASTE_PATH, "w") as f:
            f.write("")
        os.remove(PASTE_PATH)
        if len(lines) < 2:
            raise SetupError("paste_here.txt needs two lines: the API key, then the private key.")
        api_key, api_secret = lines[0], lines[1]
    else:
        api_key = secret_read("API key (hidden as you paste; press Enter after): ").strip()
        api_secret = secret_read("Private key (hidden as you paste; press Enter after): ").strip()
    if not api_key or not api_secret:
        raise SetupError("Both parts of the key are needed.")
    try:
        base64.b64decode(api_secret, validate=True)
    except Exception:
        raise SetupError("The private key doesn't look right: it's a long code that usually ends in '=='. Copy it again.")
    k = client_factory(api_key, api_secret)
    bal = check_key(k, read=read, out=out)
    save_key(api_key, api_secret, key_path)
    usd = bal.get("ZUSD", {})
    out(f"Key saved on this PC (locked to your Windows account). Kraken cash: {money(usd.get('balance', 0))}.")
    out("Next: run the $10 test order from the dashboard (Live trading card) or with: python live.py test-order")
    return True


def test_order(path=None, client=None, usd=None, now=None, again=False):
    """Buys a small amount of Bitcoin right away to prove the key, the signing and the fills all work. Runs once:
    never while an earlier test order is unconfirmed, and not again after one worked unless you ask (again=True)."""
    path = path or LIVE_PATH
    s = settings()
    usd = float(usd or s["test_order_usd"])
    with C.Lock(path, wait=60):
        L = load_live(path) or new_live()
        if any(r.get("kind") == "test" and r["status"] in OPEN_STATES for r in L["orders"]):
            raise SetupError("The last test order is still being confirmed with Kraken; it isn't sent twice.")
        if (L.get("test") or {}).get("ok") and not again:
            raise SetupError("The test order already worked; it isn't repeated.")
        k = client or client_from_key()
        if not k:
            raise SetupError("No Kraken key saved yet. Run LIVE_SETUP.cmd first.")
        now = now or now_ts()

        def save():
            save_live(L, path)

        r = new_rec(L, kind="test", book="plan", sym="BTC", side="buy", how="now", usd=usd, exec="taker", status="approved",
                    approved_ts=now, approved_by="you (test order)", reason=f"Test: buy {money(usd)} of Bitcoin to prove the connection works.")
        pairs, tick = _pairs_and_prices(L, k, s, extra={"BTC"})
        place_one(L, r, k, pairs, tick, k.balances(), now, s, save)
        if r["status"] in ("sent", "placed"):
            if client is None:
                time.sleep(2)                               # give Kraken a moment to report the fill
            reconcile(L, k, now)
        ok = r.get("filled_qty", 0) > 0
        L["test"] = {"ts": now, "id": r["id"], "ok": ok, "qty": r.get("filled_qty", 0), "price": r.get("avg_price"),
                     "note": "" if ok else (r.get("note") or "the test order did not fill")}
        log(L, "Test order worked: " + (f"bought {r['filled_qty']:g} BTC at about {C.px(r.get('avg_price') or 0)}." if ok else L["test"]["note"]))
        write_csv(L, side_path(path, "live_trades.csv"))
        save()
        return L["test"]


def start(path=None, paper_path=None, now=None):
    """Loads Claude's plan: catch-up buys for what the challenge already holds, plus every open order.
    In APPROVE mode they all wait for your OK."""
    path = path or LIVE_PATH
    with C.Lock(path, wait=60):
        L = load_live(path)
        if not L or not (L.get("test") or {}).get("ok"):
            raise SetupError("Run the $10 test order first, so we know the connection works.")
        if L.get("started_ts"):
            return L
        P = C.load(paper_path)
        if not P or P.get("version") != C.VERSION:
            raise SetupError("Claude's challenge ledger is missing or out of date. Run the latest installer.")
        now = now or now_ts()
        L.update(started_ts=now, enabled=True)
        _, ppos, _ = C.state(P)
        mine = positions(L)
        auto = L.get("mode") == "auto"
        for p in ppos.values():
            usd = round(p["cost"] * L["scale"] - (0 if p["kind"] == "stock" else mine.get(p["sym"], {}).get("cost", 0)), 2)
            if usd < 5:
                continue
            why = (f"Catch-up: Claude's challenge bought {money(p['cost'])} of {p['sym']} on {C.short_date(p['opened_ts'])}; "
                   f"this buys the same dollars now at today's price.")
            if p["kind"] == "stock":
                new_rec(L, kind="catchup", status="manual", venue="your broker", sym=p["sym"], side="buy", how="now", usd=usd, reason=why)
            else:
                new_rec(L, kind="catchup", sym=p["sym"], side="buy", how="now", usd=usd, reason=why,
                        **({"status": "approved", "approved_ts": now, "approved_by": "auto mode"} if auto else {}))
        mirror(L, P, now)
        log(L, "Live trading started. Claude's plan is loaded" + (" and AUTO mode is on." if auto else "; every buy is waiting for your OK."))
        save_live(L, path)
        return L


def _update(path, fn):
    path = path or LIVE_PATH
    with C.Lock(path, wait=60):
        L = load_live(path)
        if not L:
            raise SetupError("Live trading isn't set up yet.")
        out = fn(L)
        save_live(L, path)
        return out


def approve(ids="all", path=None, who="you"):
    def fn(L):
        n, now = 0, now_ts()
        for r in L["orders"]:
            if r["status"] == "awaiting_approval" and (ids == "all" or r["id"] in ids):
                r.update(status="approved", approved_ts=now, approved_by=who); n += 1
        if n:
            log(L, f"You approved {n} order{'s' if n != 1 else ''}.")
        return n
    return _update(path, fn)


def reject(ids, path=None):
    def fn(L):
        n = 0
        for r in L["orders"]:
            if r["id"] in ids and r["status"] in WAITING:
                r.update(status="rejected", note="you said no", closed_ts=now_ts()); n += 1
                log(L, f"You said no to: {describe(r)}")
        return n
    return _update(path, fn)


def mark_manual(rid, done, path=None):
    def fn(L):
        for r in L["orders"]:
            if r["id"] == rid and r["status"] == "manual":
                r.update(status="done (manual)" if done else "skipped", closed_ts=now_ts())
                log(L, ("You placed: " if done else "Skipped: ") + describe(r))
                return True
        return False
    return _update(path, fn)


def pause(path=None, client=None):
    """Pause BUYING: no buy can fill while paused. Buys already resting on Kraken come off (they go back on when you
    resume). Stop-losses stay on Kraken and the exits keep working (D-025)."""
    path = path or LIVE_PATH
    with C.Lock(path, wait=60):
        L = load_live(path)
        if not L:
            raise SetupError("Live trading isn't set up yet.")
        L["buying_paused"] = True
        n = 0
        for r in L["orders"]:
            if r["side"] == "buy" and r["status"] in OPEN_STATES and not r.get("cancel_wanted"):
                r["cancel_wanted"] = PAUSED; r.pop("requeue", None); n += 1
        log(L, "Buying paused: no buy can fill while paused" + (f"; taking {n} resting buy{'s' if n != 1 else ''} off Kraken "
            "(they go back on when you resume)" if n else "") + ". Stop-losses stay on Kraken and the exits keep working.")
        k = None
        try:
            k = client or (client_from_key() if n else None)
        except Exception:                               # no key / no network here: the next pass (seconds away) does it
            k = None
        if k and n:
            try:
                process_cancels(L, k, now_ts())
                reconcile(L, k, now_ts())
            except (KrakenError, NetworkError) as e:
                log(L, f"Couldn't reach Kraken to take the buys off yet ({e}); the next pass does it.")
        save_live(L, path)
        return L


def resume(path=None):
    def fn(L):
        if L.get("kill_pending"):
            raise SetupError("The emergency stop is still cancelling orders on Kraken; try again in a minute.")
        L["buying_paused"] = False
        L["enabled"] = True
        L.pop("kill_ts", None)
        log(L, "Resumed: buying allowed again.")
    return _update(path, fn)


def cancel_buys(path=None, client=None):
    """Takes every waiting BUY off Kraken and back to 'waiting for your OK'. Stop-losses and sales are not touched."""
    path = path or LIVE_PATH
    with C.Lock(path, wait=60):
        L = load_live(path)
        if not L:
            raise SetupError("Live trading isn't set up yet.")
        k = client or client_from_key()
        now = now_ts()
        n = 0
        for r in L["orders"]:
            if r["side"] != "buy":
                continue
            if r["status"] in OPEN_STATES and (r.get("txid") or r.get("cl_ord_id")):
                r["cancel_wanted"] = "you cancelled the waiting buys"; r.pop("requeue", None); n += 1
            elif r["status"] == "approved" and not r.get("venue"):
                r.update(status="awaiting_approval", note="you cancelled the waiting buys: needs a fresh OK"); r.pop("next_leg", None); n += 1
        if k:
            process_cancels(L, k, now)
        log(L, f"Cancelled {n} waiting buy{'s' if n != 1 else ''}. Stop-losses and sales were not touched.")
        save_live(L, path)
        return n


def set_mode(mode, typed=None, path=None):
    """APPROVE: new buys wait for your OK. AUTO: Tideline trades on its own inside its limits (you type AUTO to switch it on)."""
    def fn(L):
        now = now_ts()
        if mode == "auto":
            if (typed or "").strip() != "AUTO":
                raise SetupError("To switch AUTO on, type AUTO in capital letters.")
            if not L.get("started_ts"):
                raise SetupError("Start live trading first (load Claude's plan), then switch AUTO on.")
            n = 0
            for r in L["orders"]:
                if r["status"] == "awaiting_approval" and not r.get("venue"):
                    r.update(status="approved", approved_ts=now, approved_by="auto mode"); n += 1
            L["mode"] = "auto"
            log(L, f"AUTO mode on: Tideline now trades without waiting for your OK, inside its limits. "
                   f"{n} waiting order{'s' if n != 1 else ''} approved.")
            notify(L, "Tideline: AUTO mode is on", f"{n} waiting orders approved. Stop button: dashboard, or python live.py kill.")
        elif mode == "approve":
            L["mode"] = "approve"
            log(L, "APPROVE mode: new buys wait for your OK again. Exits stay automatic.")
        else:
            raise SetupError("Mode must be auto or approve.")
        return L["mode"]
    return _update(path, fn)


def reset_breaker(path=None):
    def fn(L):
        if not L.get("breaker"):
            return False
        L["breaker_base"] = pnl(L)
        L["equity_peak"] = L["budget_usd"] + pnl(L)      # the next trip is measured from here
        L["breaker"] = None
        log(L, "Circuit breaker reset by you: new buys are allowed again.")
        return True
    return _update(path, fn)


def alerts(on, path=None):
    """Phone alerts through the free ntfy app: subscribe to the topic this returns."""
    def fn(L):
        a = L.get("alerts") or {}
        if on:
            a.setdefault("topic", "tideline-" + os.urandom(8).hex())
            a["on"] = True
            notify(L, "Tideline alerts are on", "You'll get a message here for every buy, sale, stop and warning.")
            log(L, f"Phone alerts on (ntfy topic {a['topic']}).")
        else:
            a["on"] = False
            log(L, "Phone alerts off.")
        L["alerts"] = a
        return a
    return _update(path, fn)


KILL_FLAG = "KILL_REQUESTED"


def _kill_locked(L, k, now, first=None):
    """The emergency stop, inside the ledger lock. The stop itself is recorded first, so it holds even if Kraken
    can't be reached; cancelling is best-effort and the trading pass keeps at it until nothing is left (D-022)."""
    first = (not L.get("kill_pending")) if first is None else first
    L.update(enabled=False, mode="approve", kill_pending=True, kill_ts=L.get("kill_ts") or now)
    for r in L["orders"]:
        if r["status"] == "approved":
            if str(r.get("kind", "")).startswith("exit-"):
                r.update(status="cancelled", note="emergency stop (the exits come back when you resume)", closed_ts=now)
            else:
                r.update(status="awaiting_approval", note="stopped: needs a fresh OK")
            r.pop("next_leg", None)
        if r["status"] in OPEN_STATES:
            r["cancel_wanted"] = "emergency stop"; r.pop("requeue", None)
    n, errors = 0, []
    if k:
        done = set()
        for r in L["orders"]:
            if r["status"] in OPEN_STATES and (r.get("txid") or r.get("cl_ord_id")):
                try:
                    k.cancel(txid=r["txid"]) if r.get("txid") else k.cancel(cl_ord_id=r["cl_ord_id"])
                    n += 1
                except KrakenError as e:
                    if not e.has("unknown order"):
                        errors.append(str(e))
                except Exception as e:
                    errors.append(f"{type(e).__name__}: {e}")
                done.add(r.get("txid"))
        try:
            for txid, info in k.open_orders().items():      # anything else carrying Tideline's id
                if str(info.get("cl_ord_id") or "").startswith(CL_PREFIX) and txid not in done:
                    try:
                        k.cancel(txid=txid); n += 1
                    except KrakenError as e:
                        if not e.has("unknown order"):
                            errors.append(str(e))
        except Exception as e:
            errors.append(f"{type(e).__name__}: {e}")
        try:
            reconcile(L, k, now)
        except Exception as e:
            errors.append(f"{type(e).__name__}: {e}")
        if not errors and not [r for r in L["orders"] if r["status"] in OPEN_STATES]:
            L["kill_pending"] = False
    else:
        errors.append("no Kraken key on this PC")
    L["kill_errors"] = errors[:3]
    if first:
        log(L, f"EMERGENCY STOP: trading stopped and back to APPROVE mode; cancelled {n} Tideline order{'s' if n != 1 else ''} on Kraken"
               + (f"; still trying ({errors[0]})" if errors else "") + ". Your coins stay in your account, without stop-losses until you resume.")
        notify(L, "Tideline EMERGENCY STOP", f"Cancelled {n} orders" + (" (more to go; it keeps trying)" if errors else "")
               + ". Coins stay in your account without stop-losses until you resume.", urgent=True)
    return n, errors


def kill(path=None, client=None):
    """EMERGENCY STOP: cancels every Tideline order on Kraken, STOP-LOSSES TOO, stops trading, switches back to APPROVE mode,
    and sends approved buys back for a fresh OK. For a bug or a leaked key. To just stop buying, use pause().
    If the ledger is busy, the request is left as a flag that the next trading pass carries out within a minute."""
    path = path or LIVE_PATH
    try:
        lock = C.Lock(path, wait=20)
        lock.__enter__()
    except TimeoutError:
        request_kill(path)
        raise SetupError("A trading pass is running; the emergency stop is queued and happens within a minute.")
    try:
        L = load_live(path)
        if not L:
            raise SetupError("Live trading isn't set up yet.")
        first = not L.get("kill_pending")
        L.update(enabled=False, mode="approve", kill_pending=True)
        save_live(L, path)                                  # durable first, before talking to Kraken
        n, errors = _kill_locked(L, client or client_from_key(), now_ts(), first=first)
        if errors:
            L["last_sync"] = {"ts": now_ts(), "ok": False, "error": f"emergency stop still cancelling: {errors[0]}"[:300]}
        save_live(L, path)
        return n
    finally:
        lock.__exit__(None, None, None)


def request_kill(path=None):
    with open(side_path(path, KILL_FLAG), "w", encoding="utf-8") as f:
        f.write(str(now_ts()))


def status(path=None, key_path=None):
    L = load_live(path)
    has_key = os.path.exists(key_path or KEY_PATH)
    s = settings()
    aps = A.settings(s)
    if not L:
        return {"setup": has_key, "started": False, "test": None, "enabled": False, "mode": "approve"}
    prices = L.get("prices", {})
    ex = L.get("exits", {})
    pos = []
    for sym, p in sorted(positions(L).items()):
        price = prices.get(sym)
        value = p["qty"] * price if price else None
        st = ex.get(sym) or {}
        on_kraken = [r for r in L["orders"] if r["sym"] == sym and r.get("kind") == "exit-hard" and r["status"] in ("placed", "partial")]
        pos.append({"sym": sym, "qty": p["qty"], "cost": p["cost"], "avg": p["cost"] / p["qty"], "price": price, "value": value,
                    "pnl_pct": (value / p["cost"] - 1) * 100 if value else None, "core": sym in CORE and p.get("book") == "plan",
                    "book": p.get("book"), "soft": st.get("soft"), "hard_level": st.get("hard"),
                    "hard": float(on_kraken[0]["sent_price"]) if on_kraken and on_kraken[0].get("sent_price") else None,
                    "no_stop": not on_kraken, "room_pct": (st.get("room") or 0) * 100,
                    "coverage_pct": round(coverage(L, sym, p["qty"]) * 100, 1),
                    "ownership": ((L.get("ownership") or {}).get(sym) or {}).get("confirmed") and (L.get("ownership") or {}).get(sym),
                    "tight": st.get("tight"), "part_done": st.get("part_done", False), "adds": st.get("adds", 0)})

    def item(r):
        lvl, cur = r.get("price"), prices.get(r["sym"])
        return {"id": r["id"], "desc": describe(r), "status": r["status"], "note": r.get("note", ""), "reason": r.get("reason", ""),
                "kind": r.get("kind"), "book": r.get("book") or "plan", "sym": r["sym"], "side": r["side"], "how": r.get("how"),
                "usd": r.get("usd"), "filled_qty": r.get("filled_qty", 0), "avg_price": r.get("avg_price"), "txid": r.get("txid"),
                "approved_by": r.get("approved_by"), "now": cur, "leg": r.get("leg"),
                "armed": r["status"] == "approved" and str(r.get("note", "")).startswith("armed"),
                "away_pct": (lvl / cur - 1) * 100 if lvl and cur and r.get("how") != "now" else None}
    by = lambda *st: [item(r) for r in L["orders"] if r["status"] in st]
    value = sum(x["value"] or 0 for x in pos)
    books = {}
    for x in pos:
        b = books.setdefault(x["book"] or "plan", {"cost": 0.0, "value": 0.0})
        b["cost"] += x["cost"]; b["value"] += x["value"] or 0.0
    scan = A.load_scan(side_path(path, "momentum_scan.json")) or {}
    news = C.load(side_path(path, "news_heat.json")) or {}
    fees = L.get("fees") or {}
    return {"setup": has_key, "started": bool(L.get("started_ts")), "enabled": L.get("enabled", False), "mode": L.get("mode", "approve"),
            "buying_paused": bool(L.get("buying_paused")), "books": {"plan": "live", **aps["books"]},
            "shadow": {"summary": A.shadow_summary(L), "recent": [dict(e) for e in L.get("shadow", [])[-12:][::-1]]},
            "test": L.get("test"), "budget": L["budget_usd"], "spent": spent(L), "reserved": reserved(L), "value": value,
            "pnl": value - spent(L), "kraken_usd": L.get("kraken_usd"), "positions": pos, "book_values": books,
            "breaker": L.get("breaker"), "fees": {"maker": fee_rate(L, "maker"), "taker": fee_rate(L, "taker"),
                                                  "volume30": fees.get("volume30"), "next_volume": fees.get("next_volume"),
                                                  "next_maker": fees.get("next_maker"), "next_taker": fees.get("next_taker")},
            "alerts": {"on": bool((L.get("alerts") or {}).get("on")), "topic": (L.get("alerts") or {}).get("topic"),
                       "server": s["ntfy_server"]},
            "momentum": {"day": scan.get("day"), "ts": scan.get("ts"), "checked": scan.get("checked"),
                         "signals": [{"sym": x["sym"], "close": x["close"], "surge": x["surge"]} for x in scan.get("signals", [])[:8]],
                         "on": aps["mom_on"]},
            "themes": {"ts": news.get("ts"), "heat": news.get("heat", {}), "hot": news.get("hot", []), "on": aps["theme_on"],
                       "headlines": news.get("headlines")},
            "awaiting": by("awaiting_approval"), "approved": by("approved"), "on_kraken": by(*OPEN_STATES), "manual": by("manual"),
            "unknown": [dict(item(r), since=r["unknown_since"]) for r in unknown_orders(L)],
            "ownership": [dict(v, sym=k_) for k_, v in (L.get("ownership") or {}).items() if v.get("confirmed")],
            "kill_pending": bool(L.get("kill_pending")), "kill_errors": L.get("kill_errors") or [],
            "heartbeat": C.load(side_path(path, "heartbeat.json")),
            "recent": [item(r) for r in sorted((r for r in L["orders"] if r["status"] in DONE_STATES),
                                                key=lambda r: -(r.get("closed_ts") or r["created_ts"]))[:25]],
            "events": L["events"][-80:][::-1], "last_sync": L.get("last_sync"),
            "trades_csv": os.path.exists(side_path(path, "live_trades.csv")),
            "limits": {k_: s[k_] for k_ in ("per_order_max_usd", "per_day_max_usd", "noncore_max_usd", "arm_pct")}}


# ---------------------------------------------------------------- the daily scan and the news (run outside the trading pass)
def run_scan(path=None, client=None, now=None, pause_s=1.0):
    """The daily momentum scan: every liquid Kraken coin, checked for a breakout on the last daily close."""
    s = settings(); aps = A.settings(s)
    k = client or client_from_key() or Kraken("", "", pause=0)
    delist = set(C.config().get("guards", {}).get("scheduled_delistings", []))
    return A.scan(k, now or now_ts(), aps, delist, out_path=side_path(path, "momentum_scan.json"), pause=pause_s)


def run_news(path=None, fetch_titles=None, now=None):
    """Reads the news feeds, scores each theme, keeps a daily history, and saves what's hot for the trading pass."""
    s = settings(); aps = A.settings(s)
    res = A.read_news(aps, _themes(), fetch_titles, history_path=side_path(path, "theme_history.json"), now=now)
    res["ts"] = now or now_ts()
    C.save(res, side_path(path, "news_heat.json"))
    A.record_news(res, side_path(path, "theme_history.json"))
    return res


# ---------------------------------------------------------------- command line
def main(argv):
    ap = argparse.ArgumentParser(description="Tideline live trading on Kraken")
    ap.add_argument("cmd"); ap.add_argument("ids", nargs="*")
    ap.add_argument("--from-file", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "setup":
            setup(from_file=a.from_file)
        elif a.cmd == "test-order":
            if input("This buys about $10 of real Bitcoin on Kraken. Type yes to go ahead: ").strip().lower() != "yes":
                print("Nothing bought."); return
            t = test_order()
            print("Test worked: bought %g BTC at about %s." % (t["qty"], C.px(t["price"] or 0)) if t["ok"] else "Test did not fill: " + t["note"])
        elif a.cmd == "start":
            L = start(); n = sum(1 for r in L["orders"] if r["status"] == "awaiting_approval")
            print(f"Plan loaded: {n} orders are waiting for your OK (dashboard, or: python live.py approve all).")
        elif a.cmd == "mode":
            want = (a.ids or [""])[0].lower()
            typed = input("Type AUTO (capital letters) to let Tideline trade without asking: ") if want == "auto" else None
            print("mode:", set_mode(want, typed))
        elif a.cmd == "approve":
            print("approved", approve("all" if a.ids in ([], ["all"]) else a.ids))
        elif a.cmd == "reject":
            print("rejected", reject(a.ids))
        elif a.cmd in ("done", "skip"):
            print("ok" if mark_manual(a.ids[0], a.cmd == "done") else "no such manual step")
        elif a.cmd == "pause":
            pause(); print("buying paused (stops and exits keep working)")
        elif a.cmd == "resume":
            resume(); print("resumed")
        elif a.cmd == "cancel-buys":
            print("cancelled", cancel_buys(), "waiting buys (stops untouched)")
        elif a.cmd == "kill":
            print("cancelled", kill(), "orders; paused; APPROVE mode")
        elif a.cmd == "reset-breaker":
            print("breaker reset" if reset_breaker() else "the breaker wasn't on")
        elif a.cmd == "alerts":
            res = alerts((a.ids or ["on"])[0].lower() == "on")
            print("alerts", "on" if res.get("on") else "off", "- in the ntfy app, subscribe to:", res.get("topic"))
        elif a.cmd == "scan":
            res = run_scan()
            print(f"{res['checked']} coins checked; signals: " + (", ".join(f"{x['sym']} ({x['surge']:.1f}x volume)" for x in res["signals"]) or "none"))
        elif a.cmd == "news":
            res = run_news()
            print("hot themes:", ", ".join(res["hot"]) or "none", "| heat:", json.dumps(res["heat"]))
        elif a.cmd == "sync":
            L = sync(); print(json.dumps((L or {}).get("last_sync")))
        elif a.cmd == "forget-key":
            print("key deleted" if forget_key() else "no key saved")
        elif a.cmd == "status":
            st = status()
            print(json.dumps({k_: st.get(k_) for k_ in ("setup", "started", "enabled", "mode", "test", "spent", "reserved", "pnl",
                                                         "kraken_usd", "breaker", "last_sync")}, indent=1))
            for g in ("awaiting", "approved", "on_kraken", "manual"):
                for x in st.get(g, []):
                    print(f"  [{g}] {x['id']}: {x['desc']}" + (f" ({x['note']})" if x["note"] else ""))
        else:
            raise SystemExit("unknown command; see the top of live.py")
    except SetupError as e:
        print("Stopped:", e); sys.exit(2)
    except NetworkError as e:
        print("Couldn't reach Kraken:", e, "- check the internet connection and try again."); sys.exit(3)
    except KrakenError as e:
        print("Kraken said:", e); sys.exit(4)


if __name__ == "__main__":
    main(sys.argv[1:])
