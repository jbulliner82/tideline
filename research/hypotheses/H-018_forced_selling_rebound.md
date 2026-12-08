# H-018: Do liquid alts rebound more after a forced-selling flush than after an ordinary down day? (pre-registration, secondary)

Registered: 2026-12-06, Research Lab. Shared rules: `H-012-021_COMMON.md` (family F2: it can only time the plan's
existing dip buys, never become a book). Idea 6 of the 10 new ideas; ChatGPT V7 idea 8.

## Why
Some crashes are forced selling (liquidations, margin calls) rather than bad news, and forced selling tends to
overshoot. Liquidation and open-interest history isn't free, so this version uses what Kraken's own spot data shows:
a one-day flush on extreme volume. Funding is added only where H-016's Step 0 finds coverage.

## Definitions (fixed)
- Liquid-alt index: equal weight of `universe.eligible(date)` coins, daily.
- **Flush day:** the index falls ≥ 10% on the day **and** the index's dollar volume is ≥ 3× its prior 30-day median.
  At least 14 days between counted flush days.
- **Ordinary down day (controls):** index down 4% to 10% with volume < 3× median, within ±180 days of the flush,
  same BTC 200-day regime. 1,000 draws per flush, seed recorded.

## Test (segment A)
- Entry at the next day's open into the whole index (equal weight), `base` costs, exits at 7 and 30 days.
- Primary statistic: mean 7-day net return after flush days minus the mean of their controls. One-sided (> 0).
  Holm in F2. Fewer than 12 flush days in A → descriptive only, no verdict.
- Reported, never selected: 30-day horizon; BTC alone; the split by Kraken funding (mean funding over the 3 days
  before vs the flush day, where covered); overlap with H-009's −30% episodes.

## What the answer means
Pass: evidence for adding a "buy the flush" timing rule to the plan's dip orders (a proposal for the owner). Fail: dip
buys stay price-level based as now.

## Reproduce
`python research/h018_flush.py` → `research/results/2026-12-xx-H018-flush.md` + `flush_days.csv`.
