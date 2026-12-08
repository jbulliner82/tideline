#!/usr/bin/env python3
"""Claude's paper challenge (Tideline Crypto Radar, Bluegill Labs) - ledger version 2.

The ledger is a log of ORDERS. Each order records when Claude placed it and why. Fills come only
from public price history (Kraken for crypto, Yahoo Finance for stocks), using price bars that
START AFTER the order was placed, so every fill can be re-checked and nothing can be back-dated:
  market      -> open of the next bar
  limit buy   -> first later bar whose low  <= limit; price = min(bar open, limit)
  limit sell  -> first later bar whose high >= limit; price = max(bar open, limit)
  stop sell   -> first later bar whose low  <= stop;  price = min(bar open, stop)   (gaps count against us)
  stop buy    -> first later bar whose high >= stop;  price = max(bar open, stop)   (gaps count against us)
Stock bars exist only during regular market hours (9:30 a.m. to 4:00 p.m. New York time, no
holidays), so stock orders can only fill while the market is open.

Costs: 0.5% per side on every fill (1% round trip) for fees and slippage.
Money rules:
  * Buy orders reserve their cash when placed, so open orders can never overspend.
  * No single non-core position may cost more than 10% of the starting pot. Core: BTC, ETH, SOL, SPY.
  * Automatic rules on every non-core position, from the bar after each buy:
    sell half at +50% over cost, sell the rest at -40% under cost.
Benchmarks: the starting cash put into Bitcoin and into SPY at the start under the same costs, and
the starting cash in savings at 3.5% a year.
The five crypto buys and the Bitcoin benchmark of Dec 5, 2026 21:36 UTC were filled under version 1
(the live ask at the moment of the call) and are kept exactly as filled; nothing is re-priced.

CLI (run from the tideline folder):
  python challenge.py status
  python challenge.py buy  SYM USD "reason" [--stock] [--limit P | --stop P] [--from YYYY-MM-DD] [--until YYYY-MM-DD]
  python challenge.py sell SYM QTY|all|50% "reason" [--stock] [--limit P | --stop P] [--until YYYY-MM-DD]
  python challenge.py cancel ORDER_ID "reason"
  python challenge.py note "text"
  python challenge.py import FILE      # merge Claude's orders and notes made on another copy
  python challenge.py migrate          # upgrade a version-1 ledger in place
"""
import argparse, json, os, sys, time, datetime as dt, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "data", "challenge.json")
VERSION = 2
FEE = 0.005
RULES = {"core": ["BTC", "ETH", "SOL", "SPY"], "cap_pct": 10, "tp_mult": 1.5, "tp_fraction": "50%",
         "stop_mult": 0.6, "fee_per_side": FEE}
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}
KR = "https://api.kraken.com/0/public/"
KRAKEN_PAIR = {"BTC": "XXBTZUSD", "XBT": "XXBTZUSD", "ETH": "XETHZUSD"}
DAY = 86400

# ---------------------------------------------------------------- small helpers
def now_ts():
    return int(time.time())

def day_ts(s, hour=0):
    d = dt.date.fromisoformat(s)
    return int(dt.datetime(d.year, d.month, d.day, hour, tzinfo=dt.timezone.utc).timestamp())

def short_date(ts):
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%b %d").replace(" 0", " ")

def key(o):
    return f"{o['kind']}:{o['sym']}"

def money(x):
    return f"${x:,.0f}" if abs(x) >= 100 else f"${x:,.2f}"

def px(x):
    if x >= 1000:
        return f"${x:,.0f}"
    if x >= 1:
        return f"${x:,.0f}" if abs(x - round(x)) < 1e-9 else f"${x:,.2f}"
    return f"${x:.5g}"

def new_id(L, sym):
    have = {o["id"] for o in L["orders"]}
    while True:
        i = f"{sym.lower()}-{os.urandom(2).hex()}"
        if i not in have:
            return i

# ---------------------------------------------------------------- safe file handling
_K32 = None


def _k32():
    """Windows kernel32 with exact function signatures (handles are pointer-sized on 64-bit Windows)."""
    global _K32
    if _K32 is None:
        import ctypes
        from ctypes import wintypes
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]; k.OpenProcess.restype = wintypes.HANDLE
        k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        k.GetExitCodeProcess.restype = wintypes.BOOL
        k.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        k.GetProcessTimes.restype = wintypes.BOOL
        k.CloseHandle.argtypes = [wintypes.HANDLE]; k.CloseHandle.restype = wintypes.BOOL
        k.GetLastError.restype = wintypes.DWORD
        k.GetTickCount64.restype = ctypes.c_ulonglong
        _K32 = k
    return _K32


def _pid_alive(pid):
    """Is this process still running? (A lock is only stale when its owner has died.)"""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        k32 = _k32()
        h = k32.OpenProcess(0x1000, False, pid)            # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ctypes.get_last_error() == 5            # access denied: it exists
        code = wintypes.DWORD()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == 259              # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _boot_time():
    """When this computer last started (unix seconds), or None if unknown."""
    try:
        if os.name == "nt":
            return time.time() - _k32().GetTickCount64() / 1000.0
        with open("/proc/stat", encoding="ascii") as f:
            for line in f:
                if line.startswith("btime "):
                    return float(line.split()[1])
    except Exception:
        pass
    return None


