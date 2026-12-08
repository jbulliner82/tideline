# H-009 in-sample: after BTC falls 30% from its 90-day high (run 2026-12-06)

## Answer first (in-sample: 8 BTC episodes, Jan 2018 - Dec 2023; written before the holdout was opened)
- **Q1: buying the day after a -30% drop did not beat buying on a nearby ordinary day. Not shown for any asset.**
  BTC: a lump buy after -30% averaged +20% at 180 days, but it beat the calm-day controls in only 3 of 8 episodes
  (median excess -25.8%, permutation share 0.68). ETH, SOL and the altcoin basket read the same way.
- **Q2: buying in thirds (at -30%, -40%, -50%) mostly cut the pain, not the return.** BTC: staged and lump ended
  about level (medians +10.6% vs +11.4%), but staged had the shallower drawdown in 7 of 8 episodes (median -26% vs -36%).
  ETH and the basket: staged beat lump on both. Waiting for a 20-day high showed no return difference vs a lump buy.
- **Q3: after -30%, BTC went on to -40% in 7 of 8 episodes and to -50% in 7 of 8** within 180 days (Wilson 90%:
  59-97%). The exception was Nov 2022, where the trigger close was already the bottom.
- **How much to trust it:** 8 episodes (3 for SOL, 4 for the basket); every one later recovered, which is the
  sample, not a law. Descriptive evidence for the owner's decision, **not a trading rule**; it cannot promote anything.
- Change after the first run (before any write-up): the trigger scan now runs over all of BTC's history, so the crash
  already under way on Jan 1, 2018 no longer counts as a new episode (9 → 8 episodes). Noted in the script's docstring.

Descriptive evidence for an investment decision, **not a trading rule** (spec). Costs: base scenario (BTC/ETH 0.05%, SOL 0.10%, basket by band, + 0.80% taker each way). Uninvested cash earns 0%.

**Episodes (in-sample, T0 before 2024): 8**, of which 0 open/censored (excluded from every aggregate).

| T0 | H0 (90-day closing high) | T0 close | -40% hit (day) | -50% hit (day) | Wait entry (day) | Wait price vs day 0 (BTC) | Further fall to bottom | Days to bottom | Status |
|---|---|---|---|---|---|---|---|---|---|
| 2018-05-22 | 11,512 | 7,989 | yes (19) | yes (176) | 56 | -8.4% | -40.7% | 181 | complete |
| 2018-11-19 | 7,359 | 4,741 | yes (1) | yes (17) | 82 | -23.5% | -32.9% | 26 | complete |
| 2019-09-24 | 12,570 | 8,537 | yes (29) | yes (170) | 31 | +1.6% | -43.2% | 170 | complete |
| 2020-03-12 | 10,371 | 4,850 | yes (0) | yes (0) | 21 | +40.2% | +0.0% | 0 | complete |
| 2021-05-17 | 63,587 | 43,552 | yes (2) | yes (35) | 28 | -6.9% | -31.6% | 64 | complete |
| 2021-12-10 | 67,560 | 47,218 | yes (42) | yes (150) | 14 | +7.8% | -39.5% | 168 | complete |
| 2022-05-09 | 47,440 | 30,076 | yes (33) | yes (35) | 21 | +5.5% | -38.6% | 135 | complete |
| 2022-11-09 | 24,446 | 15,864 | no | no | 29 | +8.5% | -0.7% | 12 | complete |

Robustness (reported, not chosen by):
- Re-arm at `-10`: 6 episodes: 2019-09-24, 2020-03-12, 2021-05-17, 2021-12-10, 2022-05-09, 2022-11-09
- Re-arm at `newhigh`: 4 episodes: 2019-09-24, 2020-03-12, 2021-05-17, 2021-12-10

