# R-13b spec: public-data collectors (supersedes R-13)

Status: SPEC rev 2, Research Lab, 2026-12-06. Supersedes `R-13_public_data_collectors.md` (written ~17:00 UTC the same
day, never built or run). Changes come from ChatGPT's independent review (file 17, §7.1), listed at the end.
Research only. Nothing here reads a key, places an order, or feeds the trader.

## Separate roots (resolves the conflict with the security package's research identity)
| Root | Holds | Collector access |
|---|---|---|
| `<production folder>\` | Production service, ledgers, key (`data\`) | **none** except read of `research\collectors\` (its code) |
| `<research root>\` | Public research datasets: `raw\`, `manifests\`, `health\`, `selection\` | read/write |
The collector never needs `<production folder>\data\`: it picks its own symbols from Kraken's public data (C0), not from the
trader's universe snapshot. Paths are a proposal; the security stream may rename them.

## Hard boundaries (checked by the Research Lab before it starts)
- Code in `research/collectors/` (versioned), own venv. Never imports `live.py`, `autopilot.py`, `challenge.py`,
  `crowd.py` or `dashboard/`. Public hosts only, from `research/collectors/hosts.txt`. No API key, no account calls.
- **All received content is untrusted research data:** never executed, never rendered as HTML, never handed to an
  AI agent as instructions.
- **Disk guard:** stop writing (and record why in `health\`) if `E:` has less than 50 GB free or
  `<research root>\` exceeds 200 GB, so research can never fill the production disk.

## Timestamps and clock (every record)
- Three times kept apart: **exchange event time** (from the message), **arrival time** (socket read, ns), **ingestion
  time** (when written).
- Clock file every 10 minutes: NTP offset, its uncertainty (half the round trip), and discontinuities (wall clock vs
  monotonic clock jumping by more than 1 s). OPS O-5: Windows time had never synced.

## C0. Point-in-time symbol selection (daily 00:10 UTC)
From Kraken public daily OHLC for every USD pair: median over the last 30 complete days of close × volume. Take BTC/USD,
ETH/USD, SOL/USD plus the top 40 others. Write `selection\YYYY-MM-DD.json` (inputs, method, result, sha256). This is a
collection choice, not the research universe; research rebuilds eligibility from the archive.

## C1. Kraken spot WebSocket v2, public (`trade`, `book` depth 10)
Kraken docs (checked 2026-12-06): `trade` carries taker side, price, qty, order type, per-book `trade_id`, timestamp;
`book` sends a CRC32 of the top 10 levels.
- **Raw first:** every frame stored as received bytes, **including malformed ones** (flagged), price/qty kept as the
  exact strings received (the checksum needs that precision).
- Verify each book checksum. Mismatch → log, resubscribe, write a **resync boundary** marker; data between the mismatch
  and the new snapshot is a gap.
- `gaps.csv`: symbol, channel, from, to, reason (trade_id jump, reconnect, resync, disk guard). Never filled in.
- Hourly `JSONL.gz` per channel; daily manifest with file sha256s.

## C2. Listing status and exchange status
- `AssetPairs` every 15 minutes; store each **status transition** with the bounds (last poll before, first poll after).
  A snapshot shows when Kraken's status changed in our view, not when a listing became effective: say so.
- Kraken listing and delisting **announcements** are captured by C3 (their own publish times).
- `SystemStatus` every 5 minutes.

## C3. Primary sources: first-seen log
- Poll each source in `sources.csv` (name, URL, type, poll seconds, terms note) every 60 s. Start with: Kraken blog and
  status announcements, Coinbase blog, SEC press releases, Federal Reserve press releases, CISA advisories, governance
  forums (Discourse `latest.json`) for plan coins. Others only if reachable and their terms allow polling.
- Each item: `source, guid_or_id, url, title, source_published_at, seen_lower_bound (last poll without it),
  seen_upper_bound (first poll with it), content_sha256`. **First-seen is a bound on our discovery, not the true first
  public availability.**
- **Revisions:** re-fetch each item at +1 h, +24 h and +7 d; a changed body is stored as a new revision with its hash.
- **De-duplication** by (source, guid/id, content hash), not by URL alone, so distinct events at one URL survive.

## C4. Kraken Futures public tickers (after C1–C3 are stable)
Funding, open interest and mark price for every perpetual every 5 minutes.

## Acceptance
1. **Storage pilot:** 24 hours, then 7 days, with bytes per day per channel measured. The ~15 GB/month figure in R-13
   was an estimate and is replaced by the measurement.
2. 24-hour health note: messages per channel, gaps (count, minutes), resyncs, reconnects, malformed frames, clock
   offset range and discontinuities.
3. Replay: rebuild one hour of the BTC/USD top-10 book from stored frames; every checksum matches.
4. Code check by the Research Lab against the boundaries above.
The 24-hour run is an operational milestone, not evidence of months of reliability. A monthly health note follows.

## Running it
A plain, deterministic process, not an AI worker, started by a Windows task at boot with restart on failure, under
the account the owner chooses. ChatGPT recommends a restricted standard-user identity rather than the owner's own (file 17 §7.1).

## Changes from R-13 (ChatGPT file 17 §7.1)
Separate research root instead of `data/research/live/`; own symbol selection (no read of `data\`); three timestamps;
clock uncertainty and discontinuities; malformed frames kept; exact-string precision; resync boundaries; 15-minute
status transitions with bounds; content revisions; de-dup by id and content; discovery bounds; disk guard; untrusted
content rule; storage pilot.
