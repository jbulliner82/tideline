#!/usr/bin/env python3
"""Tideline crowd watch (Bluegill Labs): what people are doing, recorded every hour.

  * CoinGecko's trending list: the coins people are searching for right now (attention, before or during a move).
  * Kraken futures: funding (how much traders pay to hold leveraged bets; very high = a crowded, late trade) and
    open interest (how much money is riding on those bets).

This only RECORDS. Nothing here trades. The history in data/crowd/ is what the study uses to test whether any of it
gives warning before big moves; only signals that hold up in that test will ever be allowed to trade.

  python crowd.py          take one snapshot now and print it
"""
import json, os, sys, time, datetime as dt

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
DIR = os.path.join(HERE, "data", "crowd")
TRENDING_URL = "https://api.coingecko.com/api/v3/search/trending"
FUTURES_URL = "https://futures.kraken.com/derivatives/api/v3/tickers"
WS_NAME = {"XBT": "BTC", "XDG": "DOGE"}


def parse_trending(j):
    out = []
    for i, c in enumerate((j or {}).get("coins", [])):
        it = c.get("item", {})
        d = it.get("data") or {}
        chg = (d.get("price_change_percentage_24h") or {}).get("usd")
        out.append({"rank": i + 1, "sym": str(it.get("symbol", "")).upper(), "name": it.get("name"), "id": it.get("id"),
                    "mcap_rank": it.get("market_cap_rank"), "price": d.get("price"),
                    "chg24_pct": round(chg, 2) if isinstance(chg, (int, float)) else None})
    return out


def parse_futures(j):
    out = {}
    for t in (j or {}).get("tickers", []):
        sym = t.get("symbol", "")
        if not sym.startswith("PF_") or not sym.endswith("USD") or t.get("tag") != "perpetual":
            continue
        base = sym[3:-3]
        base = WS_NAME.get(base, base)
        try:
            mark = float(t["markPrice"])
            rel = float(t.get("fundingRate") or 0) / mark if mark else 0.0
            out[base] = {"funding_annual_pct": round(rel * 24 * 365 * 100, 2), "oi_usd": round(float(t.get("openInterest") or 0) * mark),
                         "vol24_usd": round(float(t.get("volumeQuote") or 0) or float(t.get("vol24h") or 0) * mark), "mark": mark,
                         "chg24_pct": t.get("change24h")}
        except (KeyError, TypeError, ValueError, ZeroDivisionError):
            continue
    return out


def snapshot(get_json=None, now=None):
    if get_json is None:
        import radar
        get_json = radar.get_json
    return {"ts": int(now or time.time()), "trending": parse_trending(get_json(TRENDING_URL)),
            "futures": parse_futures(get_json(FUTURES_URL))}


def record(snap, folder=None):
    folder = folder or DIR
    os.makedirs(folder, exist_ok=True)
    month = dt.datetime.fromtimestamp(snap["ts"], dt.timezone.utc).strftime("%Y-%m")
    with open(os.path.join(folder, f"{month}.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(snap, separators=(",", ":")) + "\n")
    with open(os.path.join(folder, "latest.json"), "w", encoding="utf-8") as f:
        json.dump(snap, f)
    return snap


def summary(snap, top=7):
    """For the dashboard: what's trending, and where leveraged traders are most crowded."""
    if not snap:
        return {}
    fut = snap.get("futures", {})
    big = {k: v for k, v in fut.items() if v.get("oi_usd", 0) >= 2_000_000}
    crowded = sorted(big.items(), key=lambda kv: -kv[1]["funding_annual_pct"])[:5]
    shorted = sorted(big.items(), key=lambda kv: kv[1]["funding_annual_pct"])[:3]
    return {"ts": snap["ts"], "trending": snap.get("trending", [])[:top],
            "crowded_longs": [{"sym": k, **v} for k, v in crowded if v["funding_annual_pct"] > 15],
            "crowded_shorts": [{"sym": k, **v} for k, v in shorted if v["funding_annual_pct"] < -10],
            "btc_funding_annual_pct": (fut.get("BTC") or {}).get("funding_annual_pct")}


def latest(folder=None):
    try:
        with open(os.path.join(folder or DIR, "latest.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


if __name__ == "__main__":
    s = record(snapshot())
    print(json.dumps(summary(s), indent=1))
