# H-013: Combined trend score, weekly, long-only (pre-registration + run spec)

Registered: 2026-12-06, Research Lab. Shared rules: `H-012-021_COMMON.md` (family F1, confirmatory).
This is the disciplined version of "combine momentum with past results": one score that blends short and long
price history, instead of one 20-day breakout.

## Evidence behind it
Fieberg, Liedtke, Poddig, Walker & Zaremba, "A Trend Factor for the Cross Section of Cryptocurrency Returns",
JFQA 2025 (CoinMarketCap, Apr 2015 – May 2022, 3,244 coins, weekly, value-weighted): a combined trend signal
(CTREND) built from 28 technical signals earned 3.87% a week long-short (t = 5.19) before costs and 2.90% after
their 30/40 bp costs; break-even cost 1.41%; still significant in the largest 100 coins and in bear markets.
Limits they state: the top quintile alone had an alpha of 1.10% a week against crypto factors (t = 1.94); a one-day
implementation lag lowers the Sharpe ratio (0.94 → 0.64 in their design table); controlling for illiquidity cut the
alpha to 0.62% (10% level), so part of it is a liquidity effect.

## The score (fixed weights, no fitting)
We do **not** re-fit their elastic net (it adds a 52-week training step and many choices). Instead, the simplest
version of the same idea, decided now:
- For each eligible coin at Sunday's close, for each L in {3, 5, 10, 20, 50, 100, 200} days:
  x_L = close / SMA_L(close), using data up to that close.
- Rank each x_L across that week's eligible coins and scale the ranks to [−0.5, +0.5].
- **Score = the average of the available scaled ranks.** A coin needs at least 5 of the 7 (SMA-100 and SMA-200 need
  100 and 200 bars; younger coins use what they have). Price only; volume signals are left out (Fieberg et al.
  report little change without them, and Kraken's single-venue volume is noisy).

## Portfolio, controls, costs, statistics, pass rules
Identical to H-012 (same K, keep band, hard stop, book size, matched-coin controls, liquid-alt market, BTC, primary
statistic and the five pass conditions), with the score above in place of the 21-day return.

## Reported, never selected
Score without SMA-200; score with the 7 volume SMAs added (volume / SMA_L(volume), same ranking); rebalance every
2 weeks; no keep-band; costs `low`, `high`, `tier3`. Also descriptive: H-013 minus H-012 weekly returns (does the
blend add anything over plain 3-week return?), turnover, drawdowns, by BTC regime.

## Prediction (ESTIMATE)
Slower-moving than H-012, so lower turnover and lower costs. Most likely the better of the two after costs; still
uncertain whether a long-only version clears Kraken Tier 1 costs.

## Reproduce
`python research/h013_trend_score.py [--unlock-holdout]` → `research/results/2026-12-xx-H013-trend-score.md`
+ the same files as H-012. H-012 and H-013 should share one portfolio engine in `research/lib/` with its own
look-ahead test (a future price spike must not change any weekly ranking before it).