### Q1: is a -30% entry (Lump) better than a nearby ordinary day? (in-sample, T0 before 2024, calm-day controls)
| Asset | Horizon | Episodes | Excess > 0 | Median excess | Mean strategy | Permutation share | Answer | Sensitivity: median excess vs any-day pool |
|---|---|---|---|---|---|---|---|---|
| BTC | 180d | 8 | 3 of 8 | -25.8% | +20.1% | 0.682 | not shown | -19.2% |
| BTC | 90d | 8 | 2 of 8 | -20.4% | +4.5% | 0.713 | not shown (secondary) | -22.1% |
| ETH | 180d | 8 | 3 of 8 | -48.1% | +27.1% | 0.674 | not shown | -46.4% |
| ETH | 90d | 8 | 3 of 8 | -27.3% | +1.3% | 0.755 | not shown (secondary) | -32.5% |
| SOL | 180d | 3 | 0 of 3 | -34.0% | -26.6% | 0.620 | not shown | -28.5% |
| SOL | 90d | 3 | 1 of 3 | -16.1% | -7.7% | 0.401 | not shown (secondary) | -11.2% |
| BASKET | 180d | 4 | 2 of 4 | -19.7% | -25.9% | 0.687 | not shown | -15.7% |
| BASKET | 90d | 4 | 1 of 4 | -22.3% | -11.5% | 0.512 | not shown (secondary) | -24.0% |

### Q2: Staged vs Lump vs Wait, 180-day return and max drawdown (in-sample, T0 before 2024)
| Asset | Comparison | Episodes | A higher return | Median A / B | Return verdict | A shallower drawdown | Median DD A / B | Drawdown verdict |
|---|---|---|---|---|---|---|---|---|
| BTC | Staged vs Lump | 8 | 7 of 8 | +10.6% / +11.4% | no difference shown | 7 of 8 | -26.3% / -36.2% | Staged shallower |
| BTC | Wait vs Lump | 8 | 3 of 8 | +10.8% / +11.4% | no difference shown | 5 of 8 | -33.9% / -36.2% | no difference shown |
| BTC | Wait vs Staged | 8 | 2 of 8 | +10.8% / +10.6% | no difference shown | 2 of 8 | -33.9% / -26.3% | Staged shallower |
| ETH | Staged vs Lump | 8 | 6 of 8 | +10.5% / +9.7% | Staged beats Lump | 7 of 8 | -35.8% / -52.3% | Staged shallower |
| ETH | Wait vs Lump | 8 | 4 of 8 | +9.5% / +9.7% | no difference shown | 6 of 8 | -39.4% / -52.3% | Wait shallower |
| ETH | Wait vs Staged | 8 | 1 of 8 | +9.5% / +10.5% | Staged beats Wait | 2 of 8 | -39.4% / -35.8% | Staged shallower |
| SOL | Staged vs Lump | 3 | 2 of 3 | -13.9% / -48.4% | no difference shown | 3 of 3 | -39.8% / -58.0% | Staged shallower |
| SOL | Wait vs Lump | 3 | 2 of 3 | -32.1% / -48.4% | no difference shown | 2 of 3 | -39.8% / -58.0% | no difference shown |
| SOL | Wait vs Staged | 3 | 1 of 3 | -32.1% / -13.9% | no difference shown | 0 of 3 | -39.8% / -39.8% | no difference shown |
| BASKET | Staged vs Lump | 4 | 3 of 4 | +3.0% / -23.5% | Staged beats Lump | 4 of 4 | -32.0% / -54.4% | Staged shallower |
| BASKET | Wait vs Lump | 4 | 2 of 4 | -12.1% / -23.5% | no difference shown | 3 of 4 | -38.3% / -54.4% | Wait shallower |
| BASKET | Wait vs Staged | 4 | 0 of 4 | -12.1% / +3.0% | Staged beats Wait | 0 of 4 | -38.3% / -32.0% | Staged shallower |

### Q3: after -30%, did BTC go on to -40% / -50% of H0 within 180 days? (in-sample, T0 before 2024)
- -40% (0.60 x H0): **7 of 8** episodes (Wilson 90% interval 59%-97%)
- -50% (0.50 x H0): **7 of 8** episodes (Wilson 90% interval 59%-97%)

