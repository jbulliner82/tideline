# H-015: Do breakouts with a burst of news attention do better? (pre-registration, secondary)

Registered: 2026-12-06, Research Lab. Shared rules: `H-012-021_COMMON.md` (family F2, secondary: can support a
shadow filter, never promote a book).

## Why
The owner asked whether momentum plus news would work. Our own headline history (RSS theme heat) only starts in Dec 2026,
so the theme book can only be judged forward. A historical proxy exists: GDELT's DOC 2.0 API timeline modes cover
1 Jan 2017 onward (GDELT blog, May 2018), which overlaps segment A.
- Chan (Journal of Financial Economics 2003), stocks: moves that come with news headlines tend to keep going; moves
  without news tend to reverse.
- Liu & Tsyvinski (NBER w24877): for Bitcoin, one standard deviation more Google searches this week is followed by
  1.84% higher return next week.
- Guidolin & Ionta (2026), 40 coins 2018–2025: Google-search sentiment had an average out-of-sample R² of 2.79%,
  not significant on average. Expect a small effect at best.

## Step 0: the attention data (outcome-blind; may run before H-001R)
1. **Query list first.** For every coin that is ever eligible in segment A, one GDELT query from its **name only**:
   the project's full name in quotes plus the ticker only when the ticker is not an English word (e.g. `"Algorand"`,
   not `ALGO`; `"Near Protocol"`, not `NEAR`). Written without looking at any price or any H-001R event. Coins whose
   name is a common word with no usable full name are listed and excluded. Freeze the list (`gdelt_queries.csv`)
   and record its sha256 in the run log before fetching.
2. Fetch the daily timeline for each query, 2017-01-01 → 2024-11-30, both `TimelineVol` (share of all monitored
   coverage; primary, because GDELT's source list grows) and `TimelineVolRaw` (counts). Check the mode names in
   GDELT's API docs first and record what was used. Save raw responses + sha256 to
   `data/research/gdelt/` with fetch times; failed fetches go to `gdelt_failures.csv` (no silent skips).
3. Point-in-time caveat to state: GDELT dates an article by when it saw it; whether its archive was ever back-filled
   is unknown (HYPOTHESIS, not checked).

## The split (fixed)
- attention ratio = mean daily `TimelineVol` over the 7 days ending at the signal close ÷ median daily `TimelineVol`
  over days −97 … −8. If that median is 0, use `TimelineVolRaw` with +1 added to both sides.
- **News-confirmed** = ratio ≥ 2.0. **Unconfirmed** = ratio < 2.0. Coins excluded in Step 0 are left out.

## Test (segment A, H-001R's events, `base` costs)
- Primary statistic: mean excess (event return − mean of its 200 matched controls) of confirmed events minus that of
  unconfirmed events. One-sided (confirmed > unconfirmed), block bootstrap by month. Holm in family F2.
- Also reported: mean net return of confirmed events; the same split applied to H-012's weekly entries (descriptive).
- Fewer than 30 confirmed events in A → descriptive only, no verdict.

## What a pass would mean
A news-confirmation filter is worth adding **in shadow** to the breakout and theme books, and the forward theme
record should be graded the same way. Nothing goes live from this test.

## Reproduce
`python research/h015_news_attention.py` → `research/results/2026-12-xx-H015-news-attention.md` +
`gdelt_queries.csv`, `attention_by_event.csv`.
