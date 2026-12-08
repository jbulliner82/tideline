# H-011: Exit families on the matched sample (K-5) — pre-registration + run spec

Registered: 2026-12-06 by the research lead. **Runs only after H-001R** and uses its saved sample
(`research/results/h001r_sample.parquet`: every signal event and its 200 matched controls with full daily paths).

## Question
Which exit treats a liquid altcoin position best after realistic costs: the live exits, or a simpler family?
This matters even if momentum has no edge: the plan's non-core coins and any future book use the same exits.
**Key point: an exit is judged on the control entries as much as on the signals.** If it only helps the signals,
it's probably fitting noise in a few hundred trades.

## Variants (12 in total, fixed now; nothing added after seeing results)
| # | Family | Rule |
|---|---|---|
| V0 | Live | `docs/POLICIES.md` exits, as in `exits.py` |
| V1–V3 | Volatility stop on daily close | stop = highest close × (1 − k × ATR14%), k = 2, 3, 4; hard stop as live |
| V4–V5 | Fixed trailing on daily close | 15%, 25% below highest close; hard stop as live |
| V6–V8 | Time stop | live exits plus a forced exit after 10, 20, 40 days |
| V9 | No partial | live exits without the +50% third |
| V10 | Partial at +25% | a third at +25% instead of +50% |
| V11 | Partial at +100% | a third at +100% instead of +50% |

Fill rules for all: daily-close stops sell at the **next bar's open** (taker); hard stops intraday with gaps filled at
the open; same-bar stop vs target resolved with hourly bars, else stop first; `base` costs, `high` as a check.

## Selection and confirmation
- **Choose on segments A+B** (entries up to 2026-03-31): rank variants by mean return per trade on the **controls**
  (generic liquid-alt entries) and, separately, on the signals.
- A variant replaces V0 only if, on A+B: it beats V0 on **both** signals and controls; the gain survives `high` costs;
  and the block-bootstrap 90% CI of (variant − V0) on the controls excludes 0. With 11 challengers, the CI level is
  Bonferroni-adjusted (90% → 99.1% two-sided per comparison); say this in the result.
- **Confirm on segment C** (the untouched holdout, `--unlock-holdout`): the chosen variant must still beat V0 on the
  controls. If not, V0 stays.
- Report every variant, including the losers, with: mean, median, without best 2, worst trade, average days held, and
  share of trades ended by each exit reason.

## Output
`research/results/2026-12-xx-H011-exits.md` + `variants.csv`. Any change to the live exits is a **proposal** for the owner and
the builder (D-015 review applies); the researcher doesn't edit `autopilot.py`.
