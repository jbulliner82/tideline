# Data sources

## In use
| Source | What | Cost | Cadence | Used for |
|---|---|---|---|---|
| Kraken spot REST (private) | balances, orders, fills, fee tier | free | every minute | trading |
| Kraken spot REST (public) | pairs, tickers, daily OHLC (last 720 days) | free | every minute / daily | prices, exits, scan |
| Kraken OHLCVT archives | full daily history, delisted pairs included | free | once | research |
| Kraken Futures tickers | funding rate, open interest per perpetual | free | hourly | crowd watch (record-only) |
| CoinGecko `search/trending` | the coins people are searching | free (rate-limited) | hourly | crowd watch (record-only) |
| RSS: CoinDesk, Cointelegraph, Decrypt, The Block | headlines | free | 15 min | theme heat |
| GDELT, Wikipedia pageviews, CoinGecko categories | news volume, attention, sectors | free | research only | H-015, H-019, H-020 |
| alternative.me | Fear & Greed | free | dashboard | context |
| Yahoo Finance | stock quotes (~15 min delayed) | free | dashboard | display only, never execution |

## Point-in-time records the system built (kept local, not in this repository)
| Record | Started |
|---|---|
| Liquid-coin daily snapshot (the research universe) | Dec 6, 2026 |
| Shadow signals and grades | Dec 6, 2026 |
| Crowd (trending, funding, open interest) | Dec 6, 2026 |
| Theme heat by day | Dec 6, 2026 |
| Radar news history | Dec 4, 2026 |

## Evaluated for later (free first; pay only when a test shows value)
Kraken trade-level archives, token unlock schedules, the Fed/BLS/FRED macro calendar, DefiLlama, GitHub activity,
SEC EDGAR; paid derivatives, social and on-chain data only after a free-data test showed they would add value.
