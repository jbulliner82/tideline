#!/usr/bin/env python3
"""Tideline Crypto Radar - by Bluegill Labs.
Paper-first scanner for Kraken. Commands:
  python3 radar.py scan     # pull data, apply guards, log paper signals, write today's report
  python3 radar.py score    # grade past paper signals at 7 and 30 days
  python3 radar.py report   # print the scoreboard
Nothing here places trades. Signals are hypotheses until the scoreboard proves them."""
import json, os, re, sys, time, datetime as dt, urllib.request, xml.etree.ElementTree as ET
from statistics import mean

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data"); os.makedirs(DATA, exist_ok=True)
_CFG_FILE = os.path.join(HERE, "config.json")
if not os.path.exists(_CFG_FILE):                 # published copy: fall back to the example settings
    _CFG_FILE = os.path.join(HERE, "config.example.json")
CFG = json.load(open(_CFG_FILE, encoding="utf-8"))
KRAKEN = "https://api.kraken.com/0/public/"
UA = {"User-Agent": "TidelineRadar/0.1"}
STABLE = {"USDT","USDC","EUR","GBP","AUD","CAD","CHF","JPY","USDG","EURC","PAXG","XAUT","SOFID","RLUSD","PYUSD","USDS","DAI","TUSD","USDE","USD1","FDUSD","EURR","USDR","USDQ","EURQ","FIDD","AUSD","BRL1","USDD","FRAX","USDP","USTC"}

def today(): return dt.datetime.now(dt.timezone.utc).date()

def get_json(url, tries=3, timeout=30):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return json.load(r)
        except Exception:
            time.sleep(2 + 2 * i)
    return None

def get_text(url, timeout=30):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
            return r.read().decode("utf-8", "replace")
    except Exception:
        return ""

# ---------- pure logic (unit-tested) ----------
def guard_reasons(coin, status, avg_vol, days_listed, cfg=CFG, on=None):
    """Return list of reasons this coin must NOT be bought. Empty list = passes."""
    g = cfg["guards"]; on = on or today(); r = []
    if coin in STABLE: r.append("stablecoin/fiat")
    if status in g["blocked_status"]: r.append(f"Kraken status {status}")
    if coin in g["scheduled_delistings"]: r.append("scheduled for delisting")
    if avg_vol is not None and avg_vol < g["min_avg_daily_volume_usd"]: r.append(f"thin volume (${avg_vol:,.0f}/day)")
    if days_listed is not None and days_listed < g["min_days_listed"]: r.append(f"new listing ({days_listed} days)")
    for start_end in [g.get("unlock_blackouts", {}).get(coin)]:
        if start_end and start_end[0] <= on.isoformat() <= start_end[1]: r.append("token unlock blackout")
    return r

def count_mentions(headlines, coins):
    """headlines: list of str. coins: {base: [aliases]}. Whole-word, case-insensitive."""
    out = {b: 0 for b in coins}
    for h in headlines:
        t = " " + h.lower() + " "
        for b, names in coins.items():
            if any(re.search(r"(?<![a-z0-9])" + re.escape(n.lower()) + r"(?![a-z0-9])", t) for n in names):
                out[b] += 1
    return out

def theme_heat(headlines, themes):
    out = {}
    for name, th in themes.items():
        out[name] = sum(1 for h in headlines if any(k in h.lower() for k in th["keywords"]))
    return out

def attention_spike(history, coin, today_count, lookback=14, min_count=3, ratio=3.0):
    """history: list of {date, mentions:{coin:n}} for prior days. Spike = today >= ratio x avg and >= min_count."""
    past = [d["mentions"].get(coin, 0) for d in history[-lookback:]]
    if len(past) < 5: return False, None
    base = mean(past)
    return (today_count >= min_count and today_count >= ratio * max(base, 0.5)), base

def trade_return(entry, exit_price, cost_pct=CFG["risk"]["round_trip_cost_pct"]):
    return (exit_price / entry - 1) * 100 - cost_pct