### Per-episode returns (whole intended amount, net of costs)
| T0 | Asset | Strategy | 7d | 30d | 90d | 180d | 180d stress | Max DD 0-180 | Delisted basket coins |
|---|---|---|---|---|---|---|---|---|---|
| 2018-05-22 | BTC | Lump | -9.2% | -25.5% | -20.3% | -41.7% |  | -43.6% |  |
| 2018-05-22 | BTC | Staged | -3.1% | -12.5% | -8.8% | -29.9% |  | -35.3% |  |
| 2018-05-22 | BTC | Wait | +0.0% | +0.0% | -13.0% | -36.3% |  | -43.6% |  |
| 2018-05-22 | ETH | Lump | -14.7% | -29.1% | -57.0% | -77.7% |  | -76.5% |  |
| 2018-05-22 | ETH | Staged | -4.9% | -14.2% | -34.8% | -56.7% |  | -55.9% |  |
| 2018-05-22 | ETH | Wait | +0.0% | +0.0% | -44.7% | -71.3% |  | -69.8% |  |
| 2018-11-19 | BTC | Lump | -21.8% | -15.5% | -19.7% | +69.9% |  | -30.1% |  |
| 2018-11-19 | BTC | Staged | -12.3% | -2.3% | -7.2% | +96.5% |  | -23.0% |  |
| 2018-11-19 | BTC | Wait | +0.0% | +0.0% | +5.0% | +122.2% |  | -11.4% |  |
| 2018-11-19 | ETH | Lump | -26.5% | -22.7% | -2.1% | +76.7% |  | -38.5% |  |
| 2018-11-19 | ETH | Staged | -14.3% | -2.9% | +23.0% | +122.0% |  | -33.7% |  |
| 2018-11-19 | ETH | Wait | +0.0% | +0.0% | +20.6% | +117.7% |  | -20.5% |  |
| 2019-09-24 | BTC | Lump | -3.4% | -0.2% | -16.4% | -25.1% |  | -53.2% |  |
| 2019-09-24 | BTC | Staged | -1.1% | +4.6% | -7.0% | -2.5% |  | -38.3% |  |
| 2019-09-24 | BTC | Wait | +0.0% | +0.0% | -17.7% | -26.2% |  | -53.2% |  |
| 2019-09-24 | ETH | Lump | +6.9% | +7.5% | -24.5% | -19.2% |  | -62.0% |  |
| 2019-09-24 | ETH | Staged | +2.3% | +5.9% | -15.7% | -4.2% |  | -47.9% |  |
| 2019-09-24 | ETH | Wait | +0.0% | +0.0% | -31.0% | -26.2% |  | -62.0% |  |
| 2020-03-12 | BTC | Lump | +25.8% | +39.9% | +87.8% | +107.4% |  | -17.7% |  |
| 2020-03-12 | BTC | Staged | +25.8% | +39.9% | +87.8% | +107.4% |  | -17.7% |  |
| 2020-03-12 | BTC | Wait | +0.0% | -0.2% | +34.0% | +47.9% |  | -17.7% |  |
| 2020-03-12 | ETH | Lump | +21.1% | +44.0% | +108.8% | +218.8% |  | -29.5% |  |
| 2020-03-12 | ETH | Staged | +21.1% | +44.0% | +108.8% | +218.8% |  | -29.5% |  |
| 2020-03-12 | ETH | Wait | +0.0% | +10.3% | +60.0% | +144.2% |  | -29.5% |  |
| 2021-05-17 | BTC | Lump | -13.3% | -14.0% | +3.7% | +47.8% |  | -30.6% |  |
| 2021-05-17 | BTC | Staged | -3.6% | -4.1% | +23.1% | +75.5% |  | -22.7% |  |
| 2021-05-17 | BTC | Wait | +0.0% | -7.6% | +11.4% | +58.9% |  | -25.8% |  |
| 2021-05-17 | ETH | Lump | -18.8% | -29.0% | -5.7% | +38.6% |  | -47.2% |  |
| 2021-05-17 | ETH | Staged | -3.3% | -11.2% | +28.3% | +88.6% |  | -30.1% |  |
| 2021-05-17 | ETH | Wait | +0.0% | -9.7% | +19.8% | +76.2% |  | -30.1% |  |
| 2021-05-17 | BASKET | Lump | -31.8% | -38.1% | -27.3% | -14.9% | -14.9% | -60.4% |  |
| 2021-05-17 | BASKET | Staged | -10.2% | -15.3% | +15.3% | +33.8% | +33.8% | -36.8% |  |
| 2021-05-17 | BASKET | Wait | +0.0% | -7.6% | +9.5% | +27.1% | +27.1% | -36.8% |  |
| 2021-12-10 | BTC | Lump | -2.3% | -12.8% | -19.3% | -37.3% |  | -43.8% |  |
| 2021-12-10 | BTC | Staged | -0.8% | -4.3% | -4.9% | -19.3% |  | -29.6% |  |
| 2021-12-10 | BTC | Wait | +0.0% | -19.1% | -25.1% | -41.8% |  | -43.7% |  |
| 2021-12-10 | ETH | Lump | -0.2% | -22.3% | -35.6% | -55.0% |  | -58.3% |  |
| 2021-12-10 | ETH | Staged | -0.1% | -7.4% | -12.6% | -35.9% |  | -42.7% |  |
| 2021-12-10 | ETH | Wait | +0.0% | -25.1% | -37.9% | -56.6% |  | -57.9% |  |
| 2021-12-10 | SOL | Lump | +7.0% | -20.3% | -52.7% | -76.6% |  | -80.7% |  |
| 2021-12-10 | SOL | Staged | +2.3% | -6.8% | -27.4% | -59.5% |  | -63.2% |  |
| 2021-12-10 | SOL | Wait | +0.0% | -29.9% | -58.4% | -79.4% |  | -80.7% |  |
| 2021-12-10 | BASKET | Lump | -0.3% | -4.0% | -31.6% | -59.3% | -59.3% | -69.1% |  |
| 2021-12-10 | BASKET | Staged | -0.1% | -1.3% | -14.9% | -40.6% | -40.6% | -50.1% |  |
| 2021-12-10 | BASKET | Wait | +0.0% | -14.6% | -38.7% | -63.2% | -63.2% | -68.9% |  |
| 2022-05-09 | BTC | Lump | -0.5% | -1.6% | -22.1% | -31.6% |  | -41.9% |  |
| 2022-05-09 | BTC | Staged | -0.2% | -0.5% | -11.8% | -22.6% |  | -32.5% |  |
| 2022-05-09 | BTC | Wait | +0.0% | -6.8% | -26.1% | -35.2% |  | -41.9% |  |
| 2022-05-09 | ETH | Lump | -7.9% | -21.2% | -21.5% | -30.8% |  | -57.5% |  |
| 2022-05-09 | ETH | Staged | -2.6% | -7.1% | +12.6% | -0.8% |  | -37.8% |  |
| 2022-05-09 | ETH | Wait | +0.0% | -12.1% | -12.4% | -22.8% |  | -48.7% |  |
| 2022-05-09 | SOL | Lump | -9.9% | -36.8% | -33.2% | -48.4% |  | -58.0% |  |
| 2022-05-09 | SOL | Staged | -3.3% | -12.3% | +11.5% | -13.9% |  | -39.8% |  |
| 2022-05-09 | SOL | Wait | +0.0% | -16.8% | -12.0% | -32.1% |  | -39.8% |  |
| 2022-05-09 | BASKET | Lump | -14.5% | -21.3% | -22.1% | -32.2% | -32.2% | -48.5% |  |
| 2022-05-09 | BASKET | Staged | -4.8% | -7.1% | +12.6% | +5.1% | +5.1% | -27.2% |  |
| 2022-05-09 | BASKET | Wait | +0.0% | -10.0% | -9.0% | -15.0% | -15.0% | -39.7% |  |
| 2022-11-09 | BTC | Lump | +3.3% | +6.0% | +42.2% | +71.1% |  | -18.6% |  |
| 2022-11-09 | BTC | Staged | +1.1% | +2.0% | +14.1% | +23.7% |  | -8.1% |  |
| 2022-11-09 | BTC | Wait | +0.0% | -2.3% | +31.1% | +57.7% |  | -18.6% |  |
| 2022-11-09 | ETH | Lump | +7.3% | +13.2% | +47.6% | +65.3% |  | -16.0% |  |
| 2022-11-09 | ETH | Staged | +2.4% | +4.4% | +15.9% | +21.8% |  | -6.9% |  |
| 2022-11-09 | ETH | Wait | +0.0% | -2.8% | +26.7% | +41.9% |  | -16.0% |  |
| 2022-11-09 | SOL | Lump | -4.2% | -4.7% | +62.9% | +45.3% |  | -45.4% |  |
| 2022-11-09 | SOL | Staged | -1.4% | -1.6% | +21.0% | +15.1% |  | -17.4% |  |
| 2022-11-09 | SOL | Wait | +0.0% | -2.8% | +66.3% | +48.3% |  | -33.9% |  |
| 2022-11-09 | BASKET | Lump | +5.5% | +8.6% | +34.8% | +2.7% | +2.7% | -25.4% |  |
| 2022-11-09 | BASKET | Staged | +1.8% | +2.9% | +11.6% | +0.9% | +0.9% | -10.4% |  |
| 2022-11-09 | BASKET | Wait | +0.0% | -3.7% | +20.3% | -9.2% | -9.2% | -26.1% |  |

