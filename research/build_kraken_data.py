"""R-01 Part A.7 + Part B: Kraken archive CSVs -> one Parquet table per interval, plus the manifest.

    python research/build_kraken_data.py

Reads data/research/kraken/ohlcvt/{1440,60}/*.csv (extracted from the verified Full ZIP) and writes
data/research/kraken/parquet/ohlcvt_{1440,60}.parquet, MANIFEST.json and MANIFEST.md. Checks Kraken's stated
format on every file (7 columns, no header, timestamps strictly increasing and on the interval grid) and fails
loudly on any violation."""
import datetime as dt, glob, hashlib, json, os, sys
import numpy as np, pandas as pd, pyarrow as pa, pyarrow.parquet as pq

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from lib import symbols  # noqa: E402

ROOT = os.path.dirname(HERE)
K = os.path.join(ROOT, "data", "research", "kraken")
ARCHIVE_END = dt.datetime(2026, 9, 30, tzinfo=dt.timezone.utc)     # Kraken's README and MANIFEST.json (checked)
STOPPED_EARLY_DAYS = 7          # last bar more than 7 days before the archive's end = stopped trading early
SOURCES = [("Kraken_OHLCVT_Full.zip.part0%d" % i, "https://assets.kraken.com/marketing/institutions/Kraken_OHLCVT_Full.zip.part0%d" % i)
           for i in range(5)] + [
    ("OHLCVT_Full_PARTS_SHA256SUMS.txt", "https://assets.kraken.com/marketing/institutions/OHLCVT_Full_PARTS_SHA256SUMS.txt"),
    ("source_article_360047124832.html", "https://support.kraken.com/hc/en-us/articles/360047124832"),
    ("AssetPairs_2026-12-06.json", "https://api.kraken.com/0/public/AssetPairs (captured for H-010 Step 0)")]
SCHEMA = pa.schema([("pair", pa.string()), ("ts", pa.int64()), ("o", pa.float64()), ("h", pa.float64()), ("l", pa.float64()),
                    ("c", pa.float64()), ("v", pa.float64()), ("trades", pa.int64())])


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 22), b""):
            h.update(b)
    return h.hexdigest()


def read_csv(path, iv):
    df = pd.read_csv(path, header=None, names=["ts", "o", "h", "l", "c", "v", "trades"],
                     dtype={"ts": np.int64, "o": float, "h": float, "l": float, "c": float, "v": float, "trades": np.int64})
    ts = df["ts"].to_numpy()
    if len(ts) == 0:
        raise ValueError(f"{path}: empty")
    if (np.diff(ts) <= 0).any():
        raise ValueError(f"{path}: timestamps not strictly increasing")
    if (ts % (iv * 60)).any():
        raise ValueError(f"{path}: timestamps off the {iv}-minute grid")
    return df


