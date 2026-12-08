# Known issues and limitations (as of the stop, Dec 2026)

| # | Issue | Impact | Plan at the time |
|---|---|---|---|
| K-1 | No buy rule has a demonstrated edge | Live trading = Claude's plan only | Research phases 2–4 |
| K-2 | Early research used Kraken's REST bars (last 720 days) for currently listed coins only | Survivorship bias; 2 years is short | Full downloadable archives including delisted pairs (done for the later studies) |
| K-3 | Shadow grading compares with BTC only | A rule can beat BTC in a coin rally by luck | Add the random liquid-coin control from the daily universe snapshots |
| K-4 | Theme heat is keyword counting over 4 RSS feeds | Misses context; generic words can trigger | A classifier; more sources; shadow only meanwhile |
| K-5 | Exits are unproven (shaped on biased data) | May sell too early or late | Re-test point-in-time (H-011) |
| K-6 | The runtime depends on one PC | Daily-close stops, trailing and buys pause while it's off (hard stops still work) | Self-restart done; start-without-sign-in optional; a server later |
| K-7 | Stocks are manual | No automation for stock steps | Evaluate a broker API later |
| K-8 | Correlation not modelled | Coins fall together; per-coin caps don't limit portfolio risk | A total non-core exposure cap and a cash floor |
| K-9 | Ticker staleness not checked | A stalled feed could price an order on old data (the ticker is fetched each pass, so low risk) | A stale-data guard |
| K-10 | The momentum scan is daily only | Reacts the day after a breakout | By design |
| K-11 | The unlock calendar is hand-entered | Other coins' unlocks are missed | An unlock calendar feed (H-017 research) |
| K-13 | The ledger keeps every order record forever | Slower saves after tens of thousands of records | Archive closed records yearly |
| K-14 | Windows-only code paths (file-in-use retries, lock owner check, key lock) | Linux test runs can't exercise them | The installer runs the full suite on the Windows PC before anything restarts |
| K-15 | Tideline shares the exchange account with the owner's own coins | Protected by the balance fence (D-026), but a hand sale of a coin Tideline holds puts that coin on hold | A separate exchange account |
| K-16 | Pause cancels resting buys only when it can reach Kraken | If Kraken is unreachable at that moment, a resting buy could still fill before the next pass | Pause retries every pass; the dashboard shows buys still on Kraken |
| K-17 | Paper → live mirroring | Paper and live are linked through the plan ledger | One versioned strategy definition feeding both |
| K-18 | Fill times of orders still open, and of orders recovered by client id | Only changes which position a fill joins when two orders of one coin fill between the same two passes | Read exact trade times and book every fill of a pass in one time-ordered step |