def _proc_start(pid):
    """When process `pid` started (unix seconds), or None if unknown. A lock records its owner's start time,
    so a process that later got the same ID (after a crash or a restart) is never mistaken for the owner."""
    try:
        pid = int(pid)
        if pid <= 0:
            return None
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            k32 = _k32()
            h = k32.OpenProcess(0x1000, False, pid)            # PROCESS_QUERY_LIMITED_INFORMATION
            if not h:
                return None
            try:
                t = [wintypes.FILETIME() for _ in range(4)]
                if not k32.GetProcessTimes(h, *(ctypes.byref(x) for x in t)):
                    return None
                return ((t[0].dwHighDateTime << 32) | t[0].dwLowDateTime) / 1e7 - 11644473600.0
            finally:
                k32.CloseHandle(h)
        with open(f"/proc/{pid}/stat", encoding="ascii", errors="replace") as f:
            ticks = int(f.read().rsplit(")", 1)[1].split()[19])
        boot = _boot_time()
        return None if boot is None else boot + ticks / os.sysconf("SC_CLK_TCK")
    except Exception:
        return None


_HELD = set()                                              # lock tokens this process holds right now


class Lock:
    """Cross-process lock so the dashboard, the daily run and the command line never overwrite each other.
    The lock file records who holds it: process ID, time, and that process's start time. It is taken over only
    when its owner is gone: the process has ended, the ID now belongs to a different process, or the computer
    restarted since. A slow pass is never overtaken while its process is running. Only when the owner can't be
    identified at all does a 6-hour last resort apply."""
    def __init__(self, path=None, wait=30, stale=6 * 3600):
        self.p = (path or PATH) + ".lock"; self.wait = wait; self.stale = stale; self.token = None

    def _abandoned(self):
        try:
            with open(self.p, encoding="utf-8") as f:
                txt = f.read().strip()
            mtime = os.path.getmtime(self.p)
        except OSError:
            return False
        age = time.time() - mtime
        parts = txt.split()
        try:
            pid = int(parts[0])
        except (ValueError, IndexError):
            return age > 30                                    # half-written lock file from a crash
        if not _pid_alive(pid):
            return True
        if pid == os.getpid():                                  # ours: abandoned unless we still hold that exact token
            return txt not in _HELD
        try:
            started = float(parts[-1]) if len(parts) >= 3 else None   # "pid ts [nonce] start"
        except ValueError:
            started = None
        now_started = _proc_start(pid)
        if started is not None and now_started is not None:
            return abs(now_started - started) > 2.0             # the ID belongs to another process now
        try:
            ts = float(parts[1])
        except (ValueError, IndexError):
            ts = mtime
        boot = _boot_time()
        if boot is not None and ts < boot - 60:
            return True                                         # written before the computer restarted
        return age > self.stale                                 # owner can't be identified: last resort

    def __enter__(self):
        t0 = time.time()
        os.makedirs(os.path.dirname(self.p) or ".", exist_ok=True)
        me = _proc_start(os.getpid())
        while True:
            token = f"{os.getpid()} {time.time():.3f} {os.urandom(4).hex()} {'-' if me is None else f'{me:.3f}'}"
            _HELD.add(token)                                   # held BEFORE the file shows it: no thread can see it unheld (V6)
            try:
                fd = os.open(self.p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, token.encode()); os.close(fd)
                self.token = token
                return self
            except FileExistsError:
                _HELD.discard(token)
                if self._abandoned():
                    try:
                        os.remove(self.p)
                    except OSError:
                        pass
                    continue
                if time.time() - t0 > self.wait:
                    raise TimeoutError("the ledger is busy (a trading pass is running); try again")
                time.sleep(0.2)

    def __exit__(self, *a):
        _HELD.discard(self.token)                               # from here on, a leftover file of ours counts as abandoned
        for i in range(10):
            try:
                with open(self.p, encoding="utf-8") as f:
                    mine = f.read().strip() == self.token
                if mine:
                    os.remove(self.p)                           # never remove a lock someone else now holds
                return
            except PermissionError:                             # Windows: someone is reading it this instant
                time.sleep(0.02)
            except OSError:
                return


def load(path=None):
    p = path or PATH
    if not os.path.exists(p):
        return None
    for i in range(20):
        try:
            with open(p, encoding="utf-8") as f:
                return json.load(f)
        except PermissionError:                            # Windows: the file is being replaced this instant
            time.sleep(0.05)
    with open(p, encoding="utf-8") as f:
        return json.load(f)

def save(L, path=None):
    p = path or PATH
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(L, f, indent=1)
    for i in range(60):                                    # Windows refuses the replace while a reader has it open
        try:
            os.replace(tmp, p)
            return
        except PermissionError:
            time.sleep(0.05)
    os.replace(tmp, p)