### Controls (Lump on random dates within T0 +/- 365 days, 1,000 each; mean return)
| T0 | Asset | Pool | Pool days | Mean 7d | Mean 30d | Mean 90d | Mean 180d |
|---|---|---|---|---|---|---|---|
| 2018-05-22 | BTC | calm | 494 | +1.6% | +13.7% | +51.1% | +82.1% |
| 2018-05-22 | BTC | any | 731 | +1.2% | +7.0% | +31.5% | +65.9% |
| 2018-05-22 | ETH | calm | 494 | +1.0% | +5.8% | +27.9% | +39.5% |
| 2018-05-22 | ETH | any | 731 | +0.2% | +5.8% | +17.8% | +29.7% |
| 2018-11-19 | BTC | calm | 468 | -1.4% | -2.4% | +0.3% | -5.3% |
| 2018-11-19 | BTC | any | 731 | -1.5% | -2.2% | +2.6% | +11.8% |
| 2018-11-19 | ETH | calm | 468 | -1.6% | -0.8% | -9.0% | -20.7% |
| 2018-11-19 | ETH | any | 731 | -0.8% | -2.1% | -10.6% | -15.8% |
| 2019-09-24 | BTC | calm | 557 | -1.5% | +0.3% | +17.5% | +67.8% |
| 2019-09-24 | BTC | any | 731 | -0.3% | +3.4% | +19.9% | +75.6% |
| 2019-09-24 | ETH | calm | 557 | -1.5% | +1.1% | +13.7% | +75.4% |
| 2019-09-24 | ETH | any | 731 | -0.9% | +4.9% | +18.9% | +80.9% |
| 2020-03-12 | BTC | calm | 646 | +1.8% | +11.6% | +47.7% | +92.0% |
| 2020-03-12 | BTC | any | 731 | +1.8% | +11.8% | +41.5% | +84.4% |
| 2020-03-12 | ETH | calm | 646 | +2.4% | +14.9% | +55.7% | +141.8% |
| 2020-03-12 | ETH | any | 731 | +2.7% | +15.4% | +52.0% | +132.9% |
| 2021-05-17 | BTC | calm | 581 | -0.1% | +5.4% | +24.9% | +72.5% |
| 2021-05-17 | BTC | any | 731 | +0.4% | +6.7% | +25.6% | +57.4% |
| 2021-05-17 | ETH | calm | 581 | +3.1% | +15.4% | +47.1% | +133.9% |
| 2021-05-17 | ETH | any | 731 | +2.3% | +10.7% | +42.4% | +112.3% |
| 2021-05-17 | BASKET | calm | 447 | -0.5% | +4.4% | +18.7% | +26.6% |
| 2021-05-17 | BASKET | any | 597 | -1.3% | +2.7% | +17.5% | +14.0% |
| 2021-12-10 | BTC | calm | 476 | -1.2% | -1.1% | -6.7% | -10.4% |
| 2021-12-10 | BTC | any | 731 | -0.5% | -0.3% | -0.8% | -6.7% |
| 2021-12-10 | ETH | calm | 476 | +1.6% | +6.8% | +9.7% | +19.4% |
| 2021-12-10 | ETH | any | 731 | +0.4% | +4.2% | +9.5% | +12.2% |
| 2021-12-10 | SOL | calm | 276 | -5.3% | -14.9% | -33.4% | -42.6% |
| 2021-12-10 | SOL | any | 452 | -3.6% | -12.2% | -30.3% | -48.1% |
| 2021-12-10 | BASKET | calm | 476 | -0.8% | +5.9% | +12.5% | -5.6% |
| 2021-12-10 | BASKET | any | 731 | -0.8% | +2.0% | +7.9% | -12.1% |
| 2022-05-09 | BTC | calm | 476 | -2.0% | -2.3% | -1.2% | -1.1% |
| 2022-05-09 | BTC | any | 731 | -1.8% | -1.3% | +0.5% | -2.7% |
| 2022-05-09 | ETH | calm | 476 | -1.7% | -1.9% | -5.1% | -9.0% |
| 2022-05-09 | ETH | any | 731 | -1.3% | -0.9% | +0.1% | -5.2% |
| 2022-05-09 | SOL | calm | 426 | -2.2% | -3.4% | -17.1% | -22.2% |
| 2022-05-09 | SOL | any | 602 | -2.1% | -5.0% | -22.0% | -34.9% |
| 2022-05-09 | BASKET | calm | 470 | -4.8% | -10.5% | -21.6% | -34.2% |
| 2022-05-09 | BASKET | any | 725 | -4.0% | -7.9% | -13.7% | -29.7% |
| 2022-11-09 | BTC | calm | 555 | -1.8% | -0.4% | +7.4% | +30.7% |
| 2022-11-09 | BTC | any | 731 | -1.9% | -2.1% | +1.7% | +18.1% |
| 2022-11-09 | ETH | calm | 555 | -1.5% | -2.7% | -2.3% | +11.3% |
| 2022-11-09 | ETH | any | 731 | -1.7% | -1.9% | -2.3% | +5.5% |
| 2022-11-09 | SOL | calm | 555 | -2.4% | +2.3% | +28.0% | +123.0% |
| 2022-11-09 | SOL | any | 731 | -2.3% | +0.4% | +17.0% | +77.5% |
| 2022-11-09 | BASKET | calm | 549 | -4.0% | -7.2% | -12.4% | -4.1% |
| 2022-11-09 | BASKET | any | 725 | -3.5% | -6.2% | -10.0% | -7.9% |

