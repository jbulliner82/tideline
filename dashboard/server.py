#!/usr/bin/env python3
"""Tideline Dashboard server (Bluegill Labs).
Run:  python dashboard/server.py      then open http://localhost:8787
Local only (binds 127.0.0.1). Live trading on Kraken: in APPROVE mode new buys wait for your OK on the Live
trading card; in AUTO mode (you switch it on by typing AUTO) Tideline trades on its own inside its limits.
Every button request must carry this page's private token.
Background jobs: the trading pass every minute, the news themes every 15 minutes, the crowd watch every hour,
and the momentum scan once a day just after the daily close (00:05 UTC).
Live prices stream straight from Kraken into the browser; this server supplies
history, mood gauges, news, signals, holdings, the plan and alerts."""
import json, os, sys, time, threading, secrets as _secrets, datetime as dt
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
import challenge  # Claude's paper challenge ledger
import live       # live trading on Kraken
import crowd      # what the crowd is doing (recorded for the study; doesn't trade)
import radar  # reuses the radar's fetchers, config and guard logic

DATA = radar.DATA
PORT = int(os.environ.get("TIDELINE_PORT", "8787"))
WS_NAME = {"XBT": "BTC", "XDG": "DOGE"}           # Kraken REST name -> websocket name
_cache, _lock = {}, threading.Lock()
TOKEN = _secrets.token_hex(16)            # buttons on this page send it; other websites can't read it
ALLOWED_HOSTS = {f"localhost:{PORT}", f"127.0.0.1:{PORT}"}
_kick = threading.Event()

def cached(key, ttl, fn):
    with _lock:
        hit = _cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    try:
        val = fn()
    except Exception as e:  # keep last good value if a source is down
        val = hit[1] if hit else {"error": str(e)[:200]}
    with _lock:
        _cache[key] = (time.time(), val)
    return val

def read_json(name, default):
    p = os.path.join(DATA, name)
    try:
        return json.load(open(p))
    except Exception:
        return default

def write_json(name, obj):
    json.dump(obj, open(os.path.join(DATA, name), "w"), indent=1)

# ---------------- data builders ----------------
def btc_history():
    r = radar.get_json(radar.KRAKEN + "OHLC?pair=XXBTZUSD&interval=1440")["result"]["XXBTZUSD"]
    daily = [{"time": int(c[0]), "open": float(c[1]), "high": float(c[2]), "low": float(c[3]), "close": float(c[4])} for c in r]
    w = radar.get_json(radar.KRAKEN + "OHLC?pair=XXBTZUSD&interval=10080")["result"]["XXBTZUSD"]
    wc = [(int(c[0]), float(c[4])) for c in w]
    return build_btc(daily, wc)

def build_btc(daily, weekly):
    closes = [d["close"] for d in daily]
    def ma(n):
        return [{"time": daily[i]["time"], "value": round(sum(closes[i - n + 1:i + 1]) / n, 2)} for i in range(n - 1, len(daily))]
    wma = []
    for i in range(199, len(weekly)):
        if weekly[i][0] >= daily[0]["time"]:
            wma.append({"time": weekly[i][0], "value": round(sum(c for _, c in weekly[i - 199:i + 1]) / 200, 2)})
    ath = max(max(d["high"] for d in daily), 126198.0)
    return {"daily": daily, "ma50": ma(50), "ma200": ma(200), "wma200": wma, "ath": ath}

def futures():
    d = radar.get_json("https://futures.kraken.com/derivatives/api/v3/tickers")
    t = next(x for x in d["tickers"] if x["symbol"] == "PF_XBTUSD")
    rel = float(t["fundingRate"]) / float(t["markPrice"])          # per hour
    return {"funding_annual_pct": round(rel * 24 * 365 * 100, 1), "open_interest_btc": round(float(t["openInterest"]), 1),
            "mark": float(t["markPrice"])}

