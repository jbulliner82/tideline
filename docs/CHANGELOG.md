# Changelog (engine versions)

## v7 (Dec 5, 2026, night): the outside probes, all fixed
An outside model audited v5 and reproduced 12 failures with its own probe script; ten still failed on v6. All were
fixed, and each probe is now a test that asserts the safe outcome (`tests/test_chatgpt_probes.py`; 15 of 16 fail on
v5, the other checks that normal behaviour is kept).
- One gateway for every buy: shadow/off books can't reach Kraken; approvals must be on record (D-024).
- Unconfirmed orders are never re-sent on their own; re-sent only on evidence or the owner's confirmation; no
  cross-pair matching (D-021b). The dashboard shows them under "Needs your attention".
- The owner's own coins are fenced off by balance; a hand sale puts that coin on hold and the dashboard asks (D-026).
- The stop-loss covers the rest of a position while part of it is sold; coverage shown; alert after 15 min (D-028).
- Pause buying means no buy can fill; resting buys come off and return on resume (D-025).
- Cost basis from individual fills in order; a permanent fill journal; the CSV is rebuilt safely (D-029).
- Shadow grading over exact windows from the real entry price, BTC aligned (D-029).
- The breaker measures from the high-water mark and takes resting speculative buys off (D-030).
- Keys: never stored unencrypted off Windows. Nonce: one signer at a time, written safely. Order deadline using
  Kraken's clock. The test order runs once.
- Watchdog: a heartbeat file; the dashboard restarts itself if no pass finishes for 20 minutes (D-027).
- Installer: review gate, file fingerprints, scheduled tasks paused during install, full restore on failure.
- After the second independent review (D-032): the take-profit re-arms with the stop restored; fills are booked in
  time order; a stop placed with its buy is kept; unconfirmed cancels resolve; lock release survives Windows; the
  watchdog sees failing passes; the emergency stop is logged, alerted and visible; slivers count as closed.
- **Addendum (D-036):** the first install attempt stopped itself: two tests failed on Windows only, because Python
  3.12 there ticks every 15.6 ms, so a stop-sell and a dip-buy filled in one pass got the same time. A sale is now
  booked first when times tie, and orders still open go after every closed one. `tests/test_windows_clock.py`
  replays the scenarios on a Windows-like clock. 200 tests pass on both clocks; the stress test (200 seeds × 60
  steps) is clean on both.

## v6 (Dec 5, 2026, late): independent audit fixes
A fresh agent audited the live-trading code and confirmed 13 defects, 5 of them critical or high, all in the exit,
sell and stop logic. All 13 and 10 suspected issues were fixed, each with a regression test in `tests/test_safety.py`
that fails on v5.
- Stops are never removed by a waiting plan sell; the hard stop stays on Kraken and covers the whole position (D-020).
- Re-buys get their own stops; sells and stops from a closed position are dropped; no float "dust" positions.
- Unclear exchange errors are checked by client id instead of assumed refused (D-021).
- The emergency stop is durable (D-022). Locks record their owner (process ID + start time).
- A refused stop-loss backs off and sends an urgent "NO stop-loss" alert.
- Dashboard: answers only on localhost (blocks DNS rebinding); the chart library is served locally.
- New random-fault stress test (`tests/test_fuzz.py`, 300 seeds checked).

## v5 (Dec 5, 2026): evidence first
- Momentum and news themes default to **shadow**; adding to winners is off (D-012).
- Shadow grading after 1/7/30 days vs BTC; a shadow scoreboard on the dashboard.
- "Pause" pauses **buying** only; a separate "Cancel waiting buys"; the emergency stop says it removes stops (D-013).
- A daily point-in-time snapshot of every liquid coin; daily backups.
- Project files for agents: CLAUDE.md, AGENTS.md, policies, state, decisions; research/ and audit/ folders.

## v4 (Dec 5, 2026): autopilot and AUTO mode
APPROVE/AUTO modes; maker-first orders with repricing and a capped taker fallback; armed dip orders; the fee tier from
Kraken; the circuit breaker; volatility-scaled exits with a hard stop on Kraken; momentum, theme and add planners;
crowd watch; news themes; phone alerts; tax CSV; keep-running setup.

## v3 (Dec 5, 2026): live trading on Kraken
Kraken client, key setup (no-withdraw check, DPAPI), a small test order, mirroring Claude's plan with approval.

## v2 and earlier (Dec 4–5): radar, dashboard, paper challenge
