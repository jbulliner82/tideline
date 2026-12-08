# Architecture: what ran where

```
                 Owner (dashboard on the PC; phone alerts through ntfy)
                                │ decides: AUTO on/off, promotions, limits
   ┌─────────────────────────── Owner's Windows PC ────────────────────────────────────────────┐
   │  Scheduled task "Tideline Dashboard Server" (pythonw dashboard\server.py), restarted       │
   │  every 5 minutes if it is down                                                              │
   │   ├─ Trader (every minute): live.sync()                                                    │
   │   │    reconcile fills → follow Claude's plan → expire → follow prices (maker legs)        │
   │   │    → cancels → circuit breaker → books (live: orders; shadow: log only)                │
   │   │    → send approved orders → exits and stops → adds → grade shadow signals (daily)      │
   │   │    → trade log CSV → phone alerts                                                      │
   │   ├─ Jobs: news themes (15 min) · crowd watch (hourly) · momentum scan and universe        │
   │   │        snapshot (daily 00:05 UTC) · backup (daily)                                     │
   │   └─ Dashboard on localhost only (buttons need the page token)                             │
   │  Scheduled task "Tideline Crypto Radar" (daily): radar.py paper signals, challenge settle  │
   │  data\ (never in git): ledgers, paper plan, trade log, research records, backups, and the  │
   │        API key, encrypted with Windows DPAPI for one Windows account                       │
   └────────────────────────────────────────┬───────────────────────────────────────────────────┘
                                            │ HTTPS (signed; the key can trade, can't withdraw)
                       Kraken spot REST ◄───┘  + hard stop-losses resting on Kraken itself
   Public data in: Kraken public API (tickers, daily bars, pairs) · Kraken Futures tickers ·
   CoinGecko trending · RSS (CoinDesk, Cointelegraph, Decrypt, The Block) · Yahoo (stock quotes,
   dashboard only) · alternative.me (Fear & Greed)
```

## Layers (kept separate on purpose)
| Layer | Code | AI? |
|---|---|---|
| Data recorders | `crowd.py`, `autopilot.scan`, `live.run_news`, `radar.py` | No |
| Signals (books) | `autopilot.plan_momentum`, `plan_theme_buys`, `plan_adds` | No |
| Risk gateway | `live.place_one` (limits, cash, breaker, pause), `autopilot.check_breaker` | No |
| Execution | `live.place_one` legs, `reconcile`, `process_cancels`, `manage_legs` | No |
| Position management | `autopilot.manage_exits` | No |
| Learning | shadow log + `autopilot.grade_shadow`; research scripts | No (research used AI offline) |
| Research, building, review | Claude Code, ChatGPT/Codex, Claude chats | Yes, offline only |

Plain-code bots ran the money. AI agents built, researched and reviewed, and never placed orders. See
[AI_TEAM.md](AI_TEAM.md).

## Why a home PC
Free, already running, and the API key stayed locked to one Windows account. Protections: never-sleep power plans,
a 5-minute self-restart, an optional start-without-sign-in task, a heartbeat file with a watchdog, and hard stops
resting on Kraken that keep working with the PC off.

A small Linux server was the planned next step only if a strategy earned its way to live trading and minute-level
uptime started to matter. The rule written down for that move: exactly one runtime may trade at a time (a lease),
the key is IP-restricted to that server, and the dashboard gets its own login.

## Cadence and cost
Kraken: about 5–8 private calls a minute (well under the rate limit) plus one OHLC call per held coin per day.
Scan: about 150 public calls once a day (one per second). CoinGecko: one call an hour. No paid data and no AI calls in
the trading loop.

## Main modules
| File | What it is |
|---|---|
| `live.py` | Live engine: Kraken client, orders and legs, reconciliation, limits, modes, alerts, trade log, CLI |
| `autopilot.py` | Exits, buy planners (momentum, theme, adds), shadow logging and grading, circuit breaker |
| `challenge.py` | Claude's paper challenge ledger (the "plan" the live engine could mirror) |
| `crowd.py` | Hourly recorder: CoinGecko trending, Kraken futures funding and open interest (record-only) |
| `radar.py` | Daily paper-signal radar and news feeds (the first version; record-only) |
| `dashboard/` | Local dashboard (`server.py` + `index.html`) and the background jobs |
| `tests/` | unittest suite with a fake Kraken (`tests/fake_kraken.py`), fault-injection fuzz tests |
| `research/` | Point-in-time research library, studies, pre-registered hypotheses, collectors |