def news():
    out = []
    for url in radar.CFG["news_feeds"]:
        xml = radar.get_text(url)
        if not xml:
            continue
        try:
            import xml.etree.ElementTree as ET, re
            root = ET.fromstring(xml.encode("utf-8", "ignore"))
            src = url.split("/")[2].replace("www.", "")
            for item in root.iter("item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                pub = item.findtext("pubDate") or ""
                if not title:
                    continue
                tags = [n for n, th in radar.CFG["themes"].items() if any(k in title.lower() for k in th["keywords"])]
                coins = [b for b, names in radar.CFG["coins"].items() if radar.count_mentions([title], {b: names})[b]]
                out.append({"title": title, "link": link, "source": src, "pub": pub, "themes": tags, "coins": coins})
        except Exception:
            continue
    def ts(p):
        try:
            return dt.datetime.strptime(p[:25].strip(), "%a, %d %b %Y %H:%M:%S").timestamp()
        except Exception:
            return 0
    out.sort(key=lambda x: -ts(x["pub"]))
    heat = radar.theme_heat([x["title"] for x in out], radar.CFG["themes"])
    return {"items": out[:60], "heat": heat}

def fng():
    r = radar.get_json("https://api.alternative.me/fng/?limit=30")
    return [{"value": int(x["value"]), "label": x["value_classification"], "ts": int(x["timestamp"])} for x in r["data"]]

# ---------------- stocks (Yahoo Finance public chart data, ~15 min delayed) ----------------
YAHOO_UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}
DEFAULT_STOCKS = {"watch": [], "groups": {}}

def stock_cfg(cfg=None):
    cfg = cfg or radar.CFG
    return cfg.get("stocks", DEFAULT_STOCKS)

def parse_yahoo(sym, j):
    r = j["chart"]["result"][0]; m = r["meta"]
    closes = [c for c in (r.get("indicators", {}).get("quote", [{}])[0].get("close") or []) if c is not None]
    price = m.get("regularMarketPrice")
    prev = m.get("chartPreviousClose") if len(closes) < 2 else closes[-2]
    chg = m.get("regularMarketChangePercent")
    if chg is None and price and prev:
        chg = (price / prev - 1) * 100
    return {"sym": sym, "name": m.get("shortName") or m.get("longName") or sym, "price": price,
            "change_pct": None if chg is None else round(chg, 2), "high52": m.get("fiftyTwoWeekHigh"),
            "low52": m.get("fiftyTwoWeekLow"), "closes": [round(c, 4) for c in closes[-22:]], "time": m.get("regularMarketTime")}

def fetch_stock(sym):
    import urllib.request
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?range=1mo&interval=1d"
    with urllib.request.urlopen(urllib.request.Request(url, headers=YAHOO_UA), timeout=20) as r:
        return parse_yahoo(sym, json.load(r))

def stocks():
    sc = stock_cfg(); out = []
    for sym in sc.get("watch", []):
        try:
            q = fetch_stock(sym)
        except Exception as e:
            q = {"sym": sym, "name": sym, "price": None, "error": str(e)[:80]}
        q["group"] = sc.get("groups", {}).get(sym, "")
        out.append(q)
        time.sleep(0.15)
    return out

def market_open(now_utc=None):
    """US stock market regular hours, Mon-Fri 9:30-16:00 New York time (holidays not handled)."""
    now_utc = now_utc or dt.datetime.now(dt.timezone.utc)
    y = now_utc.year
    def nth_sunday(month, n):
        d = dt.date(y, month, 1); d += dt.timedelta(days=(6 - d.weekday()) % 7); return d + dt.timedelta(weeks=n - 1)
    dst = dt.datetime.combine(nth_sunday(3, 2), dt.time(7), dt.timezone.utc) <= now_utc < dt.datetime.combine(nth_sunday(11, 1), dt.time(6), dt.timezone.utc)
    ny = now_utc + dt.timedelta(hours=-4 if dst else -5)
    if ny.weekday() >= 5:
        return False
    return dt.time(9, 30) <= ny.time() < dt.time(16, 0)

