# H-001R: Momentum breakouts, redone properly (R-03) — pre-registration + run spec

Registered: 2026-12-06 by the research lead, before any archive data was used for this rule.

## Why a redo, and the one thing that changes the design
The Dec 5 test (−5.2%/trade, random −5.4%) used REST data **Dec 2024 → Dec 2026**, currently listed coins only, one random
seed, random *dates* (not matched), and hard stops filled at the level. The rule's parameters were shaped on that window.
**So Dec 2024 → Sep 2026 is already "seen" data for this rule, including the queue's "last 6 months" holdout.**
The data this rule has never touched is Kraken's archive **before Dec 2024**. That is the primary test.

| Segment | Entries | Role |
|---|---|---|
| **A, unseen** | first date with ≥ 15 eligible coins (the run reports it; universe size only, not returns) → 2024-11-30 | **Primary confirmatory test** |
| B, seen | 2024-12-01 → 2026-03-31 | Reconciliation with D-012 only. Not evidence either way |
| C, holdout | 2026-04-01 → archive end | Locked. Opened only after A's result is committed. Seen in D-012, so weak for H-001R itself; it's kept clean for anything tuned later (H-011 exits) |

## The rule (exactly the live one; no tuning, no variants chosen by results)
From `docs/POLICIES.md` → Momentum, evaluated at each daily close using data up to that close:
eligible coin (`universe.eligible`), close > highest **high** of the prior 20 days (**check against autopilot's code
and use whatever it actually does; record which**), dollar volume ≥ 2.5 × median of the prior 20 days, close > 50-day SMA.
- Entry: next day's **open**; skipped if that open is > 1.05 × the signal close (the live chase cap).
- One open trade per coin; no new trade in a coin until 5 days after its exit (live rule). These are the **events**.
- Unlock filter: not applicable historically (no data); stated.
- Exits: `research/lib/exits.py` (the live exit engine with realistic fills). Costs: `costs.py`, all three scenarios.

## Controls (200 seeds)
- **Matched-date controls (primary):** for each event, 200 draws from the pool of coins eligible the same day, same
  liquidity band (L1/L2/L3), not signalling that day. Same entry (next open, same cap), same exit engine, same costs.
  Same date ⇒ same BTC regime by construction.
- **Same-coin controls (secondary):** the same coin on random non-signal days within ±90 days, with the same BTC
  regime (above/below 200-day SMA × 30-day BTC return tercile). Separates "picks good coins" from "picks good days".
- **Plain benchmarks:** BTC bought on the same day and held for the same number of days; cash (0%).

## Statistics
- Per event: excess = signal trade return − mean of its 200 matched controls.
- Primary: **mean excess per event in segment A, base costs**, 95% CI by circular block bootstrap over calendar
  months (10,000 resamples). Also: median, hit rate, mean without the best 2 events, share of profit from the top coin.
- The 200-seed picture: each seed gives one control per event → 200 control averages. Report the signal average's
  percentile among them.
- By year and by regime (descriptive; no subgroup gets to rescue the result).
- Fixed horizons too (the promotion test's language): 7 and 30-day returns from the entry open, same costs.
- Portfolio view (secondary, realism): the live budget × 35% book, the momentum per-coin cap, skip signals when full; equity curve,
  max drawdown, months in drawdown.

## Pre-registered decision (segment A, base costs)
**Pass** only if all hold:
1. 95% CI lower bound of mean excess > 0;
2. mean absolute return per trade > 0 after base costs, and > 0 after **high** costs;
3. still positive without the best 2 events; no single coin > ⅓ of the profit;
4. positive in at least 2 of 3 separate calendar years (promotion test #4);
5. the signal average beats ≥ 95% of the 200 control averages.

Anything else = **fail** (stays shadow). If it fails, no parameter search on A to "fix" it; a new idea is a new
hypothesis with its own registration and its own unseen data (there isn't much left: say so).
If it passes A, open C with `--unlock-holdout` and report whether it keeps its sign (C alone is too short to "pass").

## Reconciliation check (segment B)
Run the old `trail()` exits and 1.5% costs on segment B, currently listed coins only. It should land near −5.2%. If it
doesn't, explain before reporting anything else (it would mean the data or the rule port is off).

## Multiple testing
This registration tries **one** rule with **zero** free parameters. Cost scenarios and robustness tables are reported,
never selected. Context to state in the result: the Dec 4 study tried 2,565 rules; this rule came from that era.

## Reproduce
`python research/h001r_momentum.py [--unlock-holdout]` → `research/results/2026-12-xx-H001R-momentum.md`
+ `events.csv` (every signal, including skipped ones and the skip reason: R-12), `controls.csv`, `bootstrap.csv`.
The matched sample (events + controls with their full daily paths) is saved to `research/results/h001r_sample.parquet`
for H-011.
