# H-012 to H-021: shared rules for the momentum family and the new-ideas program (pre-registration)

Registered: 2026-12-06 by the Research Lab, **before H-001R has run and before any archive data has been used for
these questions.** Outside timestamp: this file's copy in the claude.ai project files
(`research/prereg-2026-12-06-momentum/`). The PC copy goes to `research/hypotheses/` with its sha256 in the README.
Registered files are never edited; a change is a new file with a new number.

## Why this family exists
The owner asked for the best ways to improve the momentum results, including momentum plus news and momentum plus past
results, and then for 10 new ideas that look for what the price history alone doesn't show. The live breakout rule
lost 5.2% a trade in D-012 against 5.4% for random liquid coins, so the entry added almost nothing; costs (about
1.5% a round trip), a falling altcoin market and the exits did the damage. Published work finds crypto momentum mostly in **weekly cross-sectional rankings over 1 to 4 weeks**, in **combined trend scores**,
and mostly **in rising markets**; it says little about single-coin breakouts. H-012 to H-016 ask whether any of
those versions pays **for a long-only Kraken account at Kraken's real costs**. H-017 to H-021 test the new ideas
that can be tested on history with free or low-cost data. The rest wait for forward data (family F3 below).

## Data, universe, timing (all from `research/lib/`, spec R-01)
- Kraken OHLCVT archive, USD spot pairs, daily bars (hourly only where `exits.py` needs it; 1-minute bars for
  H-021's event windows only). Delisted pairs included.
- Universe each day: `universe.eligible(date)` and its liquidity bands L1/L2/L3. BTC, ETH, SOL excluded (as in the
  live momentum book). Delisting announcements have no history, and token unlocks are not in the archive
  (H-017 sources them separately): stated in every result.
- Signals use data up to and including the signal day's 00:00 UTC daily close. Every trade fills at the **next
  day's open**. No same-close fills.
- Weekly rebalance day (H-012, H-013): signals on the daily close that ends Sunday (bar dated Sunday), trades at
  Monday's open.

## Segments (same as H-001R)
| Segment | Dates (by signal/entry date) | Role |
|---|---|---|
| **A, unseen** | first date with ≥ 15 eligible coins → 2024-11-30 | **Confirmatory.** Pass/fail is decided here only |
| B | 2024-12-01 → 2026-03-31 | Reported, never counted. We have seen this market (an altcoin bear), which shaped these ideas |
| C, holdout | 2026-04-01 → archive end | Locked (`prereg.py --unlock-holdout`). Opened only after A's result file is committed; reported as "kept its sign or not" |

## Costs (`research/lib/costs.py`)
- `base` = Kraken Tier 1 (0.40% maker / 0.80% taker, the entry tier) with the band slippage of R-01.
  **Pass/fail uses `base`.** `high` must also stay positive where a criterion says so.
- Extra scenario, reported for every test: `tier3` = 0.22% maker / 0.38% taker, same slippage. Source: Kraken Pro
  fee page, checked 2026-12-06 (a higher-volume tier; tiers since
  2026-07-09). A result that is positive at `tier3` but not at `base` is reported as **"pays only at Tier 3"**,
  which is a decision for the owner, never a pass.
- Every buy and every sell is charged; portfolio tests charge actual turnover.

## Statistics
- Circular block bootstrap over calendar months, 10,000 resamples, seed recorded. One-sided p = share of resamples
  whose statistic is ≤ 0 (or ≥ 0 where the prediction is negative). Month blocks keep signals from one market event
  together; every result also reports how many distinct months and coins carry the result.
- Matched-date controls from `controls.py` (same day, same liquidity band, not signalling that day, not the coin
  itself), 200 draws per trade, seeds recorded.
- **Volatility matching** (added after ChatGPT's V7 audit, Part V §18: controls should match regime, volatility and
  liquidity). For H-012, H-013, H-019 and H-020 the control pool is also restricted to the event coin's tercile of 30-day realized
  volatility on that date (terciles across that day's eligible coins). If that leaves fewer than 5 coins, fall back
  to band-only for that draw and flag it. H-014 to H-016 use H-001R's registered controls as primary and report
  volatility-matched controls alongside. Same day already fixes the BTC regime.

## Data-use check before any run (added after ChatGPT's V7 audit, Part V §18)
"Unseen" has to hold for every agent, not just this chat. Before the first run of any test here, the researcher
writes `research/EXPERIMENT_REGISTRY.md` (one row per study ever run on Tideline data: who ran it — Claude, ChatGPT,
Codex or a person — which data source, which dates, which rules) from `research/results/`, `audit/` and the
DECISIONS log, and checks that no earlier study used Kraken data dated before 2024-12-01 to evaluate a price rule.
Known so far: D-012 and the Dec 4 study used Kraken REST bars, which reach back only 720 days (Dec 2024 onward;
KNOWN_ISSUES K-2). If any earlier use of segment A turns up, stop and report before running anything.

## Multiple testing: one error budget for the whole program (fixed now)
The owner asked for momentum improvements and for 10 new ideas. Every extra test on the same data raises the odds of a
fluke, so all of them share one budget, fixed before any of them runs.
- **Family F1, confirmatory (could each justify a shadow book): H-012, H-013, H-014, H-019, H-020, H-021.**
  Holm–Bonferroni on the six primary one-sided p-values at family α = 0.05 (smallest p must be ≤ 0.0083, then
  ≤ 0.01, 0.0125, 0.0167, 0.025, 0.05). A test that misses its Holm threshold fails, whatever its other numbers.
- **Family F2, secondary (filters on an existing book only, never a book on their own): H-015, H-016, H-017,
  H-018.** Holm at family α = 0.10.
- A test dropped **for data reasons decided before any outcome is computed** (its Step 0 finds too little data)
  leaves its family and the Holm count shrinks; the drop and its reason are logged. A test that ran stays in.
- **Family F3, prospective (forward-collected data):** ideas that need data Tideline is only starting to record or
  hasn't bought: cross-market lead at minute scale, Kraken order-book imbalance, the news latency log, USDT and coin
  flows to exchanges. Each gets its own file, registered before its data is first analysed, and F3 as a whole gets
  α = 0.05 (Holm across the F3 files registered at the time of each analysis). They never borrow from F1 or F2.
- **The combined model (idea 10, "one regularized walk-forward model that can abstain")** may only use features that
  passed in F1, F2 or F3, and is judged only on data none of them used: the holdout C after every component's
  result is committed, or forward data. It is never fitted and judged on segment A.
- H-001R keeps its own registered criteria, unchanged.
- Context stated in every result: the Dec 4 study tried 2,565 rules; with H-001R and H-012 to H-021, 2,576 rules
  have now been tested on Kraken data.

## Rules that apply to every test in the family
1. No parameter search on segment A. Every robustness table is fixed in the hypothesis file and reported, never
   chosen from. Anything not listed here is a new hypothesis with a new number.
2. A test that fails stays failed. No subgroup, cost scenario or segment rescues it.
3. A pass means: a proposal to the owner for a **shadow** book (or shadow filter) and then the promotion test in
   `docs/POLICIES.md`. The owner decides. Nothing in this family changes a limit, a mode or a live rule.
4. **Contamination clause.** If H-001R produced any output (events, returns, regime tables) before these files were
   committed on the PC, the run log must say so, and H-014, H-015 and H-016 are reported as **exploratory**, not
   confirmatory. The same applies to any test here whose data was analysed by anyone before its registration. The outside timestamp of this copy counts as the registration time only if the PC's H-001R output
   files are all dated after it.
5. Every result states: what was tested, the numbers at `base`, `high` and `tier3`, the Holm-adjusted verdict, and
   the biases above.
