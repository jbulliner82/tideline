"""Trading costs. Fees: Kraken's tier on Dec 5, 2026: 0.40% maker, 0.80% taker.
Slippage per side, by cost class (ESTIMATE: to be calibrated from data/live_trades.csv once there are >= 20 live
fills): BTC/ETH 0.05%, SOL 0.10%, L3 0.15%, L2 0.35%, L1 0.70%. Maker fills (resting at a price) get no slippage.

Scenarios: low = maker entry and half slippage; base = taker entry, listed slippage; high = taker entry, 2x slippage.
Exits are whatever the rule says (stops and stop-outs taker, the +50% third maker)."""
FEE = {"maker": 0.004, "taker": 0.008}
SLIP = {"BTC/ETH": 0.0005, "SOL": 0.0010, "L3": 0.0015, "L2": 0.0035, "L1": 0.0070}
SLIP_MULT = {"low": 0.5, "base": 1.0, "high": 2.0}
SCENARIOS = ("low", "base", "high")


def cost_class(base, band):
    if base in ("BTC", "ETH"):
        return "BTC/ETH"
    if base == "SOL":
        return "SOL"
    if band not in ("L1", "L2", "L3"):
        raise ValueError(f"no cost class for {base} in band {band}")
    return band


def entry_exec(scenario):
    return "maker" if scenario == "low" else "taker"


def slip(cls, scenario, exec_):
    return 0.0 if exec_ == "maker" else SLIP[cls] * SLIP_MULT[scenario]


def buy_price(px, cls, scenario):
    """Effective cost of one unit bought at quoted px, fee included."""
    e = entry_exec(scenario)
    return px * (1 + slip(cls, scenario, e)) * (1 + FEE[e])


def sell_proceeds(px, cls, scenario, exec_="taker", extra_slip=0.0):
    """What one unit sold at quoted px brings in, after slippage and fee."""
    return px * (1 - slip(cls, scenario, exec_) - extra_slip) * (1 - FEE[exec_])


def round_trip(cls, scenario, exit_exec="taker"):
    """Fractional cost of buying and selling at the same quoted price."""
    return 1 - sell_proceeds(1.0, cls, scenario, exit_exec) / buy_price(1.0, cls, scenario)


def table():
    return {(c, s): round(round_trip(c, s) * 100, 3) for c in SLIP for s in SCENARIOS}
