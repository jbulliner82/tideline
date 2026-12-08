# Security design (summary)

A summary of how the key, the money and the machine were protected, and of the hardening that was designed but not
finished when the project stopped. No account details, file fingerprints or machine specifics are included.

## In place
- **The key can't move money out.** The exchange key had trade and query permissions only; setup checked the key's
  permissions through the API and refused any key that could withdraw (and, after review, any that couldn't cancel).
- **The key never left the machine in the clear.** It was typed only into a local setup script, encrypted with
  Windows DPAPI for one Windows account, and never pasted into a chat, a file in git or an AI prompt. A
  test-only key store exists for the test suite (`TIDELINE_TEST=1`).
- **One gateway for every buy** (`live.place_one`): limits, cash, breaker, pause, book mode and an approval on record
  are all checked in one place, whatever created the order (D-024).
- **Crash-safe order handling:** an order is saved as "sent" before it goes out; a timeout is never assumed to be a
  failure; unconfirmed orders are found by client id and re-sent only on evidence (D-004, D-021, D-021b).
- **The dashboard** answers only on localhost, rejects requests whose Host header isn't localhost (DNS rebinding),
  requires a page token for every button, serves its chart library locally rather than from a CDN, and needs
  an explicit confirmation for the one real-money test order.
- **AI workers are fenced in** by a Claude Code hook that blocks the key folder, money-moving commands, dashboard
  buttons and the config file ([AI_TEAM.md](AI_TEAM.md)).
- **Releases** go through an installer that checks file fingerprints, requires an independent reviewer's approval of
  those exact fingerprints, pauses the scheduled tasks, runs the full test suite on the target machine and rolls back
  if anything fails (D-027).

## Designed, not finished
- **Windows account isolation.** Six role-based accounts: an admin account; a separate owner "money session" for the
  exchange and approvals; the everyday account demoted to a standard user; a trader service account that alone can
  read the key; an AI account that can read code and research data but not the key or the ledgers; and a collector
  account for public research data. With acceptance checks for each role and a rollback plan. (User accounts are a
  security boundary on Windows; UAC prompts are not.)
- **Owner authority.** Approvals that can't be forged by another local process: opaque ids, sealed rows, one
  transaction per approval, and an evaluation of hardware-key (WebAuthn) confirmation for money actions.
- **Runbooks:** key compromise first; "alive" vs "ready" monitoring; consistent, encrypted, versioned off-machine
  backups; a report-only restore drill that lists what a restore would get wrong; restart tests; clock checks.
- **CI:** separate stores for code, research data and secrets, no repository secrets, pinned Python and test
  packages, a strict test inventory, and a two-stage release.

## Lessons
- Use **allowlists** for anything that leaves the machine (review exports, backups, this repository). Blocklists miss
  things.
- Rotate a credential the moment it may have been exposed, before investigating how.
- Tests must never be able to touch the real data folder: every test works in a temporary folder, and a guard that
  refuses to run the suite otherwise is worth adding from day one.
- Separate the money identity from the everyday identity on the machine, not just in the code.
