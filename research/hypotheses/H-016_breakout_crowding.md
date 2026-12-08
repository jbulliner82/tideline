# H-016: Do breakouts into hot futures funding do worse? (pre-registration, secondary)

Registered: 2026-12-06, Research Lab. Shared rules: `H-012-021_COMMON.md` (family F2, secondary).

## Why
- Schmeling, Schrimpf & Todorov, "Crypto carry" (BIS Working Paper 1087; Management Science): the futures–spot
  carry can reach 60% a year, is driven by trend-chasing smaller investors seeking leverage, and "a high crypto
  carry predicts future price crashes".
- He, Manela, Ross & von Wachter, "Fundamentals of Perpetual Futures": past return momentum explains much of the
  futures–spot gap. So a breakout that comes with hot funding may be a crowded one.
- Tideline's crowd watch records funding and CoinGecko trending only from Dec 2026 (forward only).

## Step 0: coverage (outcome-blind)
Fetch Kraken Futures historical funding for every coin with a perpetual (public endpoint
`futures.kraken.com/derivatives/api/v3/historical-funding-rates?symbol=PF_<COIN>USD`; Kraken data only, no other
venue). Record each contract's first and last funding time. **How far back Kraken's altcoin funding goes is unknown
(not checked; the Research Lab's cloud session could not reach the endpoint).** Report how many H-001R segment-A
events have funding data at their signal time.

## The split (fixed)
- funding heat = mean funding rate over the 72 hours ending at the signal close, annualized.
- **Hot** = top third of funding heat among all covered segment-A events (cut-offs computed from funding values
  only, before any outcome is joined). **Rest** = the other two thirds.

## Test (segment A, `base` costs)
- Primary statistic: mean excess (vs 200 matched controls) of hot events minus rest. One-sided (hot < rest), block
  bootstrap by month. Holm in family F2.
- Fewer than 20 hot events with coverage → descriptive only, no verdict. Say so plainly.

## What a pass would mean
A "skip when funding is hot" filter is worth adding in shadow to the breakout book. Trending-list crowding stays a
forward-only question (no history).

## Reproduce
`python research/h016_crowding.py` → `research/results/2026-12-xx-H016-crowding.md` + `funding_coverage.csv`,
`funding_by_event.csv`.
