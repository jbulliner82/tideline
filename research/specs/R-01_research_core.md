# R-01/R-02 spec: portable data + one shared research core

Status: SPEC (research lead, 2026-12-06). Every later study (H-009, H-001R, H-010, H-011) depends on this.
Owner of the run: Researcher worker. No trading code, `config.json` or `data/secrets/` is touched.

## Part A. The Kraken archive

1. **Check what exists first** (do not assume dates). Kraken's support article
   (support.kraken.com/hc/en-us/articles/360047124832) says the *full* ZIP runs from each pair's first trade
   **through 30 June 2026**, with **quarterly** ZIPs after that. Our fact-check said "through 30 Sep 2026".
   Resolve it: fetch the article, list every file it links (full parts + quarterly ZIPs), and record the answer
   in the manifest. Use the Full ZIP plus every quarterly ZIP after it (2026 Q3 if published).
2. **Disk:** the full set is ~5 parts × ~2 GB. Check free space on E: first (need ≥ 25 GB). Stop and report if short.
3. **Download** to `data/research/kraken/raw/` with `curl.exe -O` (resume with `-C -`). Verify every part against
   `OHLCVT_Full_PARTS_SHA256SUMS.txt`; a mismatch = re-download that part, never "close enough".
4. **Reassemble** (`copy /b part00 + part01 + ...`) and **extract only `*_1440.csv` and `*_60.csv`** to
   `data/research/kraken/ohlcvt/{1440,60}/`. (1-min files are huge and not needed; keep the ZIP for provenance.)
5. **Format** (Kraken's stated format): no header; each row `timestamp, open, high, low, close, volume, trades`;
   timestamps are UTC seconds; **missing bars mean no trades** (not zero-filled).
6. **Merge quarterly files** onto the full set per pair. At each seam: no duplicate timestamps; if a timestamp
   appears in both, values must be identical, else log it in `seam_conflicts.csv` and keep the newer file's row.
7. **Convert** each interval to one Parquet table per interval (`pair, ts, o, h, l, c, v, trades`) in
   `data/research/kraken/parquet/`. If pyarrow isn't installed, install it in a research venv, not the trader's Python.

## Part B. The manifest (`data/research/kraken/MANIFEST.json` + `MANIFEST.md`)
Per source file: name, URL, bytes, sha256, downloaded_at. Per pair and interval: first bar, last bar, bar count,
days with no bar, quote currency, base asset (normalized, see C1), `last_bar_before_archive_end` (true = the pair
stopped trading before the archive's end, i.e. probably delisted). Totals: pairs, USD-quoted pairs, pairs that
stopped early. **Check the queue's claim of "about 350 delisted pairs" against this count and report the real number.**

## Part C. The shared research core: `research/lib/` (standard library + numpy/pandas/pyarrow only)

| Module | Must do | Test (in `research/tests/`) |
|---|---|---|
| `data.py` | Load daily/hourly bars from Parquet; **fail loudly** if a file is missing (no silent skips). Drop the last bar if it isn't complete. Never read `/home/claude/...` or exec other scripts. | Missing file raises; incomplete last bar dropped |
| `symbols.py` (C1) | Map archive pair names to base assets (Kraken's X/Z prefixes: XXBT→BTC, XETH→ETH, XDG→DOGE...). USD-quoted spot pairs only (what Tideline trades). Do **not** drop bases that start with "Z" (the old script did, R-01). Renamed coins (e.g. MATIC→POL) stay separate assets; list them. | Known mappings; a "Z…" alt survives |
| `universe.py` | `eligible(date)` uses **only bars dated before `date`**: ≥ 90 days of history with ≥ 80 actual bars; median 30-day dollar volume (close × volume) ≥ $400k; not BTC/ETH/SOL; not stable/fiat/wrapped/gold (reuse `autopilot.NOT_COINS` + the old STABLE set) and not "stable-like" (90-day stdev of daily returns < 0.5%, listed). Liquidity band of each eligible coin: **L1 $0.4–1M, L2 $1–5M, L3 ≥ $5M**. Delisting announcements are not in the archive, so that live filter can't be applied historically: say so in every result. Token unlocks: no history; same note. | Injecting a future price spike doesn't change `eligible(date)` (look-ahead test) |
| `regime.py` | BTC regime per day from data up to the previous close: above/below 200-day SMA; 30-day BTC return tercile (terciles fixed on the in-sample period only). | Look-ahead test |
| `costs.py` | Fees 0.40% maker / 0.80% taker (Kraken's tier on Dec 5). Slippage **per side** by band (ESTIMATE, to be calibrated from `data/live_trades.csv` once there are ≥ 20 live fills): BTC/ETH 0.05%, SOL 0.10%, L3 0.15%, L2 0.35%, L1 0.70%. Three scenarios: `low` (maker entry, half slippage), `base`, `high` (2× slippage). | Round-trip numbers in a table |
| `exits.py` | The live exit rules from `docs/POLICIES.md` → Exits, in precedence order. **Import autopilot's own exit function if it is a pure function; otherwise port it and list every deviation at the top of the file.** Fill rules: hard stop intraday — if the bar opens below it, fill at the **open** (gap); else fill at the stop minus slippage. Daily-close soft stop → sell at the **next bar's open**, taker. +50% third → maker at the level when the high reaches it. **Same bar touches both a stop and the +50% level → resolve with hourly bars; if hourly is missing, assume the stop came first.** No time limit (live has none); a trade still open at data end is marked to market and flagged `censored`. Delisting (pair's data ends mid-trade): exit at last close minus taker and 2% slippage (`base`), and −50% (`stress`). | Gap-through-stop fills at open; same-bar ambiguity uses hourly; delisting path |
| `controls.py` | Date-matched control draws: for an event (coin, date), the pool = coins eligible that date, same liquidity band, not signalling that date, not the coin itself. Seeds fixed and recorded. Pool < 5 coins → event flagged `thin_control`. | Pool never contains a coin ineligible that date |
| `stats.py` | Circular block bootstrap over calendar months (10,000 resamples); permutation test; sign test; "without best 2 events". | Known-answer checks |
| `prereg.py` | Before any run: the hypothesis file's sha256 must equal the one in `research/hypotheses/README.md`, and the file must be in a git commit older than the run (record the commit). **Holdout lock:** holdout numbers are computed only with `--unlock-holdout`, which refuses unless the in-sample result file exists, is committed, and its sha256 is recorded in the holdout result. | Refuses with a changed hypothesis file; refuses holdout without the in-sample file |

## Part D. Make the old scripts portable (R-01/R-02)
- `pit_backtest_momentum.py`: read through `research/lib/data.py` from `data/research/` (or `data/research/rest_ohlc/`
  for the old REST JSON files if they still exist on the PC; copy them there with their own manifest).
- `parabolic_entries_check.py`: remove the `exec(open("final.py")...)`; import what it needs from the momentum script/lib.
- `gdelt_fetch.py`: record failed fetches in a `gdelt_failures.csv`; no silent skips.
- **Acceptance:** one command each, from a clean clone + the data folder, prints the same numbers as
  `research/results/2026-12-05-momentum-pit.md` (590 trades, −5.2%) **when pointed at the old REST files**. If the old
  files are gone, say so; then reproduce on the archive with the same window (Dec 2024 → archive end, currently listed
  coins only) and explain any difference.

## Output
`research/results/2026-12-xx-R01-data.md`: manifest summary, coverage table, the delisted-pair count, seam conflicts,
the lib's tests passing, the reproduction check. Then mark QUEUE item 1 done.
