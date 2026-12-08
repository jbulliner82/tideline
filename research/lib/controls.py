"""Date-matched controls. For an event (pair, date): the pool is every coin eligible on that date (universe.py), in the
same liquidity band, not signalling that date, and not the event's own coin. One draw per seed; seeds are fixed and
recorded with the result. A pool of fewer than 5 coins flags the event `thin_control`."""
import hashlib, random

import pandas as pd

THIN = 5


def pool(universe, pair, date, signalling=()):
    el = universe.eligible(date)
    if pair not in el.index:
        raise ValueError(f"{pair} is not eligible on {date}: an event must be in the universe")
    b = el.loc[pair, "band"]
    base = el.loc[pair, "base"]
    out = el[(el["band"] == b) & (el.index != pair) & (el["base"] != base) & ~el.index.isin(list(signalling))]
    return sorted(out.index)


def seeded_choice(pool_, pair, date, seed):
    """The registered tests' draw: one coin from a sorted pool, seeded by (seed, event coin, date). date as YYYY-MM-DD."""
    return random.Random(f"{seed}|{pair}|{date}").choice(pool_) if pool_ else None


def draw(universe, pair, date, seeds, signalling=()):
    """{'pool': [...], 'thin_control': bool, 'draws': {seed: pair}}. Same seeds -> same draws, always."""
    p = pool(universe, pair, date, signalling)
    return {"pool": p, "thin_control": len(p) < THIN, "draws": {s: seeded_choice(p, pair, date, s) for s in seeds}}


# ---------------------------------------------------------------------------------------------- R-14b (spec rev 2)
# One engine for research and (through a reviewed builder change) the shadow grader. Registered tests keep the controls
# written in their own files as primary; R-14b groups are reported beside them.
R14B_DRAWS = {"research": 200, "shadow": 50}


def r14b_seed(book, signal_id, group, i):
    """First 8 bytes of sha256(book|signal_id|group|draw_index), as an integer."""
    return int.from_bytes(hashlib.sha256(f"{book}|{signal_id}|{group}|{i}".encode()).digest()[:8], "big")


def r14b_groups(pair, sectors):
    """['same-sector', 'cross-sector'] when the signal coin has a sector, else ['sector-unaware']."""
    return ["same-sector", "cross-sector"] if sectors.get(pair) else ["sector-unaware"]


def r14b_pool(table, pair, group, sectors=None, signalling=()):
    """table: that decision time's eligible coins (index = pair; columns base, band, vol_tercile), point in time.
    Matching in priority order: band and volatility tercile; relax volatility first, then liquidity. Returns
    (pool, level) with level 'band+vol', 'band' or 'any band'."""
    sectors = sectors or {}
    own = set(sectors.get(pair, ()))
    base = table.loc[pair, "base"] if pair in table.index else None
    cand = table[(table.index != pair) & (table["base"] != base) & ~table.index.isin(list(signalling))]
    if group == "same-sector":
        cand = cand[[bool(own & set(sectors.get(c, ()))) for c in cand.index]]
    elif group == "cross-sector":
        cand = cand[[not (own & set(sectors.get(c, ()))) for c in cand.index]]
    b = table.loc[pair, "band"]
    vt = table.loc[pair, "vol_tercile"] if "vol_tercile" in table.columns else None
    levels = [("band+vol", (cand["band"] == b) & (cand["vol_tercile"] == vt)) if vt is not None else None,
              ("band", cand["band"] == b), ("any band", pd.Series(True, index=cand.index))]
    for lv in levels:
        if lv is None:
            continue
        name, mask = lv
        p = sorted(cand.index[mask.to_numpy()])
        if len(p) >= THIN or name == "any band":
            return p, name
    raise AssertionError("unreachable")


def r14b_draw(table, pair, signal_id, book="research", sectors=None, signalling=(), n=None):
    """{group: {'pool', 'level', 'thin_control', 'replacement', 'draws'}} for every R-14b group of this signal.
    Without replacement while the pool holds at least n coins, otherwise with replacement (recorded)."""
    n = n or R14B_DRAWS[book]
    out = {}
    for g in r14b_groups(pair, sectors or {}):
        p, level = r14b_pool(table, pair, g, sectors, signalling)
        rep = len(p) < n
        draws, left = [], list(p)
        for i in range(n):
            if not p:
                draws.append(None); continue
            src = p if rep else left
            k = r14b_seed(book, signal_id, g, i) % len(src)
            draws.append(src[k])
            if not rep:
                left.pop(k)
        out[g] = {"pool": p, "pool_size": len(p), "level": level, "thin_control": len(p) < THIN, "replacement": rep,
                  "draws": draws}
    return out
