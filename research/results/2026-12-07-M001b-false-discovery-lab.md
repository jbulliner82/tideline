# M-001b false-discovery lab on segment B: screens FAILED (QUEUE 2d)

Research thread on the PC, 2026-12-07 (runs 03:25–04:30 UTC). Registration: `hypotheses/M-001b_false_discovery_lab.md`
(sha256 e5acf7d7…, commit 5b3e4e1). Raw outputs, the append-only `calibration_log.md` and the draft fix:
`results/2026-12-07-M001b/`. Labels: **verified** = computed from the files listed here; **reading** = my
interpretation.

## Answer
- **Two screens failed** (verified): N1-weekly rejects 0.082 at p <= 0.05 (screen <= 0.08) and N2-weekly 0.308.
  N4-weekly 0.057, N1-event 0.055 and N4-event 0.036 pass; N5 and N6 are refused as required; the N7 family rate is
  0.000.
- **Cause** (reading, with checks): the registered 3-month block bootstrap has only 5 blocks on segment B, so its p is
  too small, most of all in the tail where F1's Holm test decides first. N2 covers only 2–9 months of B, too short
  to test at all.
- **The family screen's pass means little on B** (verified): the equal-weight altcoin market fell 69.5% over B, so no
  long-only book passes the total-return conditions. Planted real edges of +2% per week don't pass either. Counting
  the Holm step alone, 26% of families of six meaningless strategies get a rejection.
- **Item 3 (H-001R) stays blocked.** A fix has to be registered before any segment-A run and checked once on seeds
  10,000–10,999. Draft: `M001b/proposed_fix_1.md` (recommended: keep 3-month blocks, refer the p to Student t with
  k - 1 df, no pass below 4 blocks). That decision is the owner's, after a ChatGPT review.

## What ran (verified)
- **Data:** segment B only, through `segments.SegmentData("B")`, which refuses A and C (tested). 633 pairs, 486 days
  (2024-12-01 → 2026-03-31); the first day with >= 15 eligible coins is 2025-03-01 (the B-only 90-day eligibility
  lag). 56 Mondays (2025-03-03 → 2026-03-23); B1 = 22 weeks, B2 = 34 weeks; median 47 eligible coins.
- **Engines:** H-012's weekly engine and H-001R's event engine (18,687 coin-day trades simulated, 18,669 filled,
  cached); H-001R's own breakout signal fires 294 times in B (used only by N4-event, outcomes swapped).
- **Sims:** 1,000 per null; N7 family 1,000 replicates, search 200; power 200 per level; R-14b check 200. Seeds per
  null as in the script (`SEED_BASE`); the calibration seeds 10,000–10,999 were **not** used.
- **Code:** commit 5b3e4e1 plus the uncommitted research code at run time; each batch's file hashes are in
  `code_runs.csv`. The code is committed with this result. Two changes after the start, both logged: N2's control
  rule (03:35 UTC; N2 and the family stage rerun, the search stage rerun at ~04:05), and the CSV helper and report
  (no effect on any number).
- **Registry:** row 16 of `EXPERIMENT_REGISTRY.md`, added at 03:35 UTC, after the first batches started at 03:25
  (the rule says before). Stated there.

