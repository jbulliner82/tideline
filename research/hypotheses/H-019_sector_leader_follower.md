# H-019: When one coin in a sector jumps, do the others follow? (pre-registration, confirmatory)

Registered: 2026-12-06, Research Lab. Shared rules: `H-012-021_COMMON.md` (family F1). Idea 7 of the 10 new ideas
(H-006, lead-lag inside a theme); ChatGPT V7 idea 2 ("delayed beneficiaries"). This is the STRK/quantum question
asked of history: when the first mover jumps, is there time to buy the related coins?

## Step 0: the sector map (outcome-blind; may run before H-001R)
- Fetch CoinGecko's category list for every coin ever eligible in segment A, once; record the fetch date.
- Keep sector and use-case categories (for example DeFi, Layer 1, Layer 2, Gaming, AI, Privacy, Oracle, Storage,
  Meme, Exchange token). Drop categories about investors or portfolios, launchpads, exchange or chain ecosystems,
  and token standards. Apply this from category names only, before any return is computed. Freeze
  `sector_map.csv` and record its sha256.
- Bias to state: categories are today's labels. Some narratives (AI, for example) didn't exist as categories in
  2019, so membership carries hindsight about labels, though not about returns.

## Events (daily closes, segment A)
- **Leader day:** a coin in a category with ≥ 4 eligible members closes ≥ +15% on the day, on dollar volume ≥ 3× its
  20-day median, while the category's other eligible members average < +5% that day.
- A leader in several qualifying categories counts once, in its smallest qualifying category. One event per category
  per 5 days.
- **Followers:** every other eligible member of that category, equal weight, bought at the next open, sold at the
  open 5 days later, `base` costs.

## Controls and statistic
- For each follower, 200 matched coins (same day, same band, same 30-day volatility tercile, not in that category).
- Primary statistic: mean excess of followers over their controls, 5-day hold, net of `base` costs. One-sided (> 0),
  block bootstrap by month, Holm in F1.

## Pass (segment A) only if all hold
1. Primary p meets its Holm threshold.
2. Followers' mean absolute net return > 0 at `base` and `high`.
3. Excess positive in at least two thirds of the full calendar years in A with ≥ 10 events.
4. Still positive without the best 2 events; no category or coin more than one third of the profit.
Fewer than 40 events in A → descriptive only, no verdict.

## Reported, never selected
Holds of 1, 3 and 10 days; leader thresholds +10% and +25%; followers in the leader's band only; by BTC regime.

## Reproduce
`python research/h019_sector_follow.py [--unlock-holdout]` → `research/results/2026-12-xx-H019-sector-follow.md`
+ `sector_map.csv`, `leader_events.csv`.
