# H-021: Listing news from other exchanges, and how fast you'd need to be (pre-registration, confirmatory)

Registered: 2026-12-06, Research Lab. Shared rules: `H-012-021_COMMON.md` (family F1). Idea 2 of the 10 new ideas,
combined with ChatGPT V7 §14 (measure how much a faster news path is worth before paying for one).

## Question
When Binance or Coinbase announces a spot listing of a coin that already trades on Kraken, how much of the Kraken
price move is still left 1, 5, 15 and 60 minutes after the announcement? Tideline's news check runs about every
15 minutes, so the 15-minute row is today's speed.

## Step 0: the event list (outcome-blind; may run before H-001R)
- Listing announcements from the exchanges' own official announcement pages for segment A dates, with the time to
  the minute, the source URL and how the time was established. If a page can't be reached from the PC, use Internet
  Archive copies; third-party aggregators only when checked against a primary.
- Keep coins with a Kraken USD pair and at least 30 days of Kraken history at the announcement. Freeze `events.csv`
  with its sha256 before any price is joined.
- Kraken 1-minute bars for these coins, from t0 − 24 h to t0 + 7 days, extracted from the archive ZIP kept by R-01.

## Test (segment A)
- For L in {1, 5, 15, 60} minutes: buy at the close of the minute bar at t0 + L, sell at t0 + 24 h. Taker fee both
  sides and **twice** the band slippage (fast, thin markets). A minute with no trade fills at the next traded bar.
- Controls: 200 matched coins at the same minute (same band, no announcement within ±7 days), same fills and costs.
- **Primary statistic:** mean net excess return of the 15-minute entry over its controls. One-sided (> 0), block
  bootstrap by month, Holm in F1. Fewer than 30 events → descriptive only, no verdict.

## Pass (segment A) only if all hold
1. Primary p meets its Holm threshold.
2. Mean absolute net return of the 15-minute entry > 0 at `base` and `high` costs.
3. Positive in at least two thirds of the full calendar years in A with ≥ 10 events.
4. Still positive without the best 2 events; no single coin more than one third of the profit.

## Always reported
The whole latency curve (L = 0, 1, 5, 15, 60 minutes), the move in the 24 h before t0 (leaks), by exchange, by year,
1-hour and 7-day exits. If only the 1-minute row is positive, the verdict is **"speed only"**: evidence that a faster
news path has value, with a number on it, but not a trading rule. That would go to the owner as a build-and-cost decision.

## Reproduce
`python research/h021_listing_speed.py [--unlock-holdout]` → `research/results/2026-12-xx-H021-listing-speed.md`
+ `events.csv`, `latency_curve.csv`.
