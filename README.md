# Tideline

**A deterministic crypto trading system for Kraken, with an AI team that researched, built and reviewed it but was
never allowed to trade.** A Bluegill Labs project, December 2026. Archived.

> **Status: stopped and archived.** This is a cleaned reference copy of a personal project: the code, tests, research
> code and design notes. All account data, balances, limits, keys and personal details were removed, and every money
> figure in the code, tests and `config.example.json` is illustrative. Not financial advice, and no warranty: the
> code moved real money on a real exchange, and trading crypto can lose all of it.

## What it is
Tideline was built in a few days to answer one question honestly: *is there any public-data pattern that justifies
trading crypto, and if so, how do you trade it without a bug or an AI losing the money?* It has four parts:

- **A live engine** (`live.py`, `autopilot.py`): trades Kraken spot through the API with a key that can't withdraw.
  Every buy passes one gateway that checks the limits, the cash, a circuit breaker, the pause switch, the book's
  mode and an approval on record. Every position keeps a stop-loss resting on the exchange, so it stays protected
  with the PC off. APPROVE mode asks the owner for every new buy; AUTO mode trades inside hard limits.
- **Strategy "books" with an evidence gate**: a long-term plan (an investment decision, not a claimed edge), plus
  momentum, news-theme and add-to-winner rules that ran in **shadow mode**: logged at their price and graded after
  1, 7 and 30 days against BTC, with no money moving, until they pass a promotion test decided in advance.
- **A research platform** (`research/`): point-in-time universes, matched random controls, realistic costs,
  pre-registered and fingerprinted hypotheses, data segments a study is not allowed to see, and a false-discovery lab
  that runs the statistics on noise before trusting them.
- **A local dashboard** (`dashboard/`): positions, stops and their coverage, the shadow scoreboard, the paper
  challenge, and the owner's buttons (OK, Pause buying, Cancel waiting buys, Emergency stop, AUTO).

## Design principles
1. **No AI in the trading loop.** Orders come only from deterministic, tested code. LLM output, news text and web
   content are research data; they can never place an order, change a setting or reach a credential. AI workers were
   fenced in by an enforced hook, not just by instructions ([docs/AI_TEAM.md](docs/AI_TEAM.md)).
2. **Evidence before money.** A rule trades only after it passes a pre-registered, point-in-time test against random
   controls and realistic costs, then a shadow record. A backtest that picks coins with hindsight is invalid.
3. **One gateway for every buy**, whatever created the order (D-024).
4. **Crash-safe orders.** Save "sent" before AddOrder; never assume a timed-out order failed; find unconfirmed orders
   by client id and re-send only on evidence.
5. **Never touch what isn't yours.** Sell only coins Tideline bought; never two sells covering the same coins; fence
   the owner's own coins off by balance.
6. **Independent review of every change** to the engine by a different model with fresh context; every finding
   becomes a test that fails on the old code.

More: [architecture](docs/ARCHITECTURE.md) · [policies](docs/POLICIES.md) · [decision log](docs/DECISIONS.md) ·
[live engine](docs/LIVE.md) · [security design](docs/SECURITY_DESIGN.md) · [research](docs/RESEARCH.md) ·
[known issues](docs/KNOWN_ISSUES.md) · [changelog](docs/CHANGELOG.md)

## What was learned

**About the market** (details in [docs/RESEARCH.md](docs/RESEARCH.md))
- **No edge survived honest testing.** 2,565 price, volume, funding and sentiment rules trained on 2025 and tested on
  2026: the correlation between training and test results was 0.04–0.30, and the best training rules mostly lost.
- **Hindsight is the easiest way to fool yourself.** A momentum-breakout backtest showed +5.6% a trade because it chose
  coins by their *later* volume. Choosing coins only by what was known at the time: −5.2% a trade over 590 trades,
  the same as random liquid coin-days (−5.4%).
