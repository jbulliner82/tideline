# H-014: The live breakout rule, taken only while BTC is above its 200-day average (pre-registration)

Registered: 2026-12-06, Research Lab, **before H-001R's first run.** Shared rules: `H-012-021_COMMON.md`
(family F1, confirmatory). H-001R reports regime subgroups as descriptive; this file makes one of them
confirmatory in advance, so it can't be chosen after seeing the table.

## Why
The D-012 test ran mostly in a falling altcoin market. The time-series vs cross-sectional study (2013–2023) finds
crypto trend effects significant in good market states and "always insignificant" in bad ones. Against that,
Rozario et al. find simple BTC trend-timing weak under realistic testing. So: plausible, not proven.

## Events
Exactly H-001R's events in segment A (the live rule, its entry at the next open with the 5% chase cap, the 5-day
re-entry wait, `exits.py` exits, `costs.py` costs). No new rule. Uses `research/results/h001r_sample.parquet`.

## The filter (fixed)
An event is **ON** if, at its signal close, BTC's daily close > BTC's 200-day simple average of daily closes (from
`regime.py`, data up to that close). Everything else is OFF.

## Primary statistic
Mean net return per ON event at `base` costs, segment A (absolute, not excess). One-sided p by block bootstrap.

## Pre-registered decision (segment A). Pass only if all hold
1. The primary p meets its Holm threshold in family F1.
2. Mean net return per ON event > 0 at `high` costs too.
3. Positive in at least two thirds of the full calendar years in A that have ≥ 10 ON events.
4. Still positive without the best 2 ON events; no single coin more than one third of the profit.
5. **The breakout must add something:** mean excess of ON events over their 200 matched same-day controls (from
   H-001R) is > 0.

If 1–4 hold but 5 doesn't, the verdict is **"timing only"**: the market filter made the money, not the breakout.
That is not a pass for the momentum book. It would justify a new, separately registered test of a plain
regime-timed liquid-alt basket on data not yet used.

## Reported, never selected
ON vs OFF difference; the filter on the equal-weight liquid-alt index above its own 100-day average instead of BTC;
BTC 30-day return > 0 instead of the 200-day average; BTC bought and held over the same ON windows; costs `low`,
`tier3`. Also the number of ON events per year (if A has fewer than 60 ON events, say so first).

## Prediction (ESTIMATE)
ON events do better than OFF events in absolute terms. Whether they beat same-day random coins (condition 5) is
the real question; best guess is that most of the gain is market timing.

## Reproduce
`python research/h014_breakout_regime.py [--unlock-holdout]` → `research/results/2026-12-xx-H014-breakout-regime.md`
+ `events_on_off.csv`.
