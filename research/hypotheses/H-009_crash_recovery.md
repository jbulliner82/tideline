# H-009: What happens after BTC falls 30% from its 90-day high? (pre-registration + run spec)

Registered: 2026-12-06 by the research lead, **before any of this data was looked at for this question.**
Feeds: Claude's plan (staged dip orders and a recovery stop-buy) and the owner's "the market is down, buy" view.
This is **descriptive evidence for an investment decision, not a trading rule.** It can't promote a book.

## The honest limit, stated up front
Since 2018 there are probably **8–15 independent BTC drawdown episodes** of this size (estimate; the run counts them).
Forward windows of 90–180 days overlap across episodes in long bear markets. With n ≈ 10, no p-value will be strong.
So the decision rules below lean on **how many episodes agree**, not on one average.

## Data
- BTC/ETH/SOL daily bars from the Kraken archive (R-01). Extend BTC, ETH, SOL past the archive end to Dec 5, 2026
  with Kraken REST daily bars **only after** checking the overlap: archive and REST closes must agree within 0.5% on
  every overlapping day; otherwise stop and report.
- Altcoin basket: **archive only** (REST covers listed coins only, which would add survivorship).
- Sample: 2018-01-01 → data end. SOL exists on Kraken from mid-2021 only: SOL columns are N/A before its listing + 90 days.

## Episode definition (fixed now)
- D(t) = BTC close(t) / max(BTC close over t−89 … t) − 1 (closes, not intraday highs).
- **Trigger T0**: first day with D ≤ −30% while armed. H0 = that 90-day high.
- **Re-arm** when D > −15%, and at least 30 days after the last T0.
- Robustness only (report, don't choose by): re-arm at D > −10%; re-arm only on a new 90-day closing high.
- **In-sample**: T0 before 2024-01-01. **Holdout**: T0 from 2024-01-01 on (expect 2–5 episodes; a sanity check, not a test).
- **The current episode** (if T0 falls in 2025–26 with < 180 days of forward data) is reported separately as
  `open/censored` and excluded from every aggregate.

## Execution clock (one clock for every asset: BTC's)
Day 0 = the open after T0's close. All entries at a day's **open** after the signal close (no same-close fills), taker fee
plus slippage from `research/lib/costs.py`. Uninvested cash earns 0%. The value at each horizon is marked to the close and
charged one taker exit (so all strategies and controls pay the same round trip).

| Strategy | Buys (each asset uses BTC's signals) |
|---|---|
| **Lump** | 100% at day 0 |
| **Staged** | ⅓ at day 0; ⅓ at the open after BTC first closes ≤ 0.60 × H0; ⅓ after BTC first closes ≤ 0.50 × H0. Unfilled thirds stay cash for the whole 180 days |
| **Wait for 20-day high** | 100% at the open after BTC's first close > max(previous 20 closes), counting from T0. None within 180 days → cash |

Assets: BTC, ETH, SOL, and the **liquid altcoin basket** = equal weight of the 20 coins with the highest 30-day median
dollar volume among `universe.eligible(T0)` (point-in-time; fewer than 10 eligible → basket N/A for that episode).
A basket coin whose data ends inside the window: delisting rule from `exits.py` (base and stress both reported).

## Measures (per episode, per asset, per strategy)
- Return at days 7, 30, 90, 180 (net of costs), on **the whole intended amount** (cash counts).
- Max drawdown of the position's value from day 0 to 180 (from the first fill for Wait).
- Fill facts: did BTC reach −40% and −50% of H0 after T0, and on which day. **Report counts (k of n), not just percentages.**
- For Wait: days until entry; price paid vs day-0 price.
- Also the plain path: BTC's further fall after T0 (min close / T0 close − 1) and days to the bottom.

## Controls: matched random entry dates
- Pool per episode: every day within T0 ± 365 days that has 180 days of forward data and D > −30% (not in a crash state).
- 1,000 random dates per episode from that pool (seed recorded). Each control = **Lump** entry at that date, same costs.
- Second pool (sensitivity): all days within ±365 (any state).
- Per episode: excess = strategy return − mean control return, per horizon.
- Inference: (a) per-episode table; (b) sign count; (c) permutation test: draw one control date per episode, average,
  10,000 times → share of draws ≥ the strategy's average. One-sided, reported as is, never rounded into "significant".

## Questions and what will count as an answer (fixed now)
- **Q1 Is a −30% entry better than a nearby ordinary day?** "Yes" only if Lump's 180-day excess vs controls is
  positive in **≥ 70% of in-sample episodes** AND the median excess is positive AND the permutation share ≤ 0.10.
  Otherwise: "not shown". Same reading at 90 days, reported, but 180 is the pre-registered primary.
- **Q2 Staged vs Lump vs Wait.** One strategy "beats" another only if its 180-day return is higher in ≥ 70% of
  in-sample episodes **and** its median is higher. Max drawdown compared the same way. Anything else: "no difference shown".
- **Q3 Dip-order fill odds.** Given −30%, in how many episodes did BTC go on to −40%, −50%? (k of n, with a
  Wilson 90% interval.) This directly informs the plan's 40k/35k/30k orders.
- Then the **holdout** (`--unlock-holdout`): does each in-sample conclusion keep its sign? Report each episode.

## Biases to state in the result, whatever it shows
- Kraken's own history: 2018 has few liquid alts; early basket results are thin.
- Survivorship is handled for the basket by the archive, **not** for the choice of "BTC, ETH, SOL" (picked today).
  SOL in particular is a hindsight pick; label it so.
- Every episode in the sample eventually recovered on a long horizon; that is the sample, not a law.
- One regime change (ETFs, 2024+) makes old episodes less comparable; the holdout split shows whether it matters.

## Reproduce
`python research/h009_crash_recovery.py [--unlock-holdout]` → `research/results/2026-12-xx-H009-crash-recovery.md`
(+ `episodes.csv`, `strategies.csv`, `controls_summary.csv`, data manifest hashes, the hypothesis sha256 and git commit).