- **Patterns predicted big moves, not their direction**: whatever raised the odds of +50% raised the odds of −30%
  more. New listings fell (median −22% at 30 days). A "strong" news-attention result was one coin. 25 spectacular
  parabolic signals were 8 independent events.
- **Buying a crash wasn't better than buying a normal day.** After BTC fell 30% from its 90-day high, buying the next
  day did not beat nearby ordinary days; buying in thirds mainly reduced the drawdown.
- **Test the test.** Run on meaningless signals, a block bootstrap with too few blocks "found" edges in noise. The
  statistics have to be calibrated before they can promote anything.

**About building it**
- **The dangerous bugs were in the exits, not the entries.** Three independent reviews found defects almost entirely in
  sell, stop and fill-accounting logic: a take-profit that removed the stop, a stale stop that sold the owner's own
  coins, a paused bot whose resting order still bought, a timed-out order bought twice.
- **Turn every finding into a failing test, then stress it.** Regression tests that fail on the old code, plus
  random-fault fuzz tests that check invariants (never sell the owner's coins, never overspend, count every fill once,
  match the exchange) over hundreds of seeds.
- **The platform matters.** Python on Windows ticks every 15.6 ms, so two fills in one pass could share a timestamp
  and be booked in the wrong order. The fix came with a test suite that replays scenarios on a Windows-like clock.
- **"Pause" and "stop" must mean exactly what they say**: pause buying keeps stops on the exchange; the emergency
  stop is durable (saved first, retried until done) and says plainly that it removes stops.
- **Guard rails have to be enforced.** A written rule that AI workers must not touch the key or the money is not the
  same as a hook that blocks the tool call, an installer that refuses unreviewed files, and an engine that refuses an
  unauthorized order.
- **Allowlist anything that leaves the machine**, including this repository.
- **Process can outgrow the project.** Pre-registration, multi-model review and holds made the results trustworthy,
  and also slow. The project was stopped before any buy rule passed its promotion test.

## Repository layout
| Path | What it is |
|---|---|
| `live.py` | Live engine: Kraken client, orders and legs, reconciliation, limits, modes, alerts, trade log, CLI |
| `autopilot.py` | Exits, buy planners (momentum, theme, adds), shadow logging and grading, circuit breaker |
| `challenge.py` | Claude's paper challenge ledger (the plan the live engine could mirror) |
| `crowd.py`, `radar.py` | Record-only collectors: crowd (trending, funding) and the original daily paper-signal radar |
| `dashboard/` | Local dashboard server and page; bundles TradingView Lightweight Charts (Apache-2.0, license included) |
| `tests/` | ~200 engine, dashboard and safety tests with a fake Kraken, fault-injection fuzz tests, Windows-clock tests |
| `research/` | Research library, study scripts, pre-registered hypotheses, specs, results, collectors, ~140 tests |
| `ai-team/` | Claude Code agent and skill definitions and the guard hook |
| `docs/` | Design notes, cleaned for publication |
| `config.example.json` | Example settings (illustrative limits). A real install copies it to `config.json`, which git ignores |

## Running the tests
The engine needs only the Python standard library (3.12+).

```
python -m unittest discover -s tests
```

The research library needs numpy, pandas and pyarrow (`research/requirements.txt`):

```
python -m pip install -r research/requirements.txt
python -m unittest discover -s research/tests
```

GitHub Actions runs both suites on every push (`.github/workflows/tests.yml`).

## Deliberately not included
The owner's configuration and limits, ledgers, trade logs, holdings and balances, the API key and anything near it,
exchange account details, the research datasets and raw run outputs, project state files, operational reports and
logs, the full review exchanges, Windows setup scripts, and the original git history.

## License
MIT, copyright Bluegill Labs: see [LICENSE](LICENSE). The bundled TradingView Lightweight Charts library in
`dashboard/static/` keeps its own Apache-2.0 license
([LICENSE-lightweight-charts.txt](dashboard/static/LICENSE-lightweight-charts.txt)).