def main():
    downloaded_at = open(os.path.join(K, "raw", "downloaded_at.txt")).read().strip()
    src = []
    for name, url in SOURCES:
        p = os.path.join(K, "raw", name)
        src.append({"name": name, "url": url, "bytes": os.path.getsize(p), "sha256": sha256(p),
                    "downloaded_at": downloaded_at if name.startswith(("Kraken_", "OHLCVT_")) else "2026-12-06"})
    pairs_all = sorted(os.path.basename(f)[:-len("_1440.csv")] for f in glob.glob(os.path.join(K, "ohlcvt", "1440", "*.csv")))
    mapper = symbols.Mapper(pairs_all)
    listed = set(mapper.ap)
    os.makedirs(os.path.join(K, "parquet"), exist_ok=True)
    per = []
    for iv in (1440, 60):
        files = sorted(glob.glob(os.path.join(K, "ohlcvt", str(iv), "*.csv")))
        out = os.path.join(K, "parquet", f"ohlcvt_{iv}.parquet")
        w = pq.ParquetWriter(out + ".tmp", SCHEMA, compression="zstd")
        rows = 0
        for f in files:
            pair = os.path.basename(f)[:-len(f"_{iv}.csv")]
            df = read_csv(f, iv)
            df.insert(0, "pair", pair)
            w.write_table(pa.Table.from_pandas(df, schema=SCHEMA, preserve_index=False))
            rows += len(df)
            days = pd.to_datetime(df["ts"], unit="s", utc=True).dt.normalize().unique()
            first, last = int(df["ts"].iloc[0]), int(df["ts"].iloc[-1])
            span_days = (last - first) // 86400 + 1
            base, quote, rule = mapper.split(pair)
            per.append({"pair": pair, "interval": iv, "first_bar": first, "last_bar": last, "bars": len(df),
                        "days_with_no_bar": int(span_days - len(days)), "base": base, "quote": quote, "map_rule": rule,
                        "listed_2026_12_06": pair in listed,
                        "last_bar_before_archive_end": last + iv * 60 < (ARCHIVE_END - dt.timedelta(days=STOPPED_EARLY_DAYS - 1)).timestamp()})
        w.close()
        os.replace(out + ".tmp", out)
        src.append({"name": f"parquet/ohlcvt_{iv}.parquet", "url": "built by research/build_kraken_data.py",
                    "bytes": os.path.getsize(out), "sha256": sha256(out), "rows": rows, "downloaded_at": None})
        print(f"interval {iv}: {len(files)} pairs, {rows:,} rows")
    daily = [r for r in per if r["interval"] == 1440]
    usd = [r for r in daily if r["quote"] == "USD"]
    stopped = [r for r in daily if r["last_bar_before_archive_end"]]
    stopped_unlisted = [r for r in stopped if not r["listed_2026_12_06"]]
    totals = {"pairs": len(daily), "usd_quoted_pairs": len(usd), "pairs_stopped_early": len(stopped),
              "pairs_stopped_early_and_not_listed_2026_12_06": len(stopped_unlisted),
              "usd_pairs_stopped_early": sum(r["last_bar_before_archive_end"] for r in usd),
              "usd_pairs_stopped_early_and_not_listed_2026_12_06": sum(r["last_bar_before_archive_end"] and not r["listed_2026_12_06"] for r in usd),
              "map_rules": {k: sum(r["map_rule"] == k for r in daily) for k in sorted({r["map_rule"] for r in daily})},
              "stopped_early_definition": f"last daily bar more than {STOPPED_EARLY_DAYS} days before {ARCHIVE_END.date()}"}
    man = {"built_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
           "archive": {"coverage_end": "2026-09-30", "source_says": "each pair's first trade through 30 September 2026 "
                       "(support article and the ZIP's own README/MANIFEST.json, release r1, generated 2026-10-01)",
                       "quarterly_files_listed": ["Kraken_OHLCVT_2026Q1.zip", "Kraken_OHLCVT_2026Q2.zip", "Kraken_OHLCVT_2026Q3.zip"],
                       "quarterly_files_used": [], "why": "all three fall inside the Full file's coverage; none comes after it",
                       "zip_notes": ["README says 1,760 pairs; the ZIP holds 1,759 distinct pairs (1-min) and 1,758 at 5-1440 min",
                                     "BTCUSD has only a 1-minute file (2022-01-01..2023-12-31) plus BTCUSD_Daily_OHLC.csv; "
                                     "Bitcoin's full history is XBTUSD",
                                     "42 undocumented 30-minute files",
                                     "README refers to a SHA256SUMS.txt that is not in the ZIP; the parts are verified, single files can't be"]},
           "sources": src, "totals": totals, "renames_kept_separate": symbols.RENAMES, "pairs": per}
    with open(os.path.join(K, "MANIFEST.json"), "w", encoding="utf-8") as f:
        json.dump(man, f, indent=1)
    with open(os.path.join(K, "MANIFEST.md"), "w", encoding="utf-8") as f:
        f.write("# Kraken OHLCVT archive: manifest\n\nBuilt " + man["built_at"] + " by `research/build_kraken_data.py`.\n\n")
        f.write("Coverage ends **2026-09-30** (the support article and the ZIP's own README/MANIFEST agree). The 2026 Q1-Q3 "
                "quarterly ZIPs fall inside it, so none is merged and there are no seam conflicts.\n\n## Sources\n")
        f.write("| File | Bytes | sha256 | Downloaded |\n|---|---|---|---|\n")
        for s in src:
            f.write(f"| {s['name']} | {s['bytes']:,} | `{s['sha256']}` | {s['downloaded_at'] or 'built'} |\n")
        f.write("\n## Totals (daily files)\n")
        for k, v in totals.items():
            f.write(f"- {k}: {v}\n")
        f.write("\n## Notes on the ZIP\n" + "".join(f"- {n}\n" for n in man["archive"]["zip_notes"]))
        f.write("\nPer-pair coverage (first/last bar, bar count, days with no bar, base, quote, mapping rule, listed on "
                "2026-12-06, stopped early) is in MANIFEST.json.\n")
    print(json.dumps(totals, indent=1))


if __name__ == "__main__":
    main()