# ---------- data ----------
def kraken_universe():
    pairs = get_json(KRAKEN + "AssetPairs")["result"]
    usd = {k: v for k, v in pairs.items() if v["quote"] in ("ZUSD", "USD")}
    tick = {}
    names = list(usd)
    for i in range(0, len(names), 60):
        r = get_json(KRAKEN + "Ticker?pair=" + ",".join(names[i:i + 60]))
        if r and r.get("result"): tick.update(r["result"])
    rows = []
    for k, v in usd.items():
        t = tick.get(k) or tick.get(v["altname"])
        if not t: continue
        base = v["wsname"].split("/")[0]
        last = float(t["c"][0]); vol24 = float(t["v"][1]) * float(t["p"][1])
        rows.append(dict(pair=k, coin=base, status=v.get("status", "online"), last=last, vol24=vol24))
    return rows

def daily_history(pair):
    r = get_json(KRAKEN + f"OHLC?pair={pair}&interval=1440")
    if not r or not r.get("result"): return None
    key = [x for x in r["result"] if x != "last"][0]
    return [(int(c[0]), float(c[4]), float(c[6]) * (float(c[5]) if float(c[5]) > 0 else float(c[4]))) for c in r["result"][key]]

def fear_greed():
    r = get_json("https://api.alternative.me/fng/?limit=1")
    try: return int(r["data"][0]["value"])
    except Exception: return None

def headlines():
    out = []
    for url in CFG["news_feeds"]:
        xml = get_text(url)
        if not xml: continue
        try:
            root = ET.fromstring(xml.encode("utf-8", "ignore"))
            for item in root.iter("item"):
                title = (item.findtext("title") or "").strip()
                desc = re.sub("<[^>]+>", " ", item.findtext("description") or "")[:300]
                if title: out.append(title + " " + desc)
        except ET.ParseError:
            continue
    return out

# ---------- commands ----------
def load(name, default):
    p = os.path.join(DATA, name)
    return json.load(open(p)) if os.path.exists(p) else default

def save(name, obj):
    json.dump(obj, open(os.path.join(DATA, name), "w"), indent=1)

