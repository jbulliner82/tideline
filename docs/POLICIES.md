# Risk and trading policy (figure-free summary)

The project kept two policy files with the owner's real limits. They are not published. This summary keeps the
rules and the reasoning; every dollar figure in this repository (code defaults, tests, `config.example.json`) is
illustrative. Percentages below are strategy design, not account data.

## Hard limits, enforced in code before every order
Checked in `live.place_one` (the single gateway for every buy) and `autopilot.py`. Only the owner could change them;
an AI could only propose a change.

| Limit | Where |
|---|---|
| Total crypto budget | `config.json` → `live.budget_usd` |
| One order | `live.per_order_max_usd` |
| Buy-now orders per day | `live.per_day_max_usd` |
| One non-core coin in Claude's plan | `live.noncore_max_usd` |
| Momentum / theme per coin, and after adds | `autopilot.DEFAULTS` |
| Momentum / theme share of the budget (35% / 20%) | `autopilot.DEFAULTS` |
| Cash actually free on Kraken: never exceeded | checked per order, with local hold tracking |
| Circuit breaker: Tideline's coins down 20% from their high-water mark → no new buys (except the plan's core dip orders) until the owner resets it | `autopilot.check_breaker` |
| Plan coins: an allow-list | `live.allow` |
| Never traded: stablecoins, wrapped coins, coins scheduled for delisting | `autopilot.NOT_COINS`, guards |
| Margin, leverage, futures, shorting: never | spot orders only |

## Never
- Withdraw. The API key has no withdraw permission; setup refuses a key that can withdraw.
- Touch coins Tideline didn't buy (the owner's own coins shared the account).
- Have two sell orders covering the same coins at once.
- Send an order without first saving it as "sent" (so a crash can't cause a blind duplicate).
- Treat a timed-out order as failed: it is looked up by its client id first.
- Let news, web pages, social posts or any AI output place an order, change a setting or read a secret.
- Trade through a browser without the owner present.
- Put more money in because of a hindsight example (see [DECISIONS.md](DECISIONS.md) D-012).

## Books
Each way of buying is a **book** with a mode: `off`, `shadow` (signals logged at their price and graded; no money)
or `live`. Only the owner could move a book to `live`, and only after it passed the promotion test below.

1. **Claude's plan** (live once loaded; an investment decision, not a proven edge): the paper challenge's portfolio
   mirrored with real money: BTC/ETH/SOL as the core, small satellites, staged dip orders and a recovery trigger
   (a stop-buy that sweeps the unfilled dip orders' dollars into one buy). Stocks were manual steps. In AUTO mode,
   orders added to the plan later still wait for the owner's OK (D-019).
2. **Momentum** (shadow): at the daily close, a liquid coin (30-day median dollar volume ≥ $400k, ≥ 90 days of
   history, not BTC/ETH/SOL, not a stablecoin, not being delisted) closes at a new 20-day high, on ≥ 2.5× its 20-day
   median dollar volume, above its 50-day average. Point-in-time backtest: 590 trades, −5.2% average after costs,
   no better than random liquid coin-days (−5.4%). **No edge.** Kept in shadow because the forward record is free.
3. **News themes** (shadow): a theme (quantum, AI, privacy...) is hot when ≥ 8 recent headlines match its keywords
   and ≥ 3× its usual count; its coins qualify when the price clears the 5-day high on ≥ 2× normal volume and is no
   more than 1.6× that high. No evidence yet; the shadow log was building the history.
4. **Adding to winners** (off): buy more only as much as the locked-in profit pays for, at most twice. Only
   meaningful once a momentum or theme book is live.

## Exits (every position Tideline holds), in order of precedence
1. **Hard stop** resting on Kraken (works with the PC off): cost × (1 − min(1.6 × room, 45%)); moved up with the
   soft stop.
2. **Soft stop on the daily close**: room = 3 × the 14-day average daily range, kept between 10% and 35%.
3. **A third at +50%**.
4. **Break-even** once a close is ≥ cost × (1 + 1.5 × room): the soft stop is at least cost + 2%.
5. **Trailing**: the soft stop follows the highest close; the room halves after a parabolic run or within 3 days of a
   token unlock. Stops never move down.

Core coins of the plan get only a disaster stop 45% under cost. Any sale first takes the coin's hard stop off Kraken;
there are never two sells covering the same coins; after a sale the hard stop is re-placed for what's left.

## Promotion test (shadow → live), decided in advance
1. ≥ 30 graded signals at 30 days, at most one per coin per 7 days (independent).
2. Average 30-day return after a 1.2% round-trip cost > +3%, **and** better than BTC over the same windows, **and**
   better than a random liquid-coin control drawn from the point-in-time daily snapshots.
3. Still positive without its best two signals; no single coin more than a third of the profit.
4. A point-in-time test on Kraken's full downloadable history agrees (positive after costs in at least 2 of 3
   separate years).
5. When promoted: half size for the first 20 trades; back to shadow if live results trail the shadow average by more
   than 5 points over 20 trades, or the book loses 15% of its allocation.

No book ever passed it.

## Execution
Maker-first (post-only at the best price, repriced about every 90 s), then a capped quick order when patience runs
out. Momentum/theme never pay more than 5% / 3% above the signal. Stops are always quick orders. Dip orders stay
armed on the PC until the price is within 8%. Fees are read from Kraken every 6 hours.

## Emergency procedures
| Situation | Action |
|---|---|
| No new buys wanted | **Pause buying** (stops stay, exits keep working) |
| Unfilled buys should come off Kraken | **Cancel waiting buys** (stops stay) |
| A bug is placing wrong orders | **Emergency stop**: cancels every Tideline order, stop-losses too |
| The key may be leaked | Delete the API key on the exchange first, then `python live.py forget-key` |
| The PC dies | Positions keep their hard stops on Kraken; Tideline restarts within 5 minutes of the PC coming back |
