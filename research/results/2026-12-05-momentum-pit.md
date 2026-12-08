# Result: momentum breakouts, point-in-time (Dec 5, 2026)

**Hypothesis (H-001):** buying a coin the day after it closes at a new 20-day high on ≥ 2.5× normal dollar volume,
above its 50-day average, then exiting with the trailing rules in `docs/POLICIES.md`, beats random entries after costs.

**Data:** Kraken daily OHLC (REST, last ~720 days, Dec 2024–Dec 2026) for currently listed USD pairs (survivorship
bias remains: delisted coins are missing). Costs: 1.5% round trip. Entry at the next day's open.

**Universe rule:** a coin counts on a day only if its median dollar volume over the **previous** 30 days was ≥ $400k
(known at the time). The first version of this test instead kept coins whose volume over the **last** 180 days of the
whole period was ≥ $1.5M or $400k: hindsight that favoured coins that later became big.

| Version | Trades | Avg per trade | Without best 2 | Median | Winners |
|---|---|---|---|---|---|
| Hindsight universe (first version, invalid) | 712 | +5.6% | +4.2% (2025) / +0.3% (2026) | about −9% | about 37% |
| **Point-in-time, 2025** | 250 | **−3.8%** | −4.6% | −12.2% | 33% |
| **Point-in-time, 2026** | 340 | **−6.1%** | −6.7% | −12.9% | 28% |
| **Point-in-time, all** | 590 | **−5.2%** | −5.5% | −12.6% | 30% |
| Random liquid coin-days, same exits | 590 | −5.4% | −6.2% | −11.7% | 24% |

**Conclusion:** no edge. Breakouts did about as well as random days; both lost money after costs over this period.
Momentum stays in shadow (D-012). Reproduce: `python research/pit_backtest_momentum.py` (needs the OHLC files).

**Also checked:** breakouts during parabolic moves (≥ 2.5× the 30-day low on ≥ 10× volume): 25 signals looked
strong (+82% average) but they were 8 independent events, mostly the AKE (Jul 2026) and ZEC (Oct 2025) runs. The
first signal per coin averaged +23.7% with −6.1% without the best two: a coin flip with a fat tail. Not a rule (D-017).
