# H-010: The quantum-security news, Nov 30 → Dec 5, 2026 — event study spec (descriptive)

Registered: 2026-12-06 by the research lead. Related: H-006 (lead-lag inside a theme).
**This is one cluster of related news. n = 1. It can describe what happened; it cannot validate a rule or move a
book out of shadow.** Its value: a clean event record (R-07) and the first data point for H-006.

## Step 0 — capture the data NOW (time-sensitive, minutes of work; do this before QUEUE item 1)
Kraken's REST OHLC returns only the last 720 bars: 15-min bars reach back ~7.5 days (Nov 30 rolls off around
Dec 7–8), hourly ~30 days. The archive won't cover December until a later quarterly file.
- REST OHLC, intervals 15 and 60, for STRK, ALGO, NEAR, BTC, ETH, **QRL if Kraken lists it (check AssetPairs;
  if not listed on Kraken, record "not on Kraken" and do not mix in another venue's prices)**, plus every coin in
  `config.json` → themes → quantum (read-only), plus 10 control coins (below). Save raw JSON + sha256 to
  `data/research/events/2026-11-30_quantum/raw/` with the fetch time.
- Kraken Futures historical funding for each coin's perpetual, if one exists (public endpoint
  `futures.kraken.com/derivatives/api/v4/historicalfundingrates?symbol=PF_...`), same folder.
- For sub-15-minute timing around the four event times only, Kraken's public `Trades` endpoint pages back by `since`;
  pull ±6 hours around each event for STRK, BTC, ETH.

## Step 1 — the event record (R-07 format), one row per news item
Fields: `event_id, cluster_id, published_at_utc, source, primary_url, first_seen_at_utc (Tideline's own logs, if any),
event_type, claim, assets_named, direction_claimed, novelty (new / follow-up / restatement), confidence_of_timestamp`.
- Use primary sources for the time (company blog/post timestamps, the NSA advisory page, the White House PDF, the
  StarkWare post or governance forum). News articles only to locate the primary. Facts already checked are in
  `audit/FACTCHECK_2026-12-05.md` §B (B13–B17); keep its corrections (the Starknet roadmap is June 30, not August).
- Minimum items: E1 Anthropic's lattice papers (Nov 30, US evening), E2 NSA advisory + ONCD/NSA/CISA statement (Dec 2),
  E3 StarkWare's quantum-resistant settlement proposal (Dec 3), E4 Anthropic/OpenAI joint statement (Dec 5).
- first_seen: search Tideline's own news/radar/theme logs under `data/` (read-only) for the earliest matching headline.
  The lag between published_at and first_seen is itself a finding (how late our feeds are).
- Note in the record, from the fact-check: none of these items implicates the elliptic-curve signatures BTC and ETH use.
  Any price reaction is narrative, not a change in those chains' security.

## Step 2 — prices (hourly; 15-min where available)
- Window: Nov 28 00:00 UTC → Dec 6 00:00 UTC.
- **Abnormal return** per coin per hour = return − β × BTC return, β from hourly returns Oct 15 → Nov 27 (pre-window).
  ETH and BTC themselves: raw returns.
- **Controls**: 10 coins drawn (seed recorded) from coins eligible on Nov 29 in the same liquidity bands as STRK/ALGO/NEAR,
  excluding anything in the quantum theme. Same abnormal-return method. Shows how big a "normal" move was that week.
- For each coin and event: cumulative abnormal return at +1h, +6h, +24h, +72h; volume vs its 20-day hourly median;
  funding before/after.
- **Who moved first:** for E1 and E3, the first hour (and 15-min bar) where abnormal return > 2 σ (σ from the pre-window)
  with volume > 3 × median. Order the coins by that time. Ties within one bar are ties.
- **Who didn't:** coins in the theme list with no abnormal move > 2 σ within 72 h.

## Reading the result (fixed now)
- A coin "reacted" only if its move beats the control coins' largest move that week, not just 2 σ.
- "Led" means moved in an earlier bar than the others **and** before the news was first seen by Tideline.
  Anything moving before the published_at time is reported as such (leak, other news, or noise), not explained away.
- No average across coins is called an "effect". It's a description of one week.

## Output
`research/events/2026-11-30_quantum.jsonl` (the event record) and `research/results/2026-12-xx-H010-quantum-event.md`
(timeline chart data, the coin table, first-mover order, feed lag, what didn't move), manifest with hashes.
