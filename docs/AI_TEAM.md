# The team: plain-code bots run the money, AI does the thinking around it

## The runtime (no AI, always on)
| Piece | Runs | What it does |
|---|---|---|
| Trader + gateway (`live.py`) | every minute, inside the dashboard server process | Follows the approved plan and the rules, keeps stops on Kraken, enforces every limit (D-024) |
| Recorders (scan, news, crowd, universe) | same process | Point-in-time records for research |
| Shadow grader | daily, inside the trader | Grades every shadow signal after 1/7/30 days vs BTC |
| Dashboard | localhost only | The owner's buttons: OK, Pause buying, Emergency stop, AUTO; "Needs your attention" |
| Watchdog + heartbeat | same process, plus a 5-minute scheduled-task trigger | Restarts a stuck process (D-027); an optional dead-man ping |
| Stops on Kraken | the exchange | Protect positions even when the PC is off |

## The AI workers (never in the trading loop)
| Worker | Where | When | Writes | Never |
|---|---|---|---|---|
| **Command Center** | claude.ai project chat | when the owner talks to it | decisions with the owner; plan orders for the owner's OK | trades by itself |
| **Market analyst** | Claude Code on the PC, headless | three times a day | a market brief and labelled trade ideas | places, approves or cancels orders |
| **Researcher** | Claude Code, headless | nightly | `research/results/` with data manifests | changes rules itself (it proposes) |
| **Builder** | Claude Code, interactive | when there is backlog work | code and tests | installs; changes limits |
| **Release manager** | Claude Code agent | after the builder | an `updates/<version>/` installer package | approves its own release |
| **Reviewer** | a different model with fresh context (a fresh Claude session, ChatGPT or Codex) | every release | review findings; an approval file only on a pass | edits production code |
| **Ops guardian** | Claude Code, headless | weekly | an ops report | fixes anything that trades |
| **Owner** | dashboard and chats | any time | approvals, limits, AUTO, releases | — |

How they combine:
- **Ideas:** analyst idea → owner → plan order → owner's OK → the gateway checks limits → Kraken.
- **Changes:** builder → release manager → independent reviewer → installer (file fingerprints plus the review gate)
  → the PC's own test run, with automatic rollback if it fails.
- **Research:** researcher result → a promotion proposal → the owner approves a book going from shadow to live, and
  at what size. (None ever qualified.)

The agent and skill definitions are in [`ai-team/`](../ai-team).

## Guard rails that are enforced, not just written down
- A Claude Code `PreToolUse` hook ([`ai-team/hooks/guard.py`](../ai-team/hooks/guard.py)) blocks every AI worker
  from the key folder, every money-moving `live.py` command (only `status` and the tests are allowed), the
  dashboard's buttons and `config.json`. On native Windows Claude Code has no sandbox, so this reduces the risk
  rather than removing it; the hard protections are the Windows lock on the key, the no-withdraw key permission and
  the gateway.
- The installer refuses a release without the reviewer's approval of its exact file fingerprints (D-027).
- The engine refuses anything a book isn't authorized for, whatever created it (D-024).

## Review checklist (every change to the trading engine)
1. Can it sell coins Tideline didn't buy, or can two sells cover the same coins?
2. Can a crash or timeout at any line cause a duplicate or lost order?
3. Are fills counted exactly once across legs, cancels and partial fills?
4. Does every position keep a stop on Kraken, with the right quantity?
5. Can outside text (news, web, social) reach an order, a setting or a secret?
6. Do limits (budget, per order/day/coin, cash) hold under concurrency?
7. Are the tests real (would they fail without the fix)?

## What the reviews found
Three independent reviews of the live engine (a fresh agent, then an outside model's probe script, then a second
fresh review) found real defects before the final install: 13 confirmed in the first audit, 12 reproduced by the
outside probes, and 13 more failing tests from the second review. Nearly all were in the exit, sell and stop logic
rather than in the buy rules. Each became a regression test that fails on the old code (`tests/test_safety.py`,
`tests/test_chatgpt_probes.py`, `tests/test_review_v7.py`), plus random-fault stress tests (`tests/test_fuzz.py`,
`tests/fuzz_safety.py`) that check, across hundreds of seeds, that the owner's coins are never sold, sells never
exceed Tideline's coins, no buy overspends, fills count once, and the books match the exchange.