def sizing_alerts(holdings, cfg=None):
    """10% rule: total cost per non-core position must stay under pot x max_spec_pct."""
    cfg = cfg or radar.CFG
    pf = cfg.get("portfolio", {}); pot = pf.get("pot_usd", 20000); cap = pot * pf.get("max_spec_pct", 10) / 100
    core = set(pf.get("core", ["XBT", "ETH", "SOL"]))
    pos = {}
    for h in holdings:
        pos[h["coin"]] = pos.get(h["coin"], 0) + float(h.get("qty", 0)) * float(h.get("price", 0))
    a = []
    for sym, cost in sorted(pos.items()):
        if sym not in core and cost > cap:
            a.append({"level": "warn", "text": f"{'BTC' if sym == 'XBT' else sym} position ${cost:,.0f} is over the 10% limit (${cap:,.0f})."})
    total = sum(pos.values())
    if total > pot:
        a.append({"level": "warn", "text": f"Invested ${total:,.0f} is more than the ${pot:,.0f} pot."})
    return a

# ---------------- alerts (plain rules, all visible in config/plan) ----------------
def build_alerts(today, btc_price, holdings, plan, signals, cfg=radar.CFG):
    a = []
    g = cfg["guards"]
    for lvl in cfg.get("alerts", {}).get("btc_below", []):
        if btc_price and btc_price < lvl:
            a.append({"level": "warn", "text": f"BTC is below ${lvl:,.0f}"})
    for lvl in cfg.get("alerts", {}).get("btc_above", []):
        if btc_price and btc_price > lvl:
            a.append({"level": "info", "text": f"BTC is back above ${lvl:,.0f}"})
    for h in holdings:
        if h["coin"] in g["scheduled_delistings"]:
            a.append({"level": "danger", "text": f"You hold {h['coin']}, which Kraken is delisting. Sell or withdraw it."})
    for coin, (s, e) in g.get("unlock_blackouts", {}).items():
        if s <= today <= e:
            a.append({"level": "warn", "text": f"{coin} token unlock window ({s} to {e}): don't buy {coin} now."})
    for r in plan.get("rounds", []):
        if r.get("done"):
            continue
        if r.get("opens") and today >= r["opens"]:
            a.append({"level": "action", "text": f"Plan: {r['name']} is open ({r['rule']})."})
        elif r.get("opens"):
            a.append({"level": "info", "text": f"Plan: {r['name']} opens {r['opens']} ({r['rule']})."})
    for ev in plan.get("events", []):
        if today <= ev["date"]:
            a.append({"level": "info", "text": f"{ev['date']}: {ev['text']}"})
    a += sizing_alerts(holdings, cfg)
    gate = sum(1 for s in signals if "ret30" in s and s.get("status", "pass") != "blocked")
    a.append({"level": "info", "text": f"Live-money gate: {gate}/{cfg['risk']['paper_trades_required_before_live']} paper signals graded. Radar signals stay paper-only."})
    order = {"danger": 0, "action": 1, "warn": 2, "info": 3}
    return sorted(a, key=lambda x: order[x["level"]])

def holding_rules(holdings, prices, cfg=radar.CFG):
    """Attach the take-profit rule to holdings. prices: {coin: last}."""
    out = []
    for h in holdings:
        p = prices.get(h["coin"])
        pnl = (p / h["price"] - 1) * 100 if p else None
        note = ""
        if pnl is not None and pnl >= cfg["risk"].get("take_profit_pct", 50) and h["coin"] != "XBT":
            note = "Up 50%+: plan rule says sell half."
        out.append(dict(h, last=p, pnl_pct=None if pnl is None else round(pnl, 1), note=note))
    return out