### Biases (stated whatever the result)
- Kraken's own history: 2018-2020 has very few liquid altcoins; early basket results are thin.
- The basket is point-in-time from the archive (delisted coins included). The choice of BTC, ETH and **SOL** was made today: SOL especially is a hindsight pick.
- Every episode in the sample eventually recovered on a long horizon; that is the sample, not a law.
- ETFs (2024+) changed the market; the holdout split shows whether the old episodes still describe it.
- Delisting announcements and token unlocks have no history in the archive, so the live filters that skip coins announced for delisting or near an unlock could not be applied.

### Data manifest
- Hypothesis `research\hypotheses\H-009_crash_recovery.md` sha256 `(hash omitted)`, registered in commit `8b38bba5c1`
- Code: git HEAD `13dd881682` + `research/h009_crash_recovery.py` sha256 `(hash omitted)`
- `data/research/kraken/parquet/ohlcvt_1440.parquet` sha256 `(hash omitted)`
- REST `XBTUSD.json`: (hash omitted)
- REST `XBTUSD:overlap`: 654 days, max |close diff| 0.000000%
- REST `ETHUSD.json`: (hash omitted)
- REST `ETHUSD:overlap`: 654 days, max |close diff| 0.000000%
- REST `SOLUSD.json`: (hash omitted)
- REST `SOLUSD:overlap`: 654 days, max |close diff| 0.000000%
