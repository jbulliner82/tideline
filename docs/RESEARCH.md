# What was tested, and what it found

All studies used Kraken data and assumed realistic costs (about 1–1.5% round trip: fees plus slippage), with entry
at the next day's open (no peeking). Write-ups for the later studies are in [`research/results/`](../research/results);
the registrations they answer to are in [`research/hypotheses/`](../research/hypotheses).

## First pass (Dec 4, 2026)
Data: Kraken daily OHLC for 665 USD pairs (Dec 2024 – Dec 2026), Kraken futures funding for 195 perpetuals (1 year),
Fear & Greed since 2018, Kraken weekly BTC/ETH/SOL since 2013/2015/2021, GDELT news counts for 7 coins.

1. **2,565 price/volume/funding/sentiment rules**, trained on Mar–Dec 2025, tested on 2026. Correlation between a
   rule's training result and its test result: 0.04–0.30. The best training rules mostly lost money in 2026. Price
   patterns predicted *big moves*, not their direction.
2. **Big-move odds:** every pattern that raised the chance of +50% within 30 days raised the chance of −30% more.
3. **Extreme fear (F&G < 15):** BTC since 2018, 12 episodes. Median 26-week return −0.9% vs +13.2% for all weeks.
   Not a buy signal by itself.
4. **New Kraken listings (397):** bought on day 2 → median −7% at 7 days, −22% at 30 days, −34% at 90 days; 38%
   lost half. Blocked by the radar's guards.
5. **Futures funding (crowded shorts):** a small effect, not positive after costs.
6. **News attention (GDELT, 7 coins):** looked strong (+32% average at 30 days) but it was all one coin; without it,
   −2.6%. Unproven.

## Momentum, done properly (Dec 5)
A first backtest of 20-day-high breakouts looked good (+5.6% a trade) but chose its coins by their volume over the
*last* six months: hindsight. Choosing coins only by what was known at the time: 590 trades, **−5.2%** a trade after
costs, the same as random liquid coin-days (−5.4%). No edge. Momentum and news themes moved to shadow mode (logged and
graded, no money). [Write-up](../research/results/2026-12-05-momentum-pit.md).

"Parabolic" breakouts looked spectacular (25 signals, +82% average) but were 8 independent events; counted once per
coin, a coin flip with a fat tail. A later point-in-time re-run gave −4.6% (D-056).

## Crash buying (H-009, Dec 6–7)
After BTC fell 30% from its 90-day high (8 in-sample episodes, 2018–2023, plus a holdout opened only afterwards):
- Buying the day after the drop did **not** beat buying on a nearby ordinary day, for BTC, ETH, SOL or an altcoin
  basket.
- Buying in thirds (at −30%, −40%, −50%) mostly cut the drawdown, not the return.
- After −30%, BTC went on to −40% and −50% within 180 days in 7 of 8 episodes.
- One episode moved several median comparisons across the decision line, so those return verdicts are reported as
  "no reliable difference". Descriptive evidence for an investment decision, never a trading rule.

## The statistics themselves (M-001b, Dec 7)
Before running the confirmatory tests, the test machinery was checked on meaningless strategies (random, shifted and
swapped signals) on one data segment. Two screens **failed**: a 3-month block bootstrap with only 5 blocks gives
p-values that are too small, so it would have "found" edges in noise. The confirmatory tests stayed blocked until a
registered fix. [Write-up](../research/results/2026-12-07-M001b-false-discovery-lab.md).

## Method (what made the results trustworthy)
- **Point-in-time universes.** A coin counts on a day only if it qualified on data available before that day
  (`research/lib/universe.py`). Anything chosen by later volume, price or listing status is invalid.
- **Pre-registration.** Each hypothesis is written down before testing: the rule, the data window, the universe rule,
  the cost assumption, the number of variants, and what counts as failure. The file is fingerprinted (sha256) and
  committed; `research/lib/prereg.py` refuses to run a confirmatory test on a changed registration.
- **Segments.** History is split into an unseen confirmatory segment (A), an exploration segment (B) and a holdout
  (C); `research/lib/segments.py` refuses to serve a segment a study is not allowed to see.
- **Matched controls.** Every signal is compared with random entries on the same day, matched on liquidity band,
  regime and volatility (`research/lib/controls.py`, spec R-14b).
- **Realistic costs.** Fee tiers, spread and slippage by liquidity band (`research/lib/costs.py`).
- **An experiment registry and a data-use check** before every run: one row per study ever run, and a stop if a study
  has already looked at the data a confirmatory test needs.
- **Calibrated statistics.** The false-discovery lab above: run the full pipeline on noise first.
- **Forward records.** Shadow books, a daily snapshot of every liquid coin, crowd and theme history, all recorded
  point-in-time because that history can't be collected after the fact.

## Bottom line
No public-data pattern showed an edge that survived point-in-time testing and realistic costs. The project was
stopped before any buy rule passed its promotion test.