def scan():
    d = today().isoformat()
    uni = kraken_universe()
    btc = next(r for r in uni if r["coin"] == "XBT")
    bh = daily_history(btc["pair"]); closes = [c for _, c, _ in bh]
    regime = dict(btc=btc["last"], btc_ma50=mean(closes[-50:]), btc_ma200=mean(closes[-200:]),
                  btc_7d=(closes[-1] / closes[-8] - 1) * 100, fear_greed=fear_greed())
    cand = [r for r in uni if r["vol24"] >= 100000 and r["coin"] not in STABLE]
    hist_cache = {}
    for r in cand:
        h = daily_history(r["pair"]); time.sleep(0.9)
        if not h: continue
        hist_cache[r["coin"]] = h
        r["days_listed"] = len(h) if len(h) < 720 else 720
        r["avg_vol30"] = mean(v for _, _, v in h[-30:])
        r["r7"] = (h[-1][1] / h[-8][1] - 1) * 100 if len(h) > 8 else None
        r["r30"] = (h[-1][1] / h[-31][1] - 1) * 100 if len(h) > 31 else None
    hl = headlines()
    ment = count_mentions(hl, CFG["coins"]); heat = theme_heat(hl, CFG["themes"])
    nh = load("news_history.json", [])
    nh = [x for x in nh if x["date"] != d] 
    signals = load("paper_signals.json", [])
    week_ago = (today() - dt.timedelta(days=7)).isoformat()
    recent = sum(1 for s in signals if s["date"] > week_ago)
    new = []; blocked = []
    bycoin = {r["coin"]: r for r in cand}
    ranked = []
    for coin, n in ment.items():
        spike, base = attention_spike(nh, coin, n)
        hot_themes = [t for t, th in CFG["themes"].items() if coin in th["coins"] and heat[t] >= 5]
        r = bycoin.get(coin)
        if not (spike or hot_themes) or not r: continue
        # rank: news spikes first, then coins beating BTC over 7 days
        rs7 = (r.get("r7") or 0) - (bycoin["XBT"].get("r7") or 0)
        ranked.append((spike, rs7, coin, n, base, hot_themes, r))
    ranked.sort(key=lambda x: (not x[0], -x[1]))
    for spike, rs7, coin, n, base, hot_themes, r in ranked:
        why = []
        if spike: why.append(f"news spike: {n} headlines vs {base:.1f}/day normal")
        if hot_themes: why.append("hot theme: " + ", ".join(hot_themes) + f" (7d vs BTC {rs7:+.0f} pts)")
        reasons = guard_reasons(coin, r["status"], r.get("avg_vol30"), r.get("days_listed"))
        if any(s["coin"] == coin and s["date"] > week_ago for s in signals): continue   # one entry per coin per week
        if reasons:
            blocked.append(dict(coin=coin, why=why, blocked=reasons))
            if CFG["mode"] == "paper":  # still tracked, labeled, so the scoreboard shows what each guard costs or saves
                new.append(dict(date=d, coin=coin, entry=r["last"], why=why, regime=regime, status="blocked", blocked=reasons))
            continue
        # The weekly cap only limits REAL buys (live mode). Paper mode logs every flagged coin.
        if CFG["mode"] != "paper" and recent + sum(1 for x in new if x.get("status") != "blocked") >= CFG["risk"]["max_new_signals_per_week"]:
            blocked.append(dict(coin=coin, why=why, blocked=["weekly buy cap reached"])); continue
        new.append(dict(date=d, coin=coin, entry=r["last"], why=why, regime=regime, status="pass"))
    signals += new
    nh.append(dict(date=d, mentions=ment, heat=heat)); save("news_history.json", nh[-120:])
    save("paper_signals.json", signals)
    rep = [f"# {CFG['app_name']} - {d} (mode: {CFG['mode'].upper()})", "",
           f"BTC ${regime['btc']:,.0f} | 50-day avg ${regime['btc_ma50']:,.0f} | 200-day avg ${regime['btc_ma200']:,.0f} | 7d {regime['btc_7d']:+.1f}% | Fear & Greed {regime['fear_greed']}",
           f"Headlines read: {len(hl)} | Theme heat: " + ", ".join(f"{k} {v}" for k, v in heat.items()), "",
           "## New paper signals"] + ([f"- {s['coin']} @ ${s['entry']:,.6g}: " + "; ".join(s["why"]) for s in new if s.get("status") != "blocked"] or ["- none"]) + \
          ["", "## Flagged but blocked by safety guards"] + ([f"- {b['coin']}: " + "; ".join(b["why"]) + " -> BLOCKED: " + "; ".join(b["blocked"]) for b in blocked] or ["- none"]) + \
          ["", "## Most-mentioned coins (48h feeds)"] + [f"- {c}: {n}" for c, n in sorted(ment.items(), key=lambda x: -x[1])[:10] if n]
    txt = "\n".join(rep); open(os.path.join(DATA, f"report-{d}.md"), "w").write(txt); print(txt)
    if len(nh) < 5: print("\n(Note: news spikes need 5+ days of history; until then only theme heat can flag coins.)")

def score():
    signals = load("paper_signals.json", []); uni = {r["coin"]: r for r in kraken_universe()}
    for s in signals:
        age = (today() - dt.date.fromisoformat(s["date"])).days
        p = uni.get(s["coin"], {}).get("last")
        if p is None: continue
        for h in (7, 30):
            if age >= h and f"ret{h}" not in s: s[f"ret{h}"] = round(trade_return(s["entry"], p), 2)
        s["ret_now"] = round(trade_return(s["entry"], p), 2)
    save("paper_signals.json", signals); report()

def report():
    s = load("paper_signals.json", [])
    print(f"Paper signals logged: {len(s)}")
    for label, grp in (("PASSED guards", [x for x in s if x.get("status", "pass") != "blocked"]),
                       ("BLOCKED by guards (tracked to test the guards)", [x for x in s if x.get("status") == "blocked"])):
        for h in (7, 30):
            g = [x[f"ret{h}"] for x in grp if f"ret{h}" in x]
            if g: print(f"{label} {h}-day: n={len(g)} avg {mean(g):+.1f}% after costs, win rate {sum(1 for x in g if x > 0) / len(g) * 100:.0f}%")
    need = CFG["risk"]["paper_trades_required_before_live"]
    graded = sum(1 for x in s if "ret30" in x and x.get("status", "pass") != "blocked")
    print(f"Live-money gate: {graded}/{need} signals graded at 30 days." + (" Gate open only if 30-day avg is positive." if graded >= need else " Stay in paper mode."))

if __name__ == "__main__":
    {"scan": scan, "score": score, "report": report}.get(sys.argv[1] if len(sys.argv) > 1 else "scan", scan)()