def state():
    today = dt.date.today().isoformat()   # PC local date (Central), not UTC
    holdings = read_json("holdings.json", [])
    plan = read_json("plan.json", {"rounds": [], "events": []})
    signals = read_json("paper_signals.json", [])
    fut = cached("fut", 120, futures)
    btc_price = fut.get("mark") if isinstance(fut, dict) else None
    watch = sorted(set(["XBT", "ETH", "SOL"] + [h["coin"] for h in holdings if h.get("account", "kraken") == "kraken"] + [s["coin"] for s in signals]
                       + [c for r in plan.get("rounds", []) for c in r.get("buys", {})]))
    reports = sorted(f for f in os.listdir(DATA) if f.startswith("report-"))
    return {
        "today": today, "app": radar.CFG["app_name"], "publisher": radar.CFG["publisher"], "mode": radar.CFG["mode"],
        "watch": [{"coin": c, "ws": WS_NAME.get(c, c) + "/USD"} for c in watch],
        "holdings": holdings, "plan": plan, "signals": signals,
        "fng": cached("fng", 600, fng), "futures": fut, "news": cached("news", 300, news),
        "alerts": build_alerts(today, btc_price, holdings, plan, signals),
        "last_report": open(os.path.join(DATA, reports[-1])).read() if reports else "",
        "round_trip_cost_pct": radar.CFG["risk"]["round_trip_cost_pct"],
        "stocks": cached("stocks", 60, stocks), "market_open": market_open(),
        "portfolio": radar.CFG.get("portfolio", {"pot_usd": 20000, "max_spec_pct": 10, "core": ["XBT", "ETH", "SOL"]}),
    }

# ---------------- live trading loop ----------------
def live_pass():
    """One live update: refresh Claude's plan, then follow it on Kraken (only after your OK)."""
    L = live.load_live()
    if not L:
        return
    if L.get("started_ts"):
        cached("challenge", 110, lambda: challenge.refresh() or {"none": True})
    live.sync()                         # not started: shadow signals are still logged and graded (no money)

_alive = {"pass": time.time()}

def live_loop(every=60):
    while True:
        try:
            live_pass()
            _alive["pass"] = time.time()   # only a pass that finished counts (V5): a stuck lock or bad file trips the watchdog
        except Exception as e:          # never let one bad pass stop the loop
            print("live pass failed:", e, flush=True)
            if not os.environ.get("TIDELINE_TEST"):     # tests never write into the real data folder
                try:
                    live.C.save({"ts": time.time(), "ok": False, "error": f"{type(e).__name__}: {e}"[:300], "pid": os.getpid()},
                                os.path.join(DATA, "heartbeat.json"))
                except Exception:
                    pass
        _kick.wait(every); _kick.clear()

def watchdog(limit=1200, every=60, exit_fn=None):
    """A process that's running but stuck is worse than one that crashed: if no trading pass has finished for 20
    minutes, this exits so the scheduled task starts a fresh one within 5 minutes (D-027)."""
    while True:
        time.sleep(every)
        if time.time() - _alive["pass"] > limit:
            print(f"watchdog: no trading pass for {int(time.time() - _alive['pass'])} s; restarting", flush=True)
            (exit_fn or (lambda: os._exit(3)))()
            return

# ---------------- background jobs: news, crowd, daily scan ----------------
_jobs = {"news": 0.0, "crowd": 0.0, "scan_day": None, "scan_running": False, "backup_day": None}

def backup(now=None, keep=30):
    """Copies the ledgers and settings to data/backups/YYYY-MM-DD/ once a day; keeps the last 30 days."""
    import shutil
    day = dt.datetime.fromtimestamp(now or time.time()).date().isoformat()
    dest = os.path.join(DATA, "backups", day)
    os.makedirs(dest, exist_ok=True)
    for name in ("live.json", "challenge.json", "live_trades.csv", "theme_history.json", "news_history.json",
                 "momentum_scan.json", "paper_signals.json", "holdings.json", "plan.json"):
        src = os.path.join(DATA, name)
        if os.path.exists(src):
            shutil.copy2(src, os.path.join(dest, name))
    month = dt.datetime.fromtimestamp(now or time.time(), dt.timezone.utc).strftime("%Y-%m")
    for sub in ("universe", "crowd"):                   # the research records: this month's file (P1-11)
        src = os.path.join(DATA, sub, f"{month}.jsonl")
        if os.path.exists(src):
            os.makedirs(os.path.join(dest, sub), exist_ok=True)
            shutil.copy2(src, os.path.join(dest, sub, f"{month}.jsonl"))
    cfg = os.path.join(ROOT, "config.json")
    if os.path.exists(cfg):
        shutil.copy2(cfg, os.path.join(dest, "config.json"))
    days = sorted(d for d in os.listdir(os.path.join(DATA, "backups")) if len(d) == 10 and d[4] == "-")
    for old in days[:-keep]:
        shutil.rmtree(os.path.join(DATA, "backups", old), ignore_errors=True)
    return dest

