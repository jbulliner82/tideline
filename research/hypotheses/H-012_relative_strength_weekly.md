# H-012: Weekly relative-strength ranking, long-only (pre-registration + run spec)

Registered: 2026-12-06, Research Lab. Shared rules: `H-012-021_COMMON.md` (family F1, confirmatory).

## The idea and the evidence behind it
Rank liquid coins against each other by their recent return, hold the strongest, re-rank weekly.
- Liu, Tsyvinski & Wu (Journal of Finance 2022): a 3-week momentum factor is one of three factors that explain the
  cross-section of crypto returns.
- Dobrynskaya (2014–2020, ~2,000 coins): momentum at sort and hold periods up to about 2–4 weeks; reversal beyond
  about a month.
- Time-series vs cross-sectional study (CoinMarketCap with dead coins, 2013–2023): cross-sectional momentum is weak
  and "mostly originates from the long leg"; momentum is concentrated in good market states.
- What those papers don't settle for us: they use thousands of coins, assume 0.15–0.40% costs and often short the
  losers. We can only buy, and Kraken Tier 1 costs 0.40–0.80% a side before slippage.

## The rule (fixed; no free parameters chosen by results)
- Each week, at Sunday's daily close: score = close / close 21 days earlier − 1, for every eligible coin.
- K = ceil(N / 5) coins, minimum 3, maximum 10, where N = eligible coins that week. If N < 15, hold nothing that
  week (cash) and record it.
- **Buy** the top-K scores not already held, equal weight, at Monday's open.
- **Keep** a held coin while it is still eligible and its rank is in the top 40% of N. Otherwise **sell** it at
  Monday's open. Freed slots go to the next-best ranked coins not held.
- Each week, held positions are **not** rebalanced back to equal weight (saves turnover); new buys get
  1/K of current book value.
- Every position carries the live **hard stop** from `exits.py` (cost × (1 − min(1.6 × room, 45%)), intraday, gap
  fills at the open), because a live book must have a resting stop. A stopped coin can't be bought again until the
  next weekly rebalance. No soft stop, no trailing, no partial (the weekly re-rank is the exit).
- Book: starts at 35% of the live budget (the live momentum share; $4,900 with this copy's example budget), cash earns 0%.

## Controls
1. **Matched-coin portfolio (primary):** for every strategy entry (coin, entry date, exit date), 200 draws of a
   coin eligible on the entry date, same liquidity band, same 30-day volatility tercile (COMMON), not in that week's
   top quintile and not the coin itself, held over the **same dates** with the same hard-stop rule and costs. Same
   timing and holding, random selection. Each seed gives one control portfolio; the primary uses their average.
2. **Liquid-alt market:** all eligible coins, equal weight, rebalanced weekly, its own turnover charged.
3. **BTC** held over the whole segment; **cash**.

## Primary statistic
Weekly return of the strategy minus weekly return of the matched-coin portfolio (seed average), net of `base` costs,
segment A. One-sided p from the block bootstrap (COMMON).

## Pre-registered decision (segment A, `base` costs). Pass only if all hold
1. The primary p meets its Holm threshold in family F1.
2. The strategy's total net return over segment A is > 0 at `base` and at `high`, and beats the liquid-alt market
   portfolio at `base`.
3. Weekly excess is positive in at least two thirds of the full calendar years in A (rounded up).
4. Still positive without its best 2 weeks; no single coin earns more than one third of the net profit.
5. The strategy beats at least 95% of the 200 seed portfolios.

## Reported, never selected
Lookback 7, 14 and 28 days; no keep-band (sell anything outside the top K); rebalance every 2 weeks; no hard stop;
fixed K = 5; BTC/ETH/SOL included in the ranking; costs `low`, `high`, `tier3`. Also: weekly turnover, cost drag
per year, max drawdown and months in drawdown vs the liquid-alt market and BTC, results by BTC regime (descriptive).

## Prediction, written before any data (ESTIMATE)
Before costs the ranking probably beats random coins in A (the literature finds this). After Kraken Tier 1 costs,
turnover is the problem: at 40–60% a week, `base` costs come to roughly 0.5–1.2% of the book a week. Best guess:
less than even odds of passing at `base`; better odds at `tier3`.

## Reproduce
`python research/h012_relative_strength.py [--unlock-holdout]` →
`research/results/2026-12-xx-H012-relative-strength.md` + `trades.csv`, `weekly.csv`, `controls_summary.csv`,
the data manifest hashes, this file's sha256 and the git commit.
