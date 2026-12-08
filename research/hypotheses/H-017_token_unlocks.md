# H-017: Do coins lag around large token unlocks? (pre-registration, secondary)

Registered: 2026-12-06, Research Lab. Shared rules: `H-012-021_COMMON.md` (family F2: a filter, never a book).
Idea 5 of the 10 new ideas. If an earlier unlock hypothesis (H-003) was ever **run** on segment A, the data-use check
in COMMON records it and this test is reported as exploratory.

## Why
The live momentum and theme rules already skip coins within 3 days of an unlock, and K-11 says the calendar is
hand-entered. Nothing has tested whether unlocks actually hurt prices on Kraken.

## Step 0: unlock history (outcome-blind; may run before H-001R)
- Events: scheduled unlocks of **≥ 1% of circulating supply** for coins ever eligible in segment A, with date,
  amount, % of circulating supply at the time, cliff or linear, and the source.
- Sources, in order: (a) each project's own published vesting schedule, taken from a copy dated **before** the
  unlock (project docs, or Internet Archive snapshots); (b) Tokenomist. Its pricing page (checked 2026-12-06) shows
  a paid personal plan with "all historical" unlock events,
  and point-in-time vesting data only on API plans priced above the project's research-data budget.
  **Buying anything is the owner's decision.** Start with (a).
- Events whose schedule can't be shown to have been public before the unlock are excluded and counted.
- Fewer than 30 events from at least 10 coins → the test is dropped (logged, outcome-blind).

## Test (segment A)
- Window: from the open 7 days before the unlock date to the close 14 days after.
- Excess = coin return − mean of 200 matched controls (same day, band, 30-day volatility tercile, no unlock of their
  own within ±14 days). Raw returns, no costs (this is an avoid filter, not a trade).
- Primary statistic: mean excess per event. One-sided (excess < 0). Holm in F2.
- Reported, never selected: windows −3…+3 days (the live guard), −14…−1, 0…+30; by size (1–3%, 3–10%, > 10%);
  cliff vs linear; by BTC regime.

## What the answer means
Pass: the unlock guard has support; it should cover all coins, which needs a maintained unlock source (a cost
decision for the owner). Fail: the guard is cheap insurance with no measured benefit; keeping it is the owner's call.

## Reproduce
`python research/h017_unlocks.py` → `research/results/2026-12-xx-H017-unlocks.md` + `unlock_events.csv`.
