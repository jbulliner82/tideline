# M-001b: False-discovery lab (methods pre-registration; supersedes M-001)

Registered: 2026-12-06, Research Lab. Supersedes `M-001_false_discovery_lab.md` (written ~17:00 UTC the same day,
never run; no data of any kind has been analysed for it). Changes from ChatGPT's review (file 17, §7.3) are listed at
the end. CT-5. It measures how often the exact pipeline that will judge H-001R and H-012..H-021 calls meaningless
signals a success, how often the whole workflow would promote one, and how large an edge it can see.

## Gate and data
- Runs after the R-01 core and **before any confirmatory run on segment A** (QUEUE item 3 and later wait for it).
- Uses **segment B only** (2024-12-01 → 2026-03-31), split for N7 into B1 (to 2025-07-31) and B2 (from 2025-08-01).
- **Holdout integrity:** M-001b runs through a data loader that raises on any date outside segment B. Segments A and C
  are never read during method development.

## Nulls (through the same code paths as the real tests: weekly portfolio engine and event engine)
| Null | What | Validity check (must hold, reported) |
|---|---|---|
| N1 random scores | i.i.d. uniform score per coin per week; random event days per coin | trivially uninformative |
| N2 shifted real feature | H-012's 21-day return moved in time by a random 180–540 days **without wrap-around**; dates where the shifted value doesn't exist are not eligible for that null, coverage reported | correlation of shifted score with the coin's own unshifted score ≈ 0 at the decision date |
| N4 shuffled outcomes | each event keeps its date; its coin is replaced by a random coin eligible that day, same band and same BTC regime | regime, eligibility and date clustering preserved by construction |
| N5 planted leak | a score built from next week's return | the look-ahead guard must refuse it |
| **N6 wrong availability** | a feature with valid-looking timestamps whose values come from data that arrived later (e.g. 30-day dollar volume using bars dated after the stamp; a registry field dated before it was written) | the provenance check (every input's `available_at` ≤ decision time) must refuse it. Requires R-01's data layer to carry `available_at` per record |
| **N7 family-wide search** | see below | — |
**Adversarial probes (not nulls):** ticker alphabetical rank, name length, listing day of week, first byte of
sha256(name). They may track age, sector or market conditions, so they are reported with their correlation to coin
age, band and sector, and are **excluded** from the false-positive rate.

## N7: does the whole workflow promote nonsense?
- **Family stage:** 1,000 replicates; each draws a family of 6 meaningless strategies (from N1/N2 generators) and runs
  the full F1 decision (Holm at α = 0.05 plus every pass condition). Family-wise false-discovery rate = share of
  replicates where at least one strategy passes.
- **Search-then-confirm stage:** 200 replicates; each generates 50 meaningless candidates, picks the best on B1 (as
  a researcher would), then tests only that one on B2 with the registered pass rules. Rate = share that pass on B2.

## Measures and acceptance
- Per-test false-positive rate for N1, N2, N4 at nominal one-sided 0.05, and the share passing all pass conditions,
  each with a **Clopper–Pearson 95% interval**. p-value histograms.
- Screening criteria (fixed now): per-test rate ≤ 0.08 for N1, N2, N4; family rate (N7 family stage) ≤ 0.08;
  N5 and N6 refused. **Meeting them is a screen, not proof that the true false-positive rate is below 8%.**
- Simulations: 1,000 per null where compute allows, at least 200 (the count used is reported).
- **Calibration-check seed set:** seeds 10,000–10,999, fixed now, used only once after any fix and never for tuning.
- If a screen fails: the fix (block length, clustering, fills, guard) is registered as a new file before any segment-A
  run, then checked once on the calibration-check seeds. **Every failed attempt is kept** in an append-only
  `calibration_log.md`.

## Power (positive controls; reported, never used to change a registered test)
Realistic planted effects: each planted "signal" gets an extra return drawn from Normal(μ, σ) with σ equal to the
median weekly idiosyncratic volatility of eligible coins, added **before** costs, with the same fills, chase cap and
costs. μ = +0.5%, +1%, +2% per week (weekly engine); +2%, +5% per event (event engine). Report detection rates at the
F1 Holm thresholds, so a "fail" can be read as "no edge" or "too small to see".

## Output
`research/results/2026-12-xx-M001b-false-discovery-lab.md` + `nulls.csv`, `n7.csv`, `power.csv`,
`calibration_log.md`, seeds and code commit.

## Changes from M-001 (ChatGPT file 17 §7.3)
Validity check per null; N2 without wrap-around; N4 matched on band and regime; nonsense features reclassified as
probes outside the rate; N6 and N7 added; confidence intervals; criterion called a screen; more simulations;
calibration-check seed set; append-only log of failed attempts; realistic planted effects; loader that cannot read A
or C.
