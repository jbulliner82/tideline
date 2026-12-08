# H-020: Attention rising before the price moves (pre-registration, confirmatory)

Registered: 2026-12-06, Research Lab. Shared rules: `H-012-021_COMMON.md` (family F1). Idea 8 of the 10 new ideas;
ChatGPT V7 idea 6.

## Why
Liu & Tsyvinski (NBER w24877): for Bitcoin, one standard deviation more Google searches this week is followed by
1.84% higher return next week. Guidolin & Ionta (2026, 40 coins): search attention helps out of sample, but weakly
(average OOS R² 2.79%). Attention usually follows price, so the useful case is attention rising while price hasn't.

## Step 0: attention data (outcome-blind; may run before H-001R)
- Wikipedia daily pageviews (Wikimedia pageviews API, English Wikipedia, user traffic). The per-article series is
  believed to start in July 2015: check and record the real start date.
- Map every coin ever eligible in segment A to its English Wikipedia article by name, before any pageview or price
  is joined. Coins without an article are excluded and listed. Freeze `wiki_map.csv` with its sha256.
- Bias to state: coins with Wikipedia articles are older and bigger. Controls come from the same group.
- Google Trends is reported as a check only: its series are re-sampled and not point-in-time.

## The rule (weekly, Sunday close, next open)
- Pool: eligible coins with an article whose 7-day return is at or below that week's median (price hasn't run).
  Fewer than 15 such coins → cash that week.
- Abnormal attention = mean daily views over the last 7 days ÷ median daily views over days −97 … −8.
- Hold the top fifth of the pool by abnormal attention (min 3, max 10), equal weight, for one week. A coin selected
  again is kept without trading. Live hard stop as in H-012. `base` costs on actual turnover.

## Controls, statistic, pass
- Matched-coin portfolio: for each entry, 200 coins from the same pool (article, below-median 7-day return), same band
  and 30-day volatility tercile, held over the same dates.
- Primary statistic, pass conditions and reporting: as H-012 (weekly excess vs matched controls, net of `base`
  costs, Holm in F1, the five conditions).

## Reported, never selected
No price condition (all coins with an article); 14-day attention window; Google Trends instead of Wikipedia;
by BTC regime.

## Reproduce
`python research/h020_attention.py [--unlock-holdout]` → `research/results/2026-12-xx-H020-attention.md`
+ `wiki_map.csv`, `weekly.csv`.
