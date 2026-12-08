"""F-001b Track 1: the registered rules run forward, deterministic (research record only: never places, sizes or
approves an order). Registration: hypotheses/F-001b_locked_forecasts.md. Boundary: hypotheses/SEGMENT_C_forward_boundary.md.

  fetch            public Kraken data: AssetPairs, then daily OHLC (interval 1440) for every USD spot pair, raw JSON
                   kept under data/research/track1/rest/<cutoff>/ with a manifest (url, sha256, fetched_at)
  run [YYYY-MM-DD] one information cutoff (00:00 UTC of that date; default: the latest one). Reads only the bars
                   that closed before it, and only the trailing window the rules need (WINDOW_DAYS). Writes
                   research/forecasts/track1/<date>/: signals.csv (eligibility, H-012/H-013 scores and ranks, H-001R
                   breakout flag), regime.json (BTC vs its 200-day average, H-014), and on a Monday decisions.json
                   (the H-012 and H-013 weekly books' sells and buys). Never overwrites a written cutoff.
  book             replays the weekly books from the first cutoff with the stored bars: fills at Monday's open, hard
                   stops, weekly values, benchmarks (liquid-alt equal weight, BTC), at `base` and `tier3`. Grades at
                   7 and 30 days once the bars exist. R-14b control grades wait (boundary rule 4).

Data: public Kraken REST only (no key, nothing from data\\ outside data\\research\\, no trader record)."""
import datetime as dt, hashlib, json, math, os, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
sys.path.insert(0, ROOT)

RAW = os.path.join(ROOT, "data", "research", "track1", "rest")
OUT = os.path.join(HERE, "forecasts", "track1")
UA = {"User-Agent": "research-fetch/1.0"}
API = "https://api.kraken.com/0/public/"
DAY = 86400
FIRST_CUTOFF = "2026-12-07"            # Track 1's first information cutoff (00:00 UTC); segment C ends the day before
WINDOW_DAYS = 200                      # longest trailing window a rule needs (H-013 SMA-200, H-014 BTC 200-day average)
BOOK_START = 4900.0                    # H-012: 35% of the example budget ($14,000)


def read_bytes(path):
    with open(path, "rb") as fh:
        return fh.read()


def write_json(path, obj):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(obj, fh, indent=1)


def rel(path):
    try:
        return os.path.relpath(path, ROOT).replace("\\", "/")
    except ValueError:                                                # another drive (tests)
        return os.path.abspath(path)


def now():
    return dt.datetime.now(dt.timezone.utc)


def iso(t):
    return t.isoformat(timespec="seconds")


def latest_cutoff(t=None):
    t = t or now()
    return t.replace(hour=0, minute=0, second=0, microsecond=0)


def get(url, timeout=60, tries=4):
    err = None
    for a in range(tries):
        try:
            body = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()
            j = json.loads(body)
            if j.get("error"):
                raise ValueError(f"{url}: {j['error']}")
            return body
        except Exception as e:                                        # noqa: BLE001 (retried, then raised)
            err = e
            time.sleep(5 * (a + 1))
    raise err


# ------------------------------------------------------------------ fetch
def usd_spot_pairs(assetpairs_json):
    """altnames of USD-quoted spot pairs, from AssetPairs' wsname (BASE/USD). Dark-pool (.d) pairs are skipped."""
    from lib import symbols
    out = []
    for k, v in json.loads(assetpairs_json)["result"].items():
        ws = v.get("wsname") or ""
        if "/" not in ws or k.endswith(".d") or v.get("altname", "").endswith(".d"):
            continue
        b, q = ws.split("/", 1)
        if symbols.normalize(q) == "USD":
            out.append(v["altname"])
    return sorted(set(out))


