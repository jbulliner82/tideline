# Segment C boundary for forward recording (F-001b Track 1)

**Status: adopted by Research Lab, ChatGPT review pending (file 74).** Committed on the PC as
`research/hypotheses/SEGMENT_C_forward_boundary.md`, unchanged apart from this status line, in the same commit as
Track 1's first run. Amends the segment table in `H-001R_momentum_redo.md` and COMMON ("C, holdout: 2026-04-01 →
dataset end; anything REST adds past the archive end also belongs to C") for forward data only. Segments A and B are
unchanged.

## Why
F-001b Track 1 (registered 2026-12-06) runs the registered rules forward every day "after the 00:00 UTC close". Those
rules need trailing windows (BTC's 200-day average for H-014, 90 days of history for eligibility, 21 days for H-012)
whose dates fall inside segment C, and its outcomes are new bars that, read literally, "belong to C". Without a
boundary, forward recording would keep adding to the holdout data it isn't allowed to analyse.

## The rule
1. **Segment C (holdout) = 2026-04-01 → the day before Track 1's first information cutoff**, recorded in the first
   run's output and in git. Data dated from that cutoff on is **forward data** under F-001b: it is never counted as
   segment-C evidence, and C's registered uses (for example H-001R's sign check after A passes) never include it.
2. Track 1 reads only the trailing window each registered rule needs at each decision time, from public Kraken bars in
   the research datasets, and writes only the items F-001b registers (scores, ranks, flags, virtual portfolios, their
   7- and 30-day grades). No decision dated before the first cutoff is produced; no table, chart or summary of
   returns inside C's dates is made. C stays closed to analysis until its registered opening.
3. A missed day may be computed later from data up to that day's cutoff and is marked late with its compute time
   (deterministic rules; the timestamp guard applies). Track 2 forecasts keep F-001b's own rule (late = not scored).
4. R-14b control grades in Track 1 wait for R-14b clarification 1 and its check; until then the portfolios, prices and
   benchmarks are stored so the grades can be computed later from stored data, marked as such.
5. Seeing current prices is not analysis of C (the market is watched daily anyway). What C protects against is testing
   or tuning a rule on past C data, and that stays forbidden.