def _scan_job(day):
    try:
        live.run_scan()
        _jobs["scan_day"] = day
        _kick.set()                     # let the trading pass act on it right away
    except Exception as e:
        print("momentum scan failed:", e, flush=True)
    finally:
        _jobs["scan_running"] = False

def jobs_due(now=None):
    """Which background jobs should run now (pure, so it can be tested)."""
    now = now or time.time()
    utc = dt.datetime.fromtimestamp(now, dt.timezone.utc)
    due = []
    if now - _jobs["news"] >= 900:
        due.append("news")
    if now - _jobs["crowd"] >= 3600:
        due.append("crowd")
    day = utc.date().isoformat()
    scan = live.A.load_scan(os.path.join(DATA, "momentum_scan.json")) or {}
    if (utc.hour, utc.minute) >= (0, 5) and day not in (_jobs["scan_day"], scan.get("day")) and not _jobs["scan_running"]:
        due.append("scan")
    if _jobs["backup_day"] != dt.datetime.fromtimestamp(now).date().isoformat():
        due.append("backup")
    return due

def jobs_loop(every=60):
    while True:
        for job in jobs_due():
            try:
                if job == "news":
                    _jobs["news"] = time.time()
                    live.run_news()
                elif job == "crowd":
                    _jobs["crowd"] = time.time()
                    crowd.record(crowd.snapshot())
                elif job == "backup":
                    _jobs["backup_day"] = dt.datetime.now().date().isoformat()
                    backup()
                elif job == "scan":
                    _jobs["scan_running"] = True
                    threading.Thread(target=_scan_job, args=(dt.datetime.now(dt.timezone.utc).date().isoformat(),), daemon=True).start()
            except Exception as e:
                print(f"{job} job failed:", e, flush=True)
        time.sleep(every)