def fetch(pause=1.5):
    cut = latest_cutoff()
    d = os.path.join(RAW, cut.strftime("%Y-%m-%d"))
    os.makedirs(d, exist_ok=True)
    man = os.path.join(d, "manifest.jsonl")
    done = set()
    if os.path.exists(man):
        with open(man, encoding="utf-8") as fh:
            done = {json.loads(l)["file"] for l in fh if l.strip()}

    def keep(name, url, body, mf):
        with open(os.path.join(d, name), "wb") as fh:
            fh.write(body)
        mf.write(json.dumps({"file": name, "url": url, "sha256": hashlib.sha256(body).hexdigest(),
                             "bytes": len(body), "fetched_at": iso(now())}) + "\n")
        mf.flush()

    with open(man, "a", encoding="utf-8", newline="\n") as mf:
        if "AssetPairs.json" not in done:
            url = API + "AssetPairs"
            keep("AssetPairs.json", url, get(url), mf)
        pairs = usd_spot_pairs(read_bytes(os.path.join(d, "AssetPairs.json")))
        failed = []
        for n, p in enumerate(pairs):
            name = f"{p}.json"
            if name in done:
                continue
            url = API + f"OHLC?pair={p}&interval=1440"
            try:
                keep(name, url, get(url), mf)
            except Exception as e:                                    # noqa: BLE001 (recorded, run continues)
                failed.append((p, f"{type(e).__name__}: {e}"[:200]))
            time.sleep(pause)
            if n % 50 == 0:
                print(f"{iso(now())} {n}/{len(pairs)}", flush=True)
    with open(os.path.join(d, "fetch_log.jsonl"), "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps({"finished_at": iso(now()), "pairs": len(pairs), "failed": failed}) + "\n")
    print(json.dumps({"dir": d, "pairs": len(pairs), "failed": len(failed)}))


# ------------------------------------------------------------------ load one cutoff's trailing window
READ_DAYS = WINDOW_DAYS + 3            # + the 3 days a missing close may be carried forward (provenance.ret_feature)
FULL_DAYS = 800                        # every bar the snapshot holds (REST returns 720): only for the binds check
H013_L = (3, 5, 10, 20, 50, 100, 200)
H013_MIN = 5


def to_ts(date):
    import pandas as pd
    t = pd.Timestamp(date)
    t = t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")
    return int(t.normalize().timestamp())


def snapshot_for(cut_ts, raw=RAW):
    """The earliest snapshot whose every file was fetched after the cutoff (so the cutoff's last bar was complete)."""
    for name in sorted(os.listdir(raw)) if os.path.isdir(raw) else []:
        man = os.path.join(raw, name, "manifest.jsonl")
        if not os.path.isfile(man):
            continue
        with open(man, encoding="utf-8") as fh:
            rows = [json.loads(l) for l in fh if l.strip()]
        if rows and min(dt.datetime.fromisoformat(r["fetched_at"]).timestamp() for r in rows) > cut_ts:
            return os.path.join(raw, name), rows
    raise FileNotFoundError(f"no snapshot fetched after {dt.datetime.fromtimestamp(cut_ts, dt.timezone.utc)}")


def load_window(cut_ts, snap_dir, manifest, read_days=READ_DAYS):
    """Daily bars that closed before the cutoff and opened within read_days of it, as data.load's frame. Every file
    is checked against its manifest hash. Bars outside the window are never put in the frame."""
    import pandas as pd
    lo = cut_ts - read_days * DAY
    rows = []
    for r in manifest:
        f = r["file"]
        if f == "AssetPairs.json" or not f.endswith(".json"):
            continue
        body = read_bytes(os.path.join(snap_dir, f))
        if hashlib.sha256(body).hexdigest() != r["sha256"]:
            raise ValueError(f"{f}: sha256 differs from the manifest")
        res = json.loads(body)["result"]
        keys = [k for k in res if k != "last"]
        if len(keys) != 1:
            raise ValueError(f"{f}: result keys {keys}")
        pair = f[:-5]
        for b in res[keys[0]]:
            t = int(b[0])
            if lo <= t and t + DAY <= cut_ts:
                rows.append((pair, t, float(b[1]), float(b[2]), float(b[3]), float(b[4]), float(b[6]), int(b[7])))
    df = pd.DataFrame(rows, columns=["pair", "ts", "o", "h", "l", "c", "v", "trades"])
    df = df.sort_values(["pair", "ts"], kind="stable").reset_index(drop=True)
    df["dv"] = df["c"] * df["v"]
    df["available_at"] = df["ts"] + DAY
    if len(df) and (df["available_at"].max() > cut_ts or df["ts"].min() < lo):
        raise AssertionError("a bar outside the window got in")
    return df


# ------------------------------------------------------------------ the registered signals at one cutoff
def h013_parts(close, cav, cut_ts, row, eligible):
    """H-013's seven parts at one signal row: x_L = close / SMA_L(close) for L in H013_L (closes carried forward at
    most 3 days), each ranked across the eligible coins and scaled to [-0.5, 0.5]. The score is their mean where at
    least H013_MIN exist. The ONE definition: the segment A confirmatory H-013 script must import and call this
    function (Research Lab, Track 1 interpretation #2), so segment A and the forward record use the same SMA and score.
    close/cav: provenance.panel output (days x pairs). Returns a DataFrame (eligible pairs x L)."""
    import pandas as pd
    from lib import provenance as PV
    c = close.ffill(limit=3)
    parts = {}
    for L in H013_L:
        x = c / c.rolling(L, min_periods=L).mean()
        f = PV.Feature(x, PV.window_available(cav, -(L - 1), 0).where(x.notna()), name=f"h013_x{L}")
        v = f.at(cut_ts, row).reindex(eligible).dropna()
        n = len(v)
        parts[L] = ((v.rank(method="average") - 1) / (n - 1) - 0.5) if n > 1 else v * 0.0
    return pd.DataFrame(parts).reindex(eligible)


def breakout_window_binds(daily, full, pairs, need):
    """Coins whose breakout minimum (`need` bars, autopilot.breakout) fails on the READ_DAYS window but would pass on
    the snapshot's full history up to the cutoff: the window alone would block their flag. Logged per cutoff
    (Research Lab, Track 1 interpretation #1); expected to be none."""
    nw, nf = daily.groupby("pair").size(), full.groupby("pair").size()
    out = []
    for p in sorted(pairs):
        a, b = int(nw.get(p, 0)), int(nf.get(p, 0))
        if a < need <= b:
            out.append({"pair": p, "bars_in_window": a, "bars_in_snapshot": b})
    return out


def signals(daily, cut_ts, assetpairs):
    """(table, regime) at the cutoff. table: one row per USD candidate (universe.Universe.table) plus vol tercile,
    H-012 score/rank, H-013 score/rank, H-001R breakout flag; scores and ranks only for eligible coins."""
    import numpy as np, pandas as pd
    import autopilot as A
    from lib import provenance as PV, regime as R, symbols, universe as U
    S = dict(A.DEFAULTS)
    cut = pd.Timestamp(cut_ts, unit="s", tz="UTC")
    row = cut - pd.Timedelta(days=1)                                   # the signal bar (dated the day before)
    mapper = symbols.Mapper(sorted(daily["pair"].unique()), assetpairs=assetpairs)
    u = U.Universe(daily, mapper)
    t = u.table(cut)
    days = pd.date_range(pd.Timestamp(int(daily["ts"].min()), unit="s", tz="UTC"), row, freq="D")
    close, cav = PV.panel(daily[daily["pair"].isin(t.index)], "c", index=days)
    close, cav = close.reindex(columns=t.index), cav.reindex(columns=t.index)
    el = t.index[t["eligible"]]
    # 30-day realized volatility tercile among the eligible (panel.Panel's rule), for later control matching
    ret = close.ffill().pct_change(fill_method=None).where(close.notna())
    vol = ret.rolling(30, min_periods=20).std().loc[row, el]
    ok = vol.dropna()
    pr = ok.rank(pct=True, method="average")
    t["vol_tercile"] = pd.Series(np.where(pr <= 1 / 3, 0, np.where(pr <= 2 / 3, 1, 2)), index=ok.index).reindex(t.index)
    # H-012: 21-day return to the signal close (provenance guard: raises if any input closed after the cutoff)
    h12 = PV.ret_feature(close, cav, 21, name="h012_ret21").at(cut_ts, row)
    t["h012_score"] = h12.where(t["eligible"])
    # H-013: x_L = close / SMA_L(close); ranks across the eligible coins scaled to [-0.5, 0.5]; mean of >= 5 of 7
    pt = h013_parts(close, cav, cut_ts, row, el)
    t["h013_n"] = pt.notna().sum(1).reindex(t.index)
    t["h013_score"] = pt.mean(1).where(pt.notna().sum(1) >= H013_MIN).reindex(t.index)
    pairs_order = {p: k for k, p in enumerate(sorted(t.index))}       # ties: pair order, as weekly.WeeklyEngine
    for name in ("h012", "h013"):
        s = t[f"{name}_score"].dropna()
        order = sorted(s.index, key=lambda p: (-s[p], pairs_order[p]))
        t[f"{name}_rank"] = pd.Series({p: k + 1 for k, p in enumerate(order)}).reindex(t.index)
    # H-001R: the live breakout rule on the bars up to the signal bar, for coins eligible at the cutoff
    flags = {}
    for p in el:
        g = daily[daily["pair"] == p]
        bars = [{"ts": int(r.ts), "o": r.o, "h": r.h, "l": r.l, "c": r.c, "v": r.v, "dv": r.dv} for r in g.itertuples()]
        if not bars or bars[-1]["ts"] != int(row.timestamp()):
            flags[p] = (False, None, None)                             # no bar on the signal day: no signal
            continue
        b = A.breakout(bars, S)
        flags[p] = (bool(b), b["surge"] if b else None, b["room"] if b else None)
    t["breakout"] = pd.Series({p: v[0] for p, v in flags.items()}).reindex(t.index)
    t["breakout_surge"] = pd.Series({p: v[1] for p, v in flags.items()}, dtype=float).reindex(t.index)
    last = daily.groupby("pair")["ts"].max()
    t["last_bar"] = last.reindex(t.index).map(lambda x: pd.Timestamp(int(x), unit="s", tz="UTC").strftime("%Y-%m-%d")
                                              if pd.notna(x) else "")
    # H-014: BTC's close vs its 200-day simple average, both from bars up to the signal close
    btc = daily[daily["pair"] == "XBTUSD"]
    rg = R.Regime(btc).frame.loc[cut]
    regime = {"btc_pair": "XBTUSD", "signal_close_date": row.strftime("%Y-%m-%d"),
              "btc_close": float(rg["prev_close"]), "btc_sma200": None if pd.isna(rg["sma200"]) else float(rg["sma200"]),
              "above_200": None if pd.isna(rg["sma200"]) else bool(rg["above_200"]),
              "btc_bars_used": int(len(btc))}
    keep = ["base", "eligible", "band", "age_days", "bars_90", "stable_like", "vol_tercile", "h012_score", "h012_rank",
            "h013_n", "h013_score", "h013_rank", "breakout", "breakout_surge", "last_bar"]
    return t[keep].sort_index(), regime


# ------------------------------------------------------------------ weekly books (H-012 / H-013 rule, weekly.py's)
def decide(table, score_col, held):
    """One Monday's decision for one book, exactly weekly.WeeklyEngine's: N = eligible coins with a score; N < 15 ->
    cash; K = ceil(N/5) in [3, 10]; keep a held coin while eligible with rank <= 0.4 N; buy the best ranked not held
    until K are held. Returns a dict of lists (pairs)."""
    s = table.loc[table["eligible"] & table[score_col].notna(), score_col.replace("score", "rank")].sort_values()
    order = list(s.index)
    N = len(order)
    rank = {p: k + 1 for k, p in enumerate(order)}
    cash = N < 15
    K = 0 if cash else min(10, max(3, math.ceil(N / 5)))
    keep = [] if cash else [p for p in held if bool(table["eligible"].get(p, False)) and rank.get(p, 10**9) <= 0.4 * N]
    sells = [p for p in held if p not in keep]
    buys = []
    if not cash:
        for p in order:
            if len(keep) + len(buys) >= K:
                break
            if p not in keep:
                buys.append(p)
    return {"N": N, "K": K, "cash_week": cash, "held_before": list(held), "keep": keep, "sells": sells, "buys": buys,
            "top_quintile": order[:math.ceil(N / 5)] if N else []}


def hard_stop(bars, k):
    """weekly.WeeklyEngine.stop for a position bought at bars[k]'s open: (hard level, stop index or None, fill, gap)."""
    import autopilot as A
    S = dict(A.DEFAULTS)
    rm = A.room(bars[max(0, k - 20):k], S)
    entry = bars[k]["o"]
    hard = entry * (1 - min(S["hard_mult"] * rm, S["hard_max"]))
    for kk in range(k, len(bars)):
        b = bars[kk]
        if kk > k and b["o"] <= hard:
            return hard, kk, b["o"], True
        if b["l"] <= hard:
            return hard, kk, hard, False
    return hard, None, None, False


def held_before(monday_ts, books_decisions, bars_by_pair):
    """Coins each book holds entering this Monday: replay of the stored decisions (fills at each Monday's open; a
    coin with no bar at that open is a missed fill; the hard stop from the entry day; kept coins keep their entry)."""
    held = {}
    for book, decs in books_decisions.items():
        pos = {}                                                       # pair -> entry Monday ts
        for m_ts, d in sorted(decs.items()):
            if m_ts >= monday_ts:
                break
            for p in d["sells"]:
                pos.pop(p, None)
            for p in d["buys"]:
                bars = bars_by_pair.get(p, [])
                if any(b["ts"] == m_ts for b in bars):
                    pos[p] = m_ts
            for p in list(pos):                                        # stops through the day before this Monday
                bars = bars_by_pair.get(p, [])
                k = next(i for i, b in enumerate(bars) if b["ts"] == pos[p])
                _, kk, _, _ = hard_stop([b for b in bars if b["ts"] < monday_ts], k)
                if kk is not None:
                    pos.pop(p)
        held[book] = sorted(pos, key=lambda p: (pos[p], p))
    return held


def git_head():
    import subprocess
    try:
        return subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    except OSError:
        return ""


def run(date=None, out=OUT, raw=RAW):
    import pandas as pd
    from lib import symbols
    t0 = now()
    cut = pd.Timestamp(date, tz="UTC") if date else pd.Timestamp(latest_cutoff(t0))
    cut_ts = int(cut.timestamp())
    if cut_ts < to_ts(FIRST_CUTOFF):
        raise ValueError(f"no Track 1 decision is dated before the first cutoff {FIRST_CUTOFF} (boundary rule 2)")
    d = os.path.join(out, cut.strftime("%Y-%m-%d"))
    if os.path.exists(d):
        raise FileExistsError(f"{d} exists: a written cutoff is never overwritten")
    snap, man = snapshot_for(cut_ts, raw)
    ap = symbols.load_assetpairs(os.path.join(snap, "AssetPairs.json"))
    daily = load_window(cut_ts, snap, man)
    table, regime = signals(daily, cut_ts, ap)
    import autopilot as A
    need = max(60, A.DEFAULTS["mom_min_days"])                         # autopilot.breakout's minimum history
    full = load_window(cut_ts, snap, man, read_days=FULL_DAYS)
    binds = breakout_window_binds(daily, full, table.index, need)
    for b in binds:
        b["eligible"] = bool(table.loc[b["pair"], "eligible"])
    files = {}
    os.makedirs(d)
    table.to_csv(os.path.join(d, "signals.csv"), float_format="%.10g", lineterminator="\n")
    write_json(os.path.join(d, "regime.json"), regime)
    if cut.weekday() == 0:
        prior = {}
        for name in sorted(os.listdir(out)):
            f = os.path.join(out, name, "decisions.json")
            if name < cut.strftime("%Y-%m-%d") and os.path.isfile(f):
                dj = json.loads(read_bytes(f))
                for book in ("H-012", "H-013"):
                    prior.setdefault(book, {})[to_ts(name)] = dj["books"][book]
        bars_by_pair = {}
        if prior:                                                      # forward bars since the first cutoff
            fwd = load_window(cut_ts, snap, man, read_days=(cut_ts - to_ts(FIRST_CUTOFF)) // DAY + 21)
            for p, g in fwd.groupby("pair"):
                bars_by_pair[p] = [{"ts": int(r.ts), "o": r.o, "h": r.h, "l": r.l, "c": r.c} for r in g.itertuples()]
        held = held_before(cut_ts, prior, bars_by_pair) if prior else {"H-012": [], "H-013": []}
        for book, decs in prior.items():                               # the replay must reproduce every stored decision
            for m_ts, dd in decs.items():
                again = held_before(m_ts, {book: decs}, bars_by_pair)[book]
                if sorted(again) != sorted(dd["held_before"]):
                    raise AssertionError(f"{book} {m_ts}: replayed holdings {again} differ from stored {dd['held_before']}")
        dec = {"monday": cut.strftime("%Y-%m-%d"), "fill": "each Monday's open (the bar dated that Monday); "
               "a coin with no bar at that open is not bought", "book_start_usd": BOOK_START,
               "books": {"H-012": decide(table, "h012_score", held["H-012"]),
                         "H-013": decide(table, "h013_score", held["H-013"])}}
        write_json(os.path.join(d, "decisions.json"), dec)
    t1 = now()
    for f in sorted(os.listdir(d)):
        files[f] = hashlib.sha256(read_bytes(os.path.join(d, f))).hexdigest()
    meta = {"cutoff_utc": iso(cut.to_pydatetime()), "computed_at_utc": iso(t1), "started_at_utc": iso(t0),
            "late": (t1.timestamp() - cut_ts) > DAY,
            "segment_C": f"2026-04-01 to {(pd.Timestamp(FIRST_CUTOFF) - pd.Timedelta(days=1)).date()} (boundary rule 1); "
                         f"bars dated {FIRST_CUTOFF} on are forward data",
            "snapshot": rel(snap),
            "snapshot_manifest_sha256": hashlib.sha256(read_bytes(os.path.join(snap, "manifest.jsonl"))).hexdigest(),
            "window": {"read_days": READ_DAYS, "first_bar": pd.Timestamp(int(daily["ts"].min()), unit="s").strftime("%Y-%m-%d"),
                       "last_bar": pd.Timestamp(int(daily["ts"].max()), unit="s").strftime("%Y-%m-%d"),
                       "pairs_with_bars": int(daily["pair"].nunique()), "bars": int(len(daily))},
            "eligible": int(table["eligible"].sum()), "regime_above_200": regime["above_200"],
            "breakouts": int(table["breakout"].fillna(False).sum()),
            "breakout_window_binds": {"min_bars": need, "read_days": READ_DAYS, "full_read_days": FULL_DAYS,
                                      "count": len(binds), "coins": binds},
            "script_sha256": hashlib.sha256(read_bytes(os.path.abspath(__file__))).hexdigest(),
            "git_head": git_head(), "files": files,
            "not_yet": ["attention ratios (no data yet)", "R-14b control grades (boundary rule 4)",
                        "7- and 30-day grades (computed by `book` once the bars exist)"]}
    write_json(os.path.join(d, "run.json"), meta)
    print(json.dumps({k: meta[k] for k in ("cutoff_utc", "computed_at_utc", "late", "eligible", "regime_above_200",
                                           "breakouts")}))
    return d


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "fetch":
        fetch()
    elif a and a[0] == "run":
        run(a[1] if len(a) > 1 else None)
    else:
        print(__doc__)