def config():
    """config.json if present; otherwise the published example (config.example.json)."""
    name = "config.json" if os.path.exists(os.path.join(HERE, "config.json")) else "config.example.json"
    try:
        with open(os.path.join(HERE, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

# ---------------------------------------------------------------- public price data
def http_json(url, tries=2, timeout=15):
    last = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return json.load(r)
        except Exception as e:
            last = e; time.sleep(1 + 2 * i)
    raise RuntimeError(f"price source unavailable ({last}): {url}")

def kraken_bars(sym, since_ts, now):
    """Finest Kraken interval whose 720-bar window still reaches back to since_ts."""
    age = now - since_ts
    for iv, max_age in ((5, 2.4 * DAY), (15, 7.4 * DAY), (60, 29.5 * DAY), (240, 119 * DAY), (1440, 10 ** 10)):
        if age < max_age:
            break
    r = http_json(KR + f"OHLC?pair={KRAKEN_PAIR.get(sym, sym + 'USD')}&interval={iv}")
    if r.get("error"):
        raise RuntimeError(f"Kraken {sym}: {r['error']}")
    rows = [v for k, v in r["result"].items() if k != "last"][0]
    return [{"ts": int(b[0]), "o": float(b[1]), "h": float(b[2]), "l": float(b[3]), "c": float(b[4]), "iv": iv} for b in rows]

def yahoo_bars(sym, since_ts, now):
    """Regular-session bars only (no pre-market or after-hours), finest interval that reaches since_ts."""
    age = now - since_ts
    if age < 4.5 * DAY:
        iv, rng, m = "5m", "5d", 5
    elif age < 28 * DAY:
        iv, rng, m = "5m", "1mo", 5
    elif age < 700 * DAY:
        iv, rng, m = "60m", "2y", 60
    else:
        iv, rng, m = "1d", "max", 1440
    j = http_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range={rng}&interval={iv}&includePrePost=false")
    r = j["chart"]["result"][0]; q = r["indicators"]["quote"][0]
    out = []
    for t, o, h, l, c in zip(r.get("timestamp") or [], q["open"], q["high"], q["low"], q["close"]):
        if None not in (o, h, l, c):
            out.append({"ts": int(t), "o": float(o), "h": float(h), "l": float(l), "c": float(c), "iv": m})
    return out

def real_bars(kind, sym, since_ts, now):
    return kraken_bars(sym, since_ts, now) if kind == "crypto" else yahoo_bars(sym, since_ts, now)

def _bucket(since, now):
    age = now - since
    for i, lim in enumerate((2.4 * DAY, 4.5 * DAY, 7.4 * DAY, 28 * DAY, 29.5 * DAY, 119 * DAY, 700 * DAY)):
        if age < lim:
            return i
    return 99

class Feed:
    """Caches price bars per symbol and resolution; filled before the ledger is locked."""
    def __init__(self, fn=real_bars, pause=0.35):
        self.fn = fn; self.pause = pause; self.cache = {}

    def __call__(self, kind, sym, since, now):
        k = (kind, sym, _bucket(since, now))
        if k not in self.cache:
            try:
                self.cache[k] = self.fn(kind, sym, since, now)
            except Exception:
                self.cache[k] = []         # source down: try again next refresh, never guess a price
            if self.pause:
                time.sleep(self.pause)     # stay well under Kraken/Yahoo rate limits
        return self.cache[k]

def last_price(kind, sym):
    if kind == "crypto":
        r = http_json(KR + f"Ticker?pair={KRAKEN_PAIR.get(sym, sym + 'USD')}")
        return float(list(r["result"].values())[0]["c"][0])
    j = http_json(f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=5d&interval=1d")
    return float(j["chart"]["result"][0]["meta"]["regularMarketPrice"])

# ---------------------------------------------------------------- ledger
def new_ledger(start_cash=20000.0, start_ts=None):
    t = start_ts or now_ts()
    return {"version": VERSION, "start_ts": t, "start_cash": start_cash, "rules": dict(RULES),
            "orders": [], "journal": [], "snapshots": [],
            "benchmarks": {"BTC": {"placed_ts": t, "fill": None}, "SPY": {"placed_ts": t, "fill": None}, "cash_apy": 0.035}}

def state(L):
    """Replay every fill in time order -> cash, positions, cash reserved by open buy orders."""
    cash = L["start_cash"]; pos = {}
    fills = sorted((o for o in L["orders"] if o["status"] == "filled"), key=lambda o: (o["fill"]["ts"], o["placed_ts"], o["id"]))
    for o in fills:
        f = o["fill"]; k = key(o)
        if o["side"] == "buy":
            cash -= f["usd"]
            p = pos.get(k)
            if p is None:
                p = pos[k] = {"sym": o["sym"], "kind": o["kind"], "qty": 0.0, "cost": 0.0, "opened_ts": f["ts"], "nbuys": 0}
            p["qty"] += f["qty"]; p["cost"] += f["usd"]; p["last_buy_ts"] = f["ts"]; p["nbuys"] += 1
        else:
            cash += f["usd"]
            p = pos.get(k)
            if p:
                frac = min(1.0, f["qty"] / p["qty"]) if p["qty"] > 0 else 1.0
                p["cost"] *= (1 - frac); p["qty"] -= f["qty"]
                if frac >= 1 - 1e-9 or p["qty"] <= 1e-12:
                    del pos[k]
    reserved = sum(o["usd"] for o in L["orders"] if o["status"] == "open" and o["side"] == "buy")
    return cash, pos, reserved

def cap_usd(L):
    return L["start_cash"] * L["rules"]["cap_pct"] / 100

def is_core(L, sym):
    return sym in L["rules"]["core"]

def place(L, side, sym, kind, reason, usd=None, qty=None, typ="market", limit=None, stop=None,
          active_ts=None, expires_ts=None, ts=None, origin="claude", auto=None, oid=None, sweep=None):
    """Validate and add an order. Raises ValueError with a plain-English reason if a rule blocks it.
    sweep: ids of open buy orders that turn into buy-now orders the moment this order fills."""
    sym = sym.upper(); ts = ts or now_ts()
    if sym == "XBT":
        sym = "BTC"
    if kind not in ("crypto", "stock") or side not in ("buy", "sell") or typ not in ("market", "limit", "stop"):
        raise ValueError("bad order type")
    if typ == "limit" and not limit:
        raise ValueError("a limit order needs a limit price")
    if typ == "stop" and not stop:
        raise ValueError("a stop order needs a stop price")
    if side == "buy" and sym in set(config().get("guards", {}).get("scheduled_delistings", [])):
        raise ValueError(f"{sym} is scheduled for delisting on Kraken")
    cash, pos, reserved = state(L)
    o = {"id": oid or new_id(L, sym), "placed_ts": ts, "sym": sym, "kind": kind, "side": side, "type": typ,
         "reason": reason, "origin": origin, "status": "open"}
    if side == "buy":
        usd = float(usd)
        if usd <= 0:
            raise ValueError("amount must be positive")
        if usd > cash - reserved + 1e-6:
            raise ValueError(f"not enough free cash: {money(cash - reserved)} free ({money(cash)} cash, {money(reserved)} held for open orders)")
        if not is_core(L, sym):
            committed = pos.get(f"{kind}:{sym}", {}).get("cost", 0) + sum(
                x["usd"] for x in L["orders"] if x["status"] == "open" and x["side"] == "buy" and x["sym"] == sym)
            if committed + usd > cap_usd(L) + 1e-6:
                raise ValueError(f"10% rule: {sym} would total {money(committed + usd)}; the limit is {money(cap_usd(L))}")
        o["usd"] = round(usd, 2)
    else:
        if qty is None:
            raise ValueError("a sell needs a quantity, 'all' or a percent like '50%'")
        o["qty"] = qty
    if sweep:
        have = {x["id"]: x for x in L["orders"]}
        for sid in sweep:
            if sid not in have or have[sid]["status"] != "open" or have[sid]["side"] != "buy":
                raise ValueError(f"sweep: {sid} is not an open buy order")
    for k_, v in (("limit", limit), ("stop", stop), ("active_ts", active_ts), ("expires_ts", expires_ts), ("auto", auto),
                  ("sweep", list(sweep) if sweep else None)):
        if v is not None:
            o[k_] = v
    L["orders"].append(o)
    return o

def cancel(L, oid, reason, ts=None):
    for o in L["orders"]:
        if o["id"] == oid:
            if o["status"] != "open":
                raise ValueError(f"{oid} is already {o['status']}")
            o.update(status="cancelled", closed_ts=ts or now_ts(), note=reason)
            return o
    raise ValueError(f"no order {oid}")

def note(L, text, ts=None):
    L["journal"].append({"ts": ts or now_ts(), "text": text})

# ---------------------------------------------------------------- fills
def trigger_price(o, b):
    t, s = o["type"], o["side"]
    if t == "market":
        return b["o"]
    if t == "limit":
        if s == "buy" and b["l"] <= o["limit"]:
            return min(b["o"], o["limit"])
        if s == "sell" and b["h"] >= o["limit"]:
            return max(b["o"], o["limit"])
    if t == "stop":
        if s == "sell" and b["l"] <= o["stop"]:
            return min(b["o"], o["stop"])
        if s == "buy" and b["h"] >= o["stop"]:
            return max(b["o"], o["stop"])
    return None

def start_of(o):
    return max(o["placed_ts"], o.get("active_ts") or 0)

def first_trigger(o, bars, now):
    start = start_of(o); end = min(o.get("expires_ts") or 10 ** 12, now)
    for b in bars:
        if b["ts"] < start:            # a bar must START at or after the order time: no peeking
            continue
        if b["ts"] > end:
            break
        p = trigger_price(o, b)
        if p is not None:
            return b["ts"], p, b["iv"]
    return None

def resolve_qty(q, held):
    if q == "all":
        return held
    if isinstance(q, str) and q.endswith("%"):
        return held * float(q[:-1]) / 100
    return min(float(q), held)

def apply_fill(L, o, ts, price, iv):
    cash, pos, reserved = state(L)
    k = key(o)
    if o["side"] == "buy":
        usd = o["usd"]
        if usd > cash + 1e-6:
            o.update(status="rejected", closed_ts=ts, note=f"not enough cash when it triggered ({money(cash)})"); return
        if not is_core(L, o["sym"]) and pos.get(k, {}).get("cost", 0) + usd > cap_usd(L) + 1e-6:
            o.update(status="rejected", closed_ts=ts, note="10% rule when it triggered"); return
        o["fill"] = {"ts": ts, "price": price, "qty": usd * (1 - FEE) / price, "usd": usd, "fee": round(usd * FEE, 4), "bar_minutes": iv}
    else:
        p = pos.get(k)
        if not p:
            o.update(status="cancelled", closed_ts=ts, note="nothing left to sell"); return
        q = resolve_qty(o["qty"], p["qty"])
        gross = q * price
        o["fill"] = {"ts": ts, "price": price, "qty": q, "usd": gross * (1 - FEE), "fee": round(gross * FEE, 4), "bar_minutes": iv}
    o["status"] = "filled"

def _last_sell_ts(L, k):
    ts = [o["fill"]["ts"] for o in L["orders"] if o["status"] == "filled" and o["side"] == "sell" and key(o) == k]
    return max(ts) if ts else now_ts()

def maintain_auto(L):
    """Keep exactly one 'sell half at +50%' and one 'sell the rest at -40%' order on every non-core position.
    IDs and start times come only from the fill history, so every copy of the ledger builds the same orders."""
    _, pos, _ = state(L)
    r = L["rules"]
    for o in L["orders"]:
        if o["status"] == "open" and o.get("auto") and key(o) not in pos:
            o.update(status="cancelled", closed_ts=_last_sell_ts(L, key(o)), note="position closed")
    for k, p in pos.items():
        if is_core(L, p["sym"]):
            continue
        avg = p["cost"] / p["qty"]
        tp_done = any(o.get("auto") == "tp" and o["status"] == "filled" and key(o) == k and o["fill"]["ts"] >= p["opened_ts"]
                      for o in L["orders"])
        want = {"stop": ("stop", avg * r["stop_mult"], "all", f"Rule: sell the rest if it falls 40% under cost ({px(avg)})")}
        if not tp_done:
            want["tp"] = ("limit", avg * r["tp_mult"], r["tp_fraction"], f"Rule: sell half at +50% over cost ({px(avg)})")
        for tag in ("stop", "tp"):
            oid = f"auto-{tag}-{p['kind']}-{p['sym'].lower()}-{p['opened_ts']}-{p['nbuys']}"
            for o in L["orders"]:
                if o["status"] == "open" and o.get("auto") == tag and key(o) == k and (o["id"] != oid or tag not in want):
                    o.update(status="cancelled", closed_ts=p["last_buy_ts"], note="replaced: cost basis changed")
            if tag in want and not any(o["id"] == oid for o in L["orders"]):
                typ, level, q, why = want[tag]
                place(L, "sell", p["sym"], p["kind"], why, qty=q, typ=typ, ts=p["last_buy_ts"] + 1, origin="rule", auto=tag,
                      oid=oid, limit=level if typ == "limit" else None, stop=level if typ == "stop" else None)

def run_sweep(L, trigger):
    """The trigger order filled: every dip order it lists that is still waiting becomes a buy-now order.
    The new orders start on the NEXT bar (no buying at a price from before the trigger) and their ids are
    fixed, so every copy of the ledger builds the same ones."""
    t = trigger["fill"]["ts"]
    level = trigger.get("stop") or trigger.get("limit") or trigger["fill"]["price"]
    have = {x["id"]: x for x in L["orders"]}
    for sid in trigger["sweep"]:
        x = have.get(sid)
        if not x or x["status"] != "open":
            continue
        x.update(status="cancelled", closed_ts=t, note=f"moved into a buy-now order: {trigger['sym']} reached {px(level)}")
        L["orders"].append({"id": f"sweep-{sid}", "placed_ts": t + 1, "sym": x["sym"], "kind": x["kind"], "side": "buy",
                            "type": "market", "usd": x["usd"], "origin": "sweep", "status": "open", "swept_from": sid,
                            "reason": f"Recovery trigger: {trigger['sym']} reached {px(level)}, so this buys now instead of waiting ({describe(x)})."})

def settle(L, bars_fn=None, now=None):
    """Fill every order whose condition was met, earliest event first. Deterministic from public data."""
    now = now or now_ts()
    if isinstance(bars_fn, Feed):
        feed = bars_fn
    else:
        feed = Feed(bars_fn or real_bars, pause=0.35 if bars_fn in (None, real_bars) else 0)
    for _ in range(1000):
        maintain_auto(L)
        best = None
        for o in L["orders"]:
            if o["status"] != "open":
                continue
            t = first_trigger(o, feed(o["kind"], o["sym"], start_of(o), now), now)
            if t:
                rank = (t[0], o["placed_ts"], o["id"])    # ties: earlier order first; a stop before a take-profit
                if best is None or rank < best[0]:
                    best = (rank, t, o)
        if not best:
            break
        _, (ts, price, iv), o = best
        apply_fill(L, o, ts, price, iv)
        if o["status"] == "filled" and o.get("sweep"):
            run_sweep(L, o)
    for o in L["orders"]:
        if o["status"] == "open" and o.get("expires_ts") and o["expires_ts"] < now:
            o.update(status="expired", closed_ts=o["expires_ts"])
    for name, kind in (("BTC", "crypto"), ("SPY", "stock")):
        b = L["benchmarks"].get(name)
        if b and not b.get("fill"):
            t = first_trigger({"type": "market", "side": "buy", "placed_ts": b["placed_ts"]}, feed(kind, name, b["placed_ts"], now), now)
            if t:
                b["fill"] = {"ts": t[0], "price": t[1], "qty": L["start_cash"] * (1 - FEE) / t[1], "bar_minutes": t[2]}
    return L

# ---------------------------------------------------------------- reading the ledger
def describe(o):
    sym = o["sym"]
    if o["side"] == "buy":
        what = f"Buy {money(o['usd'])} {sym}"
        cond = {"market": "at the next price" + (" (next market open)" if o["kind"] == "stock" else ""),
                "limit": f"if it drops to {px(o.get('limit', 0))}",
                "stop": f"if it climbs to {px(o.get('stop', 0))}"}[o["type"]]
    else:
        q = o["qty"]
        amt = "all" if q == "all" else ("half" if q == "50%" else q if isinstance(q, str) else f"{q:g}")
        what = f"Sell {amt} {sym}"
        cond = {"market": "at the next price", "limit": f"at {px(o.get('limit', 0))}",
                "stop": f"if it falls to {px(o.get('stop', 0))}"}[o["type"]]
    s = f"{what} {cond}"
    if o.get("active_ts") and o["active_ts"] > now_ts():
        s += f", starting {short_date(o['active_ts'])}"
    if o.get("expires_ts"):
        s += f", until {short_date(o['expires_ts'])}"
    return s

def scoreboard(L, prices, now=None):
    now = now or now_ts()
    cash, pos, reserved = state(L)
    open_orders = [o for o in L["orders"] if o["status"] == "open"]
    rows, mv = [], 0.0
    stale = []
    for k, p in pos.items():
        price = prices.get(k)
        if not price:                                                # no quote right now: never value it at zero (P1-03)
            price = (L.get("last_prices") or {}).get(k) or p["cost"] / p["qty"]
            stale.append(p["sym"])
        v = p["qty"] * price * (1 - FEE)                              # what it would sell for, after the 0.5% exit cost
        mv += v
        auto = {o["auto"]: o.get("limit") or o.get("stop") for o in open_orders if o.get("auto") and key(o) == k}
        rows.append({"sym": p["sym"], "kind": p["kind"], "qty": p["qty"], "cost": p["cost"], "avg": p["cost"] / p["qty"],
                     "price": price, "value": v, "pnl_pct": (v / p["cost"] - 1) * 100, "stale": p["sym"] in stale,
                     "core": is_core(L, p["sym"]), "take_half_at": auto.get("tp"), "stop_at": auto.get("stop")})
    total = cash + mv
    days = (now - L["start_ts"]) / DAY
    bench = {}
    for name, label in (("BTC", "Bitcoin"), ("SPY", "S&P 500 (SPY)")):
        b = L["benchmarks"].get(name) or {}
        price = prices.get(("crypto:" if name == "BTC" else "stock:") + name)
        if b.get("fill") and price:
            bench[label] = b["fill"]["qty"] * price * (1 - FEE)
    bench["Savings 3.5%"] = L["start_cash"] * (1 + L["benchmarks"].get("cash_apy", 0.035)) ** (max(days, 0) / 365)
    start = dt.datetime.fromtimestamp(L["start_ts"], dt.timezone.utc).date()
    goals = [{"name": "30 days", "date": str(start + dt.timedelta(days=30))},
             {"name": "1 year", "date": str(start + dt.timedelta(days=365))},
             {"name": "5 years", "date": str(start + dt.timedelta(days=5 * 365 + 1))}]
    orders_out = []
    for o in sorted(open_orders, key=lambda o: (o.get("origin") == "rule", o["sym"], o["placed_ts"])):
        level = o.get("limit") or o.get("stop")
        now_px = prices.get(key(o))
        orders_out.append({"id": o["id"], "desc": describe(o), "sym": o["sym"], "kind": o["kind"], "side": o["side"],
                           "type": o["type"], "usd": o.get("usd"), "level": level, "now": now_px, "origin": o.get("origin"),
                           "away_pct": (level / now_px - 1) * 100 if level and now_px else None, "reason": o["reason"]})
    log = [{"ts": o["fill"]["ts"], "kind": "fill", "side": o["side"], "sym": o["sym"], "price": o["fill"]["price"],
            "usd": o["fill"]["usd"], "reason": o["reason"], "id": o["id"]} for o in L["orders"] if o["status"] == "filled"]
    log += [{"ts": o["closed_ts"], "kind": o["status"], "side": o["side"], "sym": o["sym"], "price": None,
             "usd": o.get("usd"), "reason": f"{describe(o)}. {o.get('note', '')}", "id": o["id"]}
            for o in L["orders"] if o["status"] in ("cancelled", "rejected", "expired") and o.get("origin") != "rule"]
    log += [{"ts": o["placed_ts"], "kind": "placed", "side": o["side"], "sym": o["sym"], "price": None, "usd": o.get("usd"),
             "reason": f"{describe(o)}. {o['reason']}", "id": o["id"]}
            for o in L["orders"] if o.get("origin") != "rule" and o["status"] == "open"]
    log += [{"ts": j["ts"], "kind": "note", "side": "", "sym": "", "price": None, "usd": None, "reason": j["text"], "id": ""}
            for j in L["journal"]]
    return {"valuation_complete": not stale, "stale_prices": stale,
            "total": total, "cash": cash, "reserved": reserved, "free_cash": cash - reserved, "invested": mv,
            "change_pct": (total / L["start_cash"] - 1) * 100, "positions": sorted(rows, key=lambda r: -(r["value"] or 0)),
            "open_orders": orders_out, "benchmarks": bench, "log": sorted(log, key=lambda x: -x["ts"]), "goals": goals,
            "days": round(days, 1), "start": str(start), "start_cash": L["start_cash"],
            "fees_paid": sum(o["fill"]["fee"] for o in L["orders"] if o["status"] == "filled"),
            "snapshots": L.get("snapshots", []), "rules": L["rules"], "version": L.get("version", 1)}

def needed_symbols(L):
    _, pos, _ = state(L)
    need = {(p["kind"], p["sym"]) for p in pos.values()} | {("crypto", "BTC"), ("stock", "SPY")}
    need |= {(o["kind"], o["sym"]) for o in L["orders"] if o["status"] == "open"}
    return need

def live_prices(L, fn=last_price):
    out = {}
    for kind, sym in sorted(needed_symbols(L)):
        try:
            out[f"{kind}:{sym}"] = fn(kind, sym)
        except Exception:
            pass
    return out

def snapshot(L, sb):
    d = dt.date.today().isoformat()
    snap = {"date": d, "total": round(sb["total"], 2), **{k: round(v, 2) for k, v in sb["benchmarks"].items()}}
    if L["snapshots"] and L["snapshots"][-1]["date"] == d:
        L["snapshots"][-1] = snap
    else:
        L["snapshots"].append(snap)

def refresh(path=None, feed=None, price_fn=last_price):
    """Settle, value, snapshot, save. Used by the dashboard and the daily run.
    All downloading happens before the ledger is locked; the locked part takes milliseconds."""
    L = load(path)
    if not L:
        return None
    if L.get("version") != VERSION:
        return {"error": "The challenge ledger is an old version. Run the latest Tideline installer."}
    now = now_ts(); feed = feed or Feed()
    for o in L["orders"]:
        if o["status"] == "open":
            feed(o["kind"], o["sym"], start_of(o), now)
    for name, kind in (("BTC", "crypto"), ("SPY", "stock")):
        b = L["benchmarks"].get(name)
        if b and not b.get("fill"):
            feed(kind, name, b["placed_ts"], now)
    prices = live_prices(L, price_fn)
    with Lock(path):
        L = load(path)                 # reload: an order may have been placed while we were downloading
        settle(L, feed, now=now)
        sb = scoreboard(L, prices, now)
        snapshot(L, sb); save(L, path)
    sb["snapshots"] = L["snapshots"]
    return sb

# ---------------------------------------------------------------- copies and upgrades
def merge(L, other):
    """Bring in Claude's orders and notes made on another copy of the ledger (matched by order id).
    Rule and sweep orders are never copied: each copy rebuilds identical ones from its own fills."""
    have = {o["id"]: o for o in L["orders"]}
    added = changed = 0
    for o in other.get("orders", []):
        if o.get("origin") in ("rule", "sweep"):
            continue
        mine = have.get(o["id"])
        if mine is None:
            L["orders"].append(json.loads(json.dumps(o))); added += 1
        elif mine["status"] == "open" and o["status"] != "open":
            mine.clear(); mine.update(json.loads(json.dumps(o))); changed += 1
    seen = {j["text"] for j in L["journal"]}
    for j in other.get("journal", []):
        if j["text"] not in seen:
            L["journal"].append(dict(j)); seen.add(j["text"]); added += 1
    L["journal"].sort(key=lambda j: j["ts"])
    for name in ("BTC", "SPY"):
        theirs = other.get("benchmarks", {}).get(name) or {}
        if theirs.get("fill") and not (L["benchmarks"].get(name) or {}).get("fill"):
            L["benchmarks"][name] = json.loads(json.dumps(theirs))
    if not L.get("snapshots") and other.get("snapshots"):
        L["snapshots"] = list(other["snapshots"])
    L["orders"].sort(key=lambda o: (o["placed_ts"], o["id"]))
    return added, changed

def migrate_v1(old, ts=None):
    """Version-1 ledger -> version 2. Fills are copied exactly; waiting stock orders become open market orders."""
    if old.get("version") == VERSION:
        return old
    L = new_ledger(old["start_cash"], start_ts=old["start_ts"])
    for t in old.get("trades", []):
        o = {"id": f"v1-{t['side']}-{t['sym'].lower()}-{t.get('placed_ts', t['ts'])}", "placed_ts": t.get("placed_ts", t["ts"]),
             "sym": "BTC" if t["sym"] == "XBT" else t["sym"], "kind": t.get("kind", "crypto"), "side": t["side"], "type": "market",
             "reason": t.get("reason", ""), "origin": "claude", "status": "filled",
             "fill": {"ts": t["ts"], "price": t["price"], "qty": t["qty"], "usd": t["usd"], "fee": t["fee"], "bar_minutes": 0,
                      "basis": "version 1: live ask (buys) or bid (sells) at the moment of the call"}}
        if t["side"] == "buy":
            o["usd"] = t["usd"]
        else:
            o["qty"] = t["qty"]
        L["orders"].append(o)
    for p in old.get("pending", []):
        o = {"id": f"v1-{p['side']}-{p['sym'].lower()}-{p['placed_ts']}", "placed_ts": p["placed_ts"], "sym": p["sym"],
             "kind": p.get("kind", "stock"), "side": p["side"], "type": "market", "reason": p.get("reason", ""),
             "origin": "claude", "status": "open"}
        if p["side"] == "buy":
            o["usd"] = p["usd"]
        else:
            o["qty"] = p.get("qty", "all")
        L["orders"].append(o)
    for name in ("BTC", "SPY"):
        b = (old.get("benchmarks") or {}).get(name) or {}
        if b.get("price"):
            L["benchmarks"][name] = {"placed_ts": b.get("placed_ts", b["ts"]),
                                     "fill": {"ts": b["ts"], "price": b["price"], "qty": b["qty"], "bar_minutes": 0}}
        elif b.get("placed_ts"):
            L["benchmarks"][name] = {"placed_ts": b["placed_ts"], "fill": None}
    L["benchmarks"]["cash_apy"] = (old.get("benchmarks") or {}).get("cash_apy", 0.035)
    L["snapshots"] = list(old.get("snapshots", []))
    L["orders"].sort(key=lambda o: (o["placed_ts"], o["id"]))
    note(L, "Ledger upgraded to version 2: orders now fill only from public price bars that start after the order "
            "(stocks only during market hours), open buy orders hold their cash, and every non-core position gets "
            "automatic sell-half-at-+50% and sell-the-rest-at-40%-down orders. The five opening crypto buys were filled "
            "at the live ask under version 1 and are kept exactly as filled.", ts=ts)
    return L

# ---------------------------------------------------------------- command line
def print_status(sb):
    print(f"Day {sb['days']} | Total {money(sb['total'])} ({sb['change_pct']:+.2f}%) | cash {money(sb['cash'])} "
          f"(free {money(sb['free_cash'])}) | fees {money(sb['fees_paid'])}")
    for k, v in sb["benchmarks"].items():
        print(f"  vs {k}: {money(v)} ({'ahead' if sb['total'] >= v else 'behind'} {money(abs(sb['total'] - v))})")
    for p in sb["positions"]:
        val = "n/a" if p["value"] is None else f"{money(p['value'])} ({p['pnl_pct']:+.1f}%)"
        print(f"  {p['sym']:5} {p['kind']:6} cost {money(p['cost'])}  value {val}")
    for o in sb["open_orders"]:
        print(f"  OPEN {o['id']}: {o['desc']}")

def main(argv):
    ap = argparse.ArgumentParser(description="Claude's paper challenge")
    ap.add_argument("cmd"); ap.add_argument("args", nargs="*")
    ap.add_argument("--stock", action="store_true"); ap.add_argument("--limit", type=float); ap.add_argument("--stop", type=float)
    ap.add_argument("--from", dest="frm"); ap.add_argument("--until")
    a = ap.parse_args(argv)
    if a.cmd == "status":
        sb = refresh()
        if not sb:
            print("No challenge ledger yet.")
        elif "error" in sb:
            print(sb["error"])
        else:
            print_status(sb)
        return
    with Lock():
        L = load()
        if a.cmd == "migrate":
            if not L:
                print("No challenge ledger to upgrade."); return
            if L.get("version") == VERSION:
                print("Already version 2."); return
            save(L, PATH + ".v1-backup"); save(migrate_v1(L)); print("upgraded to version 2 (backup: challenge.json.v1-backup)")
            return
        if not L or L.get("version") != VERSION:
            raise SystemExit("Run: python challenge.py migrate")
        if a.cmd in ("buy", "sell"):
            sym, amt, reason = a.args
            typ = "limit" if a.limit else "stop" if a.stop else "market"
            kw = dict(typ=typ, limit=a.limit, stop=a.stop, active_ts=day_ts(a.frm) if a.frm else None,
                      expires_ts=day_ts(a.until, 21) if a.until else None)
            kind = "stock" if a.stock else "crypto"
            if a.cmd == "buy":
                o = place(L, "buy", sym, kind, reason, usd=float(amt), **kw)
            else:
                q = amt if (amt == "all" or amt.endswith("%")) else float(amt)
                o = place(L, "sell", sym, kind, reason, qty=q, **kw)
            print("placed", o["id"], "-", describe(o))
        elif a.cmd == "cancel":
            cancel(L, a.args[0], a.args[1]); print("cancelled", a.args[0])
        elif a.cmd == "note":
            note(L, a.args[0]); print("noted")
        elif a.cmd == "import":
            with open(a.args[0], encoding="utf-8") as f:
                other = json.load(f)
            print("added %d, updated %d" % merge(L, migrate_v1(other)))
        else:
            raise SystemExit("unknown command")
        save(L)

if __name__ == "__main__":
    main(sys.argv[1:])