# ---------------- http ----------------
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.headers.get("Host") not in ALLOWED_HOSTS:          # DNS rebinding: other names never get the page or data
            return self.send(403, {"error": "open the dashboard at http://localhost:%d" % PORT})
        if self.path == "/static/lightweight-charts.js":
            p = os.path.join(HERE, "static", "lightweight-charts.standalone.production.js")
            if os.path.exists(p):
                with open(p, "rb") as f:
                    return self.send(200, f.read(), "application/javascript; charset=utf-8")
            return self.send(404, {"error": "chart library missing"})
        if self.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                page = f.read().replace(b"__TIDELINE_TOKEN__", TOKEN.encode())
            return self.send(200, page, "text/html; charset=utf-8")
        if self.path == "/api/live":
            st = live.status()
            st["crowd"] = crowd.summary(crowd.latest())
            return self.send(200, st)
        if self.path == "/api/live/trades.csv":
            p = live.side_path(live.LIVE_PATH, "live_trades.csv")
            if not os.path.exists(p):
                return self.send(404, {"error": "no trades yet"})
            with open(p, "rb") as f:
                body = f.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="tideline-trades.csv"')
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path == "/api/state":
            return self.send(200, state())
        if self.path == "/api/challenge":
            return self.send(200, cached("challenge", 120, lambda: challenge.refresh() or {"none": True}))
        if self.path == "/api/btc":
            return self.send(200, cached("btc", 900, btc_history))
        self.send(404, {"error": "not found"})

    def allowed(self):
        """Only this dashboard's own page may press buttons: right token, right host, no foreign origin."""
        origin = self.headers.get("Origin")
        return (self.headers.get("X-Tideline-Token") == TOKEN and self.headers.get("Host") in ALLOWED_HOSTS
                and (origin is None or origin in {f"http://{h}" for h in ALLOWED_HOSTS}))

    def do_POST(self):
        if not self.allowed():
            return self.send(403, {"error": "not allowed: reload the dashboard page"})
        n = int(self.headers.get("Content-Length", 0) or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except Exception:
            return self.send(400, {"error": "bad json"})
        if self.path.startswith("/api/live/"):
            return self.live_action(self.path.rsplit("/", 1)[1], body)
        if self.path == "/api/holdings":
            hs = read_json("holdings.json", [])
            if body.get("action") == "add":
                try:
                    coin = str(body["coin"]).upper().strip(); qty = float(body["qty"]); price = float(body["price"])
                except Exception:
                    return self.send(400, {"error": "coin, qty, price required"})
                account = body.get("account") if body.get("account") in ("kraken", "broker") else "kraken"
                if coin == "BTC" and account == "kraken":
                    coin = "XBT"
                if qty <= 0 or price <= 0:
                    return self.send(400, {"error": "qty and price must be positive"})
                hs.append({"id": int(time.time() * 1000), "coin": coin, "qty": qty, "price": price, "account": account,
                           "date": body.get("date") or radar.today().isoformat()})
            elif body.get("action") == "remove":
                hs = [h for h in hs if h.get("id") != body.get("id")]
            write_json("holdings.json", hs)
            return self.send(200, hs)
        if self.path == "/api/plan":
            plan = read_json("plan.json", {"rounds": []})
            for r in plan.get("rounds", []):
                if r["name"] == body.get("name"):
                    r["done"] = bool(body.get("done"))
            write_json("plan.json", plan)
            return self.send(200, plan)
        self.send(404, {"error": "not found"})

    def live_action(self, action, body):
        try:
            if action == "approve":
                ids = body.get("ids", "all")
                out = {"approved": live.approve("all" if ids == "all" else list(ids), who="you (dashboard)")}
            elif action == "reject":
                out = {"rejected": live.reject(list(body.get("ids", [])))}
            elif action == "pause":
                live.pause(); out = {"ok": True}
            elif action == "resume":
                live.resume(); out = {"ok": True}
            elif action == "kill":
                if body.get("confirm") != "STOP":
                    return self.send(400, {"error": "confirm with STOP"})
                out = {"cancelled": live.kill()}
            elif action == "test-order":
                if body.get("confirm") is not True:
                    return self.send(400, {"error": "confirm the real $10 purchase"})
                out = live.test_order()
            elif action == "start":
                live.start(); out = {"ok": True}
            elif action == "manual":
                out = {"ok": live.mark_manual(body.get("id"), bool(body.get("done")))}
            elif action == "cancel-buys":
                out = {"cancelled": live.cancel_buys()}
            elif action == "mode":
                out = {"mode": live.set_mode(str(body.get("mode", "")), body.get("typed"))}
            elif action == "reset-breaker":
                out = {"reset": live.reset_breaker()}
            elif action == "settle-unknown":            # you checked Kraken's order history (D-021)
                live.settle_unknown(str(body.get("id", "")), bool(body.get("went_through"))); out = {"ok": True}
            elif action == "settle-ownership":          # you sold coins on Kraken yourself (D-026)
                who = str(body.get("who", ""))
                if who not in ("mine", "tideline"):
                    return self.send(400, {"error": "who must be 'mine' or 'tideline'"})
                live.settle_ownership(str(body.get("sym", "")), who); out = {"ok": True}
            elif action == "alerts":
                a = live.alerts(bool(body.get("on")))
                out = {"on": a.get("on"), "topic": a.get("topic")}
            else:
                return self.send(404, {"error": "unknown action"})
        except (live.SetupError, live.KrakenError, live.NetworkError) as e:
            return self.send(400, {"error": str(e)})
        except TimeoutError as e:
            if action == "kill":
                live.request_kill()
                return self.send(202, {"error": "A trading pass is running; the emergency stop is queued and happens within a minute."})
            return self.send(503, {"error": str(e)})
        except Exception as e:
            return self.send(500, {"error": f"{type(e).__name__}: {e}"})
        _kick.set()                       # follow up right away instead of waiting for the next minute
        return self.send(200, out)

if __name__ == "__main__":
    threading.Thread(target=live_loop, daemon=True).start()
    threading.Thread(target=jobs_loop, daemon=True).start()
    threading.Thread(target=watchdog, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print(f"Tideline Dashboard running at http://localhost:{PORT}  (Ctrl+C to stop)", flush=True)
    srv.serve_forever()
