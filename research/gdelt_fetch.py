"""Download 2 years of daily news-article counts (GDELT) for each coin.
Run: python research/gdelt_fetch.py   Safe to rerun; coins already downloaded are skipped AND logged.
No silent skips (R-01): every coin ends as 'ok', 'skipped (already have it)' or a row in gdelt_failures.csv
(coin, query, attempts, last error, UTC time). Coins once fetched in the cloud copy are no longer skipped blindly:
if their file isn't here, they are fetched."""
import csv, datetime as dt, json, os, time, urllib.request, urllib.parse
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "gdelt"); os.makedirs(OUT, exist_ok=True)
FAILURES = os.path.join(HERE, "gdelt_failures.csv")
Q = {'STRK':'Starknet','ALGO':'Algorand','ZEC':'Zcash','HYPE':'Hyperliquid','TAO':'Bittensor','LINK':'Chainlink',
     'SOL':'Solana','ETH':'Ethereum','ADA':'Cardano','DOT':'Polkadot','AVAX':'"Avalanche" crypto','LTC':'Litecoin',
     'XDG':'Dogecoin','SHIB':'"Shiba Inu" crypto','XMR':'Monero','ARB':'Arbitrum','FIL':'Filecoin','AAVE':'Aave',
     'UNI':'Uniswap','KAS':'Kaspa','HBAR':'Hedera','XLM':'"Stellar" XLM','XRP':'XRP','INJ':'Injective','TIA':'Celestia',
     'BONK':'"Bonk" crypto','ONDO':'"Ondo Finance"','ENA':'Ethena','TON':'Toncoin','NEAR':'"NEAR Protocol"',
     'QNT':'"Quant Network"','XBT':'Bitcoin','PEPE':'"Pepe" memecoin','WLD':'Worldcoin','RENDER':'"Render Network"'}


def fail(b, q, attempts, err):
    new = not os.path.exists(FAILURES)
    with open(FAILURES, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["coin", "query", "attempts", "last_error", "utc"])
        w.writerow([b, q, attempts, err[:200], dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")])


def main(retries=8, wait=time.sleep):
    counts = {"ok": 0, "skipped": 0, "failed": 0}
    for b, q in Q.items():
        f = os.path.join(OUT, b + ".json")
        if os.path.exists(f) and os.path.getsize(f) > 1000:
            print("skipped (already have it)", b, flush=True); counts["skipped"] += 1
            continue
        url = "https://api.gdeltproject.org/api/v2/doc/doc?" + urllib.parse.urlencode(
            {"query": q, "mode": "timelinevolraw", "timespan": "24m", "format": "json"})
        err = ""
        for a in range(retries):
            try:
                txt = urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "TidelineResearch/0.1"}), timeout=90).read().decode()
                json.loads(txt); open(f, "w").write(txt); print("ok", b, flush=True); counts["ok"] += 1
                break
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
                print("retry", b, a, err[:80], flush=True); wait(60 + 30 * a)
        else:
            fail(b, q, retries, err); counts["failed"] += 1
            print("FAILED", b, "(logged in gdelt_failures.csv)", flush=True)
        wait(20)
    print("done", counts, flush=True)
    return counts


if __name__ == "__main__":
    main()
