# R-14b spec: matched-control engine for research and shadow grading (supersedes R-14)

Status: SPEC rev 2, Research Lab, 2026-12-06. Supersedes `R-14_matched_controls_C5.md` (never built). Changes from
ChatGPT's review (file 17, §7.2) are listed at the end. One engine for `research/lib/controls.py` and, through a
reviewed builder change, for the shadow grader (C-5, K-3).

## Two control groups, two questions
| Group | Pool | What the excess measures |
|---|---|---|
| **Same-sector** | Eligible coins in the signal coin's sector | Picking the right coin beyond a shared catalyst |
| **Cross-sector** | Eligible coins outside that sector | Picking the right sector or narrative |
Both are reported for every signal. With no sector map (or a coin without a sector), only a **sector-unaware** group
exists, labelled as such. The sector map comes from H-019 Step 0 (today's labels; that bias is stated).
Already registered tests (H-001R, H-012..H-021) keep the control definition written in their own files as their
primary; the R-14b groups are reported beside it and never replace it.

## Matching, in priority order
| Dimension | How | If the pool is too small |
|---|---|---|
| Decision time | Controls use the signal's decision timestamp and only information available then | never relaxed |
| Historical eligibility | Point-in-time universe at that time | never relaxed |
| Liquidity | Same band L1/L2/L3 of median 30-day dollar volume. **Dollar volume is a liquidity proxy, not market cap.** Market cap is not matched: no point-in-time source exists; stated as a limitation | relaxed second |
| Volatility | Same tercile of 30-day realized volatility that day | relaxed first |
| Capital and holding | Same dollar amount, exit engine and costs | never relaxed |
Exclusions: the signal coin; coins signalling for the same book at that time.

## Execution, applied to each arm independently
- Selection never uses anything about the signal's realized fill or outcome.
- Signal and controls each go through the same executable entry rule (next open, chase cap, maker/taker fallback as
  specified for the book). A signal that wouldn't have filled is a **missed fill** and stays in the record; a control
  that wouldn't have filled is too. Missed-fill rates are reported for both arms.

## Sampling
- Research: 200 draws per signal; shadow grader 50. Within one signal, drawn **without replacement** while the pool
  holds at least as many coins as draws, otherwise **with replacement**; which one applied is recorded.
- Seed = first 8 bytes of sha256(`book|signal_id|group|draw_index`).
- **Inference treats the control mean as one estimate per signal**, not 200 observations. The pool size (the real
  diversity of the controls) is reported per signal.
- **Thin pools are kept:** a signal with fewer than 5 pool coins after relaxing is flagged `thin_control`, stays in
  every table, and coverage (share of signals thin) is reported. Nothing is dropped.

## Benchmarks beside the controls
Cash; BTC; the eligible universe dollar-volume weighted and equal weighted; one simple alternative per book.

## Dependence (fixed before any confirmatory result)
- **Block bootstrap by calendar blocks at least as long as the holding horizon:** 1 month for horizons up to 30 days;
  2 months for longer ones. For event studies the block is assigned by entry date.
- Effective sample reported beside N: the number of non-overlapping horizon-length windows that contain at least one
  signal, and the number of signals sharing each market move (signals whose holding windows overlap by more than half).
- Counting independent evidence instead of raw trades in the promotion test is a proposal; changing
  `docs/POLICIES.md` needs the owner's approval.

## Tests
Look-ahead (pool on day t unchanged by later data); reproducible draws; relaxation order and flags; thin-pool rows kept;
known-answer check with random signals (run in M-001b); missed fills counted in both arms.

## Changes from R-14 (ChatGPT file 17 §7.2)
Sector exclusion replaced by two groups; dollar volume labelled a liquidity proxy only; no conditioning on the
signal's fill; independent execution per arm with missed fills reported; thin pools kept with coverage; sampling with
or without replacement documented and the control mean treated as one estimate; 3-day clustering replaced by
horizon-length blocks and an effective-sample count.
