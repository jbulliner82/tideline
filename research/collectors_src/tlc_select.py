"""C0: point-in-time symbol selection (R-13b, daily 00:10 UTC), from Kraken public data only.

For every USD spot pair in AssetPairs: daily OHLC; median over the last 30 COMPLETE days of close x volume (a day
without a bar counts as 0). Take BTC/USD, ETH/USD, SOL/USD plus the 40 others with the highest median, leaving out
stablecoins, fiat, gold and wrapped coins (the research universe's exclusion list; an interpretation of "others").
Writes selection\\YYYY-MM-DD.json: symbols (WebSocket v2 names, BTC/USD), inputs (each pair's median and bars),
method, and the sha256 of every response read. A collection choice, not the research universe."""
import datetime as dt, hashlib, json, statistics, time

API = "https://api.kraken.com/0/public/"
CORE = ("BTC/USD", "ETH/USD", "SOL/USD")
TOP_OTHERS = 40
EXCLUDE = {"USDT", "USDC", "DAI", "PYUSD", "USDG", "RLUSD", "EURT", "TUSD", "USDE", "FDUSD", "USDS", "USD1", "USDQ",
           "USDR", "EURQ", "EURR", "EUR", "GBP", "AUD", "CAD", "CHF", "JPY", "TBTC", "WBTC", "PAXG", "XAUT", "AUSD",
           "EUROP", "EURC"}
V2_NAMES = {"XBT": "BTC", "XDG": "DOGE"}           # AssetPairs' wsname uses the v1 names for these two
DAY = 86400


def v2_symbol(wsname):
    b, q = wsname.split("/", 1)
    return f"{V2_NAMES.get(b, b)}/{V2_NAMES.get(q, q)}"


def select(gate, now=None, pause=1.0, sleep=time.sleep):
    now = now or time.time()
    day_start = int(now // DAY * DAY)
    responses = []

    def get_json(url):
        st, _, body = gate.request(url)
        responses.append({"url": url, "status": st, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body)})
        if st != 200:
            raise RuntimeError(f"HTTP {st}")
        j = json.loads(body)
        if j.get("error"):
            raise RuntimeError(str(j["error"])[:200])
        return j["result"]

    pairs = {}
    for k, v in get_json(API + "AssetPairs").items():
        ws = v.get("wsname") or ""
        if "/" not in ws or k.endswith(".d"):
            continue
        sym = v2_symbol(ws)
        b, q = sym.split("/")
        if q == "USD" and b not in EXCLUDE:
            pairs[v["altname"]] = sym
    inputs = {}
    for alt, sym in sorted(pairs.items()):
        sleep(pause)
        try:
            res = get_json(API + f"OHLC?pair={alt}&interval=1440&since={day_start - 31 * DAY}")
        except Exception as e:                                          # noqa: BLE001 (recorded; the pair is skipped)
            inputs[sym] = {"pair": alt, "error": type(e).__name__}
            continue
        rows = next((v for k, v in res.items() if k != "last"), [])
        dv = {int(r[0]): float(r[4]) * float(r[6]) for r in rows}
        days = [day_start - i * DAY for i in range(30, 0, -1)]            # the 30 complete days before today
        vals = [dv.get(t, 0.0) for t in days]
        inputs[sym] = {"pair": alt, "bars": sum(t in dv for t in days), "median_dv_30d": statistics.median(vals)}
    ranked = sorted((s for s in inputs if "median_dv_30d" in inputs[s] and s not in CORE),
                    key=lambda s: (-inputs[s]["median_dv_30d"], s))
    ranked = [s for s in ranked if inputs[s]["median_dv_30d"] > 0][:TOP_OTHERS]
    symbols = [s for s in CORE if s in inputs] + ranked
    out = {"date": dt.datetime.fromtimestamp(day_start, dt.timezone.utc).strftime("%Y-%m-%d"), "symbols": symbols,
           "method": "BTC/USD, ETH/USD, SOL/USD + top 40 other USD pairs by median close x volume over the 30 complete "
                     "days before the date (missing day = 0); stablecoins, fiat, gold and wrapped coins left out",
           "inputs": inputs, "responses": responses}
    out["sha256"] = hashlib.sha256(json.dumps({k: out[k] for k in ("date", "symbols", "method", "inputs")},
                                              sort_keys=True).encode()).hexdigest()
    return out
