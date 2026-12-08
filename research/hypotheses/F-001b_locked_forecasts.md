# F-001b: Locked prospective forecasts (protocol pre-registration; supersedes F-001)

Registered: 2026-12-06, Research Lab. Supersedes `F-001_locked_forecasts.md` (written ~17:00 UTC the same day; no
forecast made). Fixes the timing problem ChatGPT found (file 17, §7.4): F-001 let a forecast be made up to 6 hours
into the week it was predicting. Forecasts are research records. **They never place, size or approve an order.**

## Track 1: the registered rules, run forward (deterministic)
Daily after the 00:00 UTC close: H-012/H-013 scores and ranks, the live breakout flag (H-001R rule), BTC vs its 200-day
average (H-014), and attention ratios once their data exists. Weekly virtual portfolios exactly as their files say,
graded at 7 and 30 days against R-14b controls and benchmarks, at `base` and `tier3` costs. Starts when R-01 exists.
These portfolios are also the first challengers in CT-10.

## Track 2: weekly forecasts by Claude and ChatGPT (CT-9)
### Four times, every Monday (UTC)
| Time | Meaning |
|---|---|
| **00:00** information cutoff | The data packet holds nothing later than Sunday's daily close |
| **00:30** question lock | Question file, the locked eligible list (`research/lib` `universe.eligible()` on public Kraken bars to Sunday's close, never the trader's own snapshot), the data packet and the baseline forecasts are written and hashed |
| **06:00** forecast deadline | Both forecasts committed (hash recorded) |
| **06:00** outcome start | Every outcome is measured from 06:00 Monday to 06:00 the next Monday |
Because outcomes start at the deadline, nothing a forecaster sees between cutoff and deadline falls inside the
predicted period.
**Provenance (rev 2.1, Dec 6 ~19:50 UTC, T-001):** the packet, the eligible list, prices and outcomes come only from
public sources and the research datasets. No shadow, paper, ledger or other trader record from `data\` is used.

### Prices and index (fixed)
Each coin's price at a time = the close of Kraken's hourly bar ending at that time (USD pair). The equal-weight index =
mean of the simple returns of the coins locked in the question file; a coin that stops trading during the week uses
its last traded price and is flagged.

### Questions
Q1 P(BTC's price next Monday 06:00 > this Monday 06:00). Q2 P(the locked equal-weight eligible-alt index beats BTC
over the week). Q3 for 10 coins drawn at question lock from that day's eligible list (seed = ISO year and week):
P(coin's weekly return > the median weekly return of all coins in the locked eligible list). Q4 for the same 10: 10th, 50th and 90th percentiles of the
weekly return; **they must satisfy q10 ≤ q50 ≤ q90** (the validator rejects others; an invalid item still invalid at
the deadline counts as invalid, reported separately). Any item may be answered "abstain".

### Baselines (frozen at question lock, same cutoff)
0.5; the base rate from the previous 52 weeks; for Q3, the H-012 rank turned into a probability (rank / N); for Q4, a
**volatility model**: zero-mean normal log-return with σ = 30-day realized daily volatility × √7.

### Forecasters and locking
Claude (an owner-started PC session, or the analyst once workers run again) and ChatGPT (the coordinator passes it the
question file and packet, never Claude's answers). Each answer file's sha256 goes into git (`research/forecasts/`),
OpenTimestamps if available, and the project files (`research/forecast_hashes.md`). Late = not scored.

### Scoring (fixed)
- Binary: Brier and log score (p clipped to [0.02, 0.98]). Quantiles: pinball loss.
- Abstentions are scored apart: binary abstention rate and the score "as if 0.5"; quantile abstention rate and the
  loss "as if the volatility baseline".
- **Paired comparisons** between forecasters and against each baseline on the items both answered; the **week** is the
  unit of inference (bootstrap over weeks), and results are also shown by market regime.
- Calibration table once a forecaster has ≥ 100 answered binary items.
- Disagreement ≥ 0.2: who was closer; does the gap predict the error.
- **26 weeks is an initial evaluation.** About 300 binary items are not 300 independent outcomes; the effective sample
  is close to the number of weeks. A result here never qualifies a strategy for promotion by itself.

### Also recorded each Monday (CT-4, CT-7)
Known events in the coming 2 weeks (date, source, assets, what is expected, what would surprise) and, for each plan
satellite, what must stay true for the holding to make sense (falsification criteria). Recorded only; tested later.

## Changes from F-001 (ChatGPT file 17 §7.4)
Four explicit times with the outcome starting at the deadline; exact price and index method; frozen baselines plus a
volatility baseline for quantiles; ordered quantiles enforced; abstentions scored apart; paired comparisons by week;
26 weeks called an initial evaluation; event calendar and falsification criteria recorded weekly.