## Screens
| Screen (registered) | Result, 95% Clopper–Pearson interval | Pass? |
|---|---|---|
| N1-weekly, p <= 0.05 rate <= 0.08 | 0.082 (0.066–0.101), 1,000 sims | **NO** |
| N2-weekly | 0.308 (0.272–0.346), 630 of 1,000 sims covered >= 8 weeks | **NO** |
| N4-weekly | 0.057 (0.043–0.073) | yes |
| N1-event | 0.055 (0.042–0.071) | yes |
| N4-event | 0.036 (0.025–0.049) | yes |
| N7 family rate (any arm passes Holm and every condition) <= 0.08 | 0.000 (0.000–0.004), 1,000 replicates | yes, but see below |
| N5 planted leak refused | refused (next week's return, 336 values stamped too early) | yes |
| N6 wrong availability refused | both refused (30-day volume from later bars; a registry field written 14 days late); H-012's real 21-day return accepted | yes |

## Nulls in detail
| Null | p <= 0.05 | p <= 0.0083 (Holm's first step) | 1-month block (registered sensitivity) at 0.05 / 0.0083 | p histogram, 10 bins from 0 to 1 |
|---|---|---|---|---|
| N1-weekly | 0.082 | 0.025 | 0.057 / 0.012 | 129 82 113 85 91 74 103 72 96 155 |
| N2-weekly (630 covered) | 0.308 | 0.257 | 0.271 / 0.097 | 278 102 38 63 9 13 22 25 15 65 |
| N4-weekly | 0.057 | 0.027 | 0.042 / 0.009 | 95 78 73 76 100 69 92 99 105 213 |
| N1-event | 0.055 | 0.021 | 0.049 / 0.013 | 88 78 77 79 97 107 92 75 111 196 |
| N4-event | 0.036 | 0.010 | 0.027 / 0.005 | 75 100 95 117 104 86 105 99 90 129 |

No null sim passed every condition (0 of 1,000 each).

**The bootstrap (reading, checked):** k = ceil(13 months / 3) = 5 blocks. A percentile p from 5 blocks behaves like a
normal test where a t with 4 df applies (P(t4 > 1.645) = 0.088, against N1-weekly's 0.082), and the gap widens in the
tail: every null rejects two to three times too often at 0.0083. N1-weekly's p histogram is heavy at both ends, as a
too-narrow interval gives. With one block (<= 3 months) p is exactly 0 or 1. Diagnostics on sims already run
(`diag_tcorr_*.csv`, 200 sims each, every row reproduces the batch p): a Student t correction on the same 3-month
blocks gives 0.030 (N1-weekly) and 0.020 (N4-weekly) at 0.05, and 0.000 at 0.0083: it over-corrects on B, in the
safe direction.

**N2 (reading):** the registered 180–540-day shift without wrap-around leaves 2–9 covered months. Attempt 1 drew
controls from coins that had no shifted value (younger coins), rejecting 0.435; the registration's wording ("dates
where the shifted value doesn't exist are not eligible") means a coin without a value can't be a control either, so
attempt 2 enforced that and reran the same seeds. It still rejects 0.308; 0.18 on samples of >= 26 weeks, mean excess
+0.6% a week. Validity check: mean Spearman of the shifted score with the coin's own score at the decision 0.067
(small, positive). True listing age doesn't explain it (`diag_n2_age.csv`). Either a 21-day return from 6–18 months
earlier still carries information about B's cross-section (then N2 isn't a meaningless signal here), or the matching
leaves a gap not yet found. B alone can't separate the two, and with <= 3 blocks no inference is reliable.

## N7: does the whole workflow promote nonsense?
- **Family stage (1,000 replicates of 6 arms; N2 arms with no coverage replaced by N1, 374 times):** any arm passes
  Holm and every condition 0.000; **any Holm rejection 0.260 (0.233–0.288)**; any raw p <= 0.05 0.424. Holm is meant to keep
  the rejection rate at or below 0.05. Each family has five N1 arms and one N2 slot: N1 arms were rejected 2.4% of
  the time (5,000 arms) and covered N2 arms 25.7% (626). Five N1 arms alone give about 1 - 0.976^5 = 11%, still twice
  the intended rate; the per-test tail above is the cause.
- **Search-then-confirm (200 replicates, best of 50 on B1, tested on B2):** passes on B2 at 0.05 or 0.0083: 0.000
  (0.000–0.018); **B2 p <= 0.05 alone 0.130 (0.087–0.185), p <= 0.0083 alone 0.055**. B1 (5 months, 2 blocks) gave
  p = 0 to every winner, so the pick fell to the largest estimate. No N2 candidate ever had 8 covered weeks in B1,
  so all 50 candidates were N1 in every replicate. B2 is 8 months (3 blocks), and its excess rejection is the
  few-blocks problem again; B1 and B2 don't overlap and the scores are independent, so selection can't leak.
  The first run (started before the N2 control change) is kept in `attempt1/`; the rerun matched it exactly.
- **Why the full decision passes nothing on B (verified):** the liquid-alt benchmark (equal weight, rebalanced weekly,
  costs charged) returned -69.5% from 2025-03-03 to 2026-03-23. Every weekly book, null or planted, ended below zero
  (condition c2 false in every sim), so "passes every condition" is 0 everywhere, including real planted edges (next
  section). The family screen therefore can't fail on B, whatever the statistics do.

## Power (planted effects, 3-month p)
| Engine | Planted mean | p <= 0.0083 | p <= 0.05 | Passes every condition |
|---|---|---|---|---|
| weekly | +0.5% a week | 0.125 (0.083–0.179) | 0.300 | 0.000 |
| weekly | +1% a week | 0.350 (0.284–0.420) | 0.515 | 0.000 |
| weekly | +2% a week | 0.730 (0.663–0.790) | 0.880 | 0.000 |
| event | +2% per event | 0.315 (0.251–0.384) | 0.480 | 0.000 |
| event | +5% per event | 0.935 (0.891–0.965) | 0.970 | 0.000 |
sigma = 8.87% (median weekly idiosyncratic volatility, 68 coins); 200 sims per row. **These detection rates use the
same too-small p, so they overstate power**; they need rerunning under the registered fix. The weekly books fail the
total-return conditions in every sim even at +2% a week; the event books fail "mean raw return > 0" and "positive in
enough years" in every sim even at +5% per event (B's falling market).

## Adversarial probes (excluded from the rate, as registered)
| Probe | p | weekly excess | corr with age / band / largest sector |
|---|---|---|---|
| ticker alphabetical rank | 0.232 | +0.50% | -0.11 / 0.06 / -0.13 (Governance) |
| ticker length | 0.858 | -0.58% | -0.32 / -0.06 / -0.22 (Smart Contract Platform) |
| listing weekday (first Kraken bar) | 0.869 | -0.54% | 0.07 / 0.06 / 0.16 (Governance) |
| first byte of sha256(ticker) | 0.256 | +0.30% | -0.12 / -0.04 / 0.11 (AI) |
None passes. Ticker length tracks age (-0.32), as the registration warned.

## R-14b known-answer check (random signals, 2-month blocks)
- Same-sector controls: p <= 0.05 in 0.040 (0.017–0.077), mean excess -0.8%. Fine.
- Sector-unaware (signal coins with no sector label): 0.015 (0.003–0.043), -2.0%. Fine.
- **Cross-sector: 0.385 (0.317–0.456), mean excess +1.7%. Fails.** Diagnostic (`diag_r14b_cross.csv`, 50 seeds): about
  half of the cross-sector pool is coins with **no sector label**, which returned -10.8% per event against -8.2% for
  labelled coins. Against labelled cross-sector controls only, the excess is +0.2% and p <= 0.05 in 5 of 50. R-14b's
  pool definition ("eligible coins outside that sector") needs a clarification: cross-sector controls should be
  labelled coins in another sector. This is a spec question for R-14b, not an M-001b screen.

## Limitations
- Segment B is 13 usable months, all in a falling altcoin market. It can show that a p is too small; it can't show
  that a corrected p is right for a real book whose excess depends on the market regime, and it can't exercise the
  absolute-return pass conditions at all.
- The sector map uses today's CoinGecko labels (H-019 Step 0), so sector groupings carry survivorship bias.
- Diagnostics reuse seeds already run (allowed for method work); none is counted, and none touched the calibration
  seeds.
- Power wasn't computed with the 1-month block.

## What happens next (proposed; nothing here is registered)
1. The owner decides on the fix after a ChatGPT review of `proposed_fix_1.md` (options A, B, C; B recommended). The fix is
   registered as a new file before any segment-A run.
2. One run on seeds 10,000–10,999 with the fix: N1/N4 weekly and event, N7 family and search, power. N2 reported as
   not testable on B (dropping it from the screen list on B needs the owner's OK). The result is final either way.
3. R-14b's cross-sector pool clarified before R-14b grades anything.
4. Only then does item 3 (H-001R) start, on segment A.

## Files (`results/2026-12-07-M001b/`)
| File | What | Rows | sha256 (first 16) |
|---|---|---|---|
| `calibration_log.md` | append-only log of failed and replaced attempts |  | 12391c38e490f915 |
| `code_runs.csv` | code file hashes per batch | 24 | e899176472785300 |
| `diag_n2_age.csv` | diagnostic: N2 attempt-2 listing age | 40 | 07ff5dd886e98882 |
| `diag_n2_controls.csv` | diagnostic: N2 attempt-1 control ages | 60 | df329c173c061b26 |
| `diag_r14b_cross.csv` | diagnostic: R-14b cross-sector pool | 50 | 493fa77b8439ed15 |
| `diag_tcorr_N1-weekly.csv` | diagnostic: t-corrected p | 200 | 526cc6b69634cce7 |
| `diag_tcorr_N2-weekly.csv` | diagnostic: t-corrected p | 210 | 1036cd4cfbd3fdd2 |
| `diag_tcorr_N4-weekly.csv` | diagnostic: t-corrected p | 200 | 8d6c4f8ffd905c2d |
| `guards.json` | N5/N6 refusals |  | b79871b3b27cf1c2 |
| `n7.csv` | N7 family and search rows (merged; the registration's name) | 1200 | 8562f56fa956857e |
| `n7_family.csv` | family replicates 0-349 | 350 | c3c19371c30c73df |
| `n7_family_p350.csv` | family 350-699 | 350 | c3bc73e3c05fb1e1 |
| `n7_family_p700.csv` | family 700-999 | 300 | 407033d01e7bbb4d |
| `n7_search.csv` | search replicates 0-69 | 70 | dbb397f97aa59391 |
| `n7_search_p135.csv` | search 135-199 | 65 | 3785a9bac48b9721 |
| `n7_search_p70.csv` | search 70-134 | 65 | d1c8731131910683 |
| `nulls.csv` | every null sim (merged; the registration's name) | 5000 | 19010db68b7dc201 |
| `nulls_N1-event.csv` | N1 event sims | 1000 | db97ab3b68cfff9d |
| `nulls_N1-weekly.csv` | N1 weekly sims | 1000 | a4a5c38748d08931 |
| `nulls_N2-weekly.csv` | N2 weekly sims (attempt 2) | 1000 | 682262d10f4f7611 |
| `nulls_N4-event.csv` | N4 event sims | 1000 | 586f10c47d2b3bd9 |
| `nulls_N4-weekly.csv` | N4 weekly sims | 1000 | 19468f52d3202cf6 |
| `power.csv` | planted effects (relabelled) | 1000 | a7710dacc93a6066 |
| `power_as_written.csv` | planted effects as first written (event rows under weekly names) | 1000 | 7ea3fd9b39a39377 |
| `probes.csv` | adversarial probes | 4 | 5d71acb5d5317059 |
| `proposed_fix_1.md` | draft fix (not registered) |  | 27e9753e8d8c17f2 |
| `r14b.csv` | R-14b known-answer check | 200 | 6643c0b981a95866 |
| `run_setup.json` | panel, trades cached, signals, sigma |  | c7299004546bad20 |
| `screens.json` | screen results |  | 6feda1afa5356dea |
| `summary_tables.md` | tables written by `m001b_false_discovery.py report` |  | d4aaddf644768e06 |
| `attempt1/n7_family.csv` | first run, kept (n7_family.csv) | 97 | 4fd71cad7d06d5bc |
| `attempt1/n7_family_p350.csv` | first run, kept (n7_family_p350.csv) | 42 | f160ad5e56ca3f8c |
| `attempt1/n7_family_p700.csv` | first run, kept (n7_family_p700.csv) | 39 | b9490e256d5904de |
| `attempt1/n7_search.csv` | first run, kept (n7_search.csv) | 70 | dbb397f97aa59391 |
| `attempt1/n7_search_p135.csv` | first run, kept (n7_search_p135.csv) | 65 | 3785a9bac48b9721 |
| `attempt1/n7_search_p70.csv` | first run, kept (n7_search_p70.csv) | 65 | d1c8731131910683 |
| `attempt1/nulls_N2-weekly.csv` | first run, kept (nulls_N2-weekly.csv) | 1000 | 6719f7301bf97e58 |

The rerun search files are byte-identical to the first run's (same hashes). Large intermediate files stay out of
git under `data/research/` (the trade cache `m001b_cache/trades_B.pkl` and the batch logs).

## Correction (appended 2026-12-07 ~04:45 UTC; the text above is left as written)
- **"Registered 3-month block" is wrong.** No registration states a block length: H-012-021_COMMON and H-001R say
  "circular block bootstrap over calendar months" without one, and R-14b says 1 month for horizons up to 30 days, 2
  months for longer. The 3 months used here is `lib/stats.py`'s default (`block=3`), in use since R-01. Likewise the
  "registered 1-month sensitivity" is this script's own choice (`SENS_BLOCK`), matching R-14b's 1-month rule, not a
  registered sensitivity. The numbers are unaffected.
- **Fix status:** the Research Lab's draft `M-001b_FIX-1_REGISTRATION_DRAFT.md` (option B with five changes, backed by
  ChatGPT) supersedes `M001b/proposed_fix_1.md`. It states the 3-month block as new, adds a Holm-step family screen,
  and an N2 follow-up as an H-012 secondary. Not registered yet; item 3 and every segment-A run stay on hold.
- **2e:** the Research Lab counts it as passed, with step 3 recorded as a data-quality finding.
