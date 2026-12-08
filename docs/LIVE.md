# The live engine on Kraken (how it worked)

Tideline traded a Kraken spot account by following **Claude's plan** from the paper challenge, and protected every
coin it held with automatic exits. Stock orders couldn't go through Kraken's API, so they appeared as manual steps.

The autopilot's buy rules (momentum, news themes, adding to winners) had **no proven edge**: tested without
hindsight, momentum breakouts lost about 5% a trade, the same as buying random coins. So those rules ran in
**shadow mode**: every signal logged at its price and graded after 1, 7 and 30 days against BTC, with no money
moving. See [POLICIES.md](POLICIES.md) for the promotion test.

## Modes
- **APPROVE**: every new buy waits for the owner's **OK** on the dashboard.
- **AUTO**: Tideline buys and sells on its own inside the hard limits. Switched on only by typing `AUTO`;
  **Back to APPROVE** or **Stop everything** switch it off.

In both modes, sales that protect money (stops, the +50% third) always happen on their own.

## One-time setup
1. Make a Kraken API key named `Tideline`, with its own 2FA option off (the engine can't type a code), and tick only:
   Query Funds; Query Open Orders & Trades; Query Closed Orders & Trades; Create & Modify Orders; Cancel/Close Orders.
   Never Withdraw Funds or Deposit Funds.
2. Run `LIVE_SETUP.cmd` (not published) and paste the key there, never into a chat. Setup refuses any key that can
   withdraw and stores it encrypted with Windows DPAPI for the current Windows account.
3. On the dashboard: run the small test order, then **Load Claude's plan**, then optionally **Switch AUTO on**.

## How it bought
- **Claude's plan**: catch-up buys for what the paper challenge held, dip orders, and the recovery trigger.
- **Momentum (shadow)**: new 20-day closing high, on 2.5× normal volume, above the 50-day average; checked daily.
- **News themes (shadow)**: a hot theme plus its coin breaking its 5-day high on twice its normal volume; hourly.
- **Adding to winners (off)**.

Most orders rested on the order book as **maker** orders (half the taker fee, no paying across the spread),
followed the price, and after a while the rest went out as a quick order with a price cap. Dip orders stayed armed on
the PC and went to Kraken only when the price came within 8%, so they didn't tie up cash.

## How it sold
Room = 3 × the coin's average daily range, kept between 10% and 35%. A **soft stop** on the daily close; a **hard
stop** resting on Kraken at 1.6 × the room (at most 45% down) that works with the PC off; **break-even** once well up;
a **trailing** stop that never moves down; **a third sold at +50%**. Core coins of the plan only had a 45% disaster
stop. After selling a coin, no re-buy for 5 days.

**Circuit breaker:** if Tideline's coins fell 20% from their high-water mark, new buys stopped until the owner pressed
Reset. Exits kept working.

## The buttons
- **Switch AUTO on / Back to APPROVE.**
- **Pause buying**: no buy can fill; resting buys come off Kraken and go back on at resume. Stops stay.
- **Cancel waiting buys**: unfilled buys come off Kraken for good. Stops stay.
- **Emergency stop**: for a bug or a leaked key only. Cancels every Tideline order on Kraken, stop-losses too, and
  goes back to APPROVE. Durable: saved first, retried every pass until nothing is open.
- **Reset** (circuit breaker).
- **Phone alerts** through the free ntfy app, on a randomly generated private topic.
- **Trade log**: every fill in a CSV, rebuilt from a permanent fill journal (for taxes).

## What it never did
- Withdraw money (the key couldn't).
- Touch coins it didn't buy: it tracked its own coins, fenced the owner's coins off by balance, and never had two sell
  orders out for the same coins.
- Use margin or leverage.

## Commands
```
python live.py status
python live.py mode auto | approve
python live.py approve all        (or: approve ID ID ...)
python live.py reject ID
python live.py pause | resume | cancel-buys | kill
python live.py reset-breaker
python live.py alerts on | off
python live.py scan               (the momentum scan, now)
python live.py news               (which themes are hot, now)
python live.py sync
python live.py forget-key
```
