"""Daily manifest (R-13b runtime contract §7a and §7c), labelled self-reported: manifests\\YYYY-MM-DD.json, written
after the day ends (after 02:00 UTC, when the next day's T00 files are complete).

- files: every file the collector wrote for that day (raw hours by arrival, selection, first-seen log), bytes, sha256.
- trades: per symbol, the DISTINCT trade_ids whose own timestamp falls on that UTC day, read from that day's raw trade
  files plus the next day's T00 file (late arrivals): first, last, count, expected (last - first + 1), missing ranges.
- book: snapshots, updates, checksum passes and mismatches, re-verified from the raw book frames.
- completeness: symbols selected (C0) vs symbols with trade or book data; seconds connected per channel out of 86,400;
  reconnects, resyncs and malformed frames; gap minutes from gaps.csv, clipped to the day.
- scheduled: expected vs actual counts for every scheduled observation (AssetPairs 96, SystemStatus 288, clock 144,
  each source 86,400 / poll seconds, futures tickers 288 per contract, the C0 selection 1).
- timestamps: first and last exchange, arrival and ingestion times; ingestion lag p50, p99 and max (to 3 significant
  figures); the clock file's offset range, largest uncertainty and discontinuities.
- provenance: per source and REST kind, its URL and host, HTTP status counts, ETags and Last-Modified values seen,
  response hashes; per WebSocket connection, the endpoint, Kraken's connection id and API version, and the day's
  subscription acknowledgements (refused ones listed).
- raw_damage, malformed, gaps.
Every count is read from the files on disk, not from the process's memory, so a restart mid-day changes nothing."""
import csv, datetime as dt, hashlib, json, os

import tlc_book
from tlc_raw import iter_records

MAX_RANGES = 200
MAX_LIST = 50
WS_ENDPOINT = "wss://ws.kraken.com/v2"
WS_CHANNELS = ("trade", "book", "status", "heartbeat", "instrument", "control", "other", "malformed")
DAY_S = 86400


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def _day_files(root, day):
    """(relative path, absolute path) of every file written for that day."""
    out = []
    raw = os.path.join(root.root, "raw")
    for ch in sorted(os.listdir(raw)) if os.path.isdir(raw) else []:
        d = os.path.join(raw, ch)
        for f in sorted(os.listdir(d)):
            if f.startswith(day + "T") and f.endswith(".jsonl.gz"):
                out.append((f"raw/{ch}/{f}", os.path.join(d, f)))
    for folder, name in (("selection", f"{day}.json"), ("firstseen", f"{day}.jsonl"), ("health/clock", f"{day}.jsonl")):
        p = os.path.join(root.root, folder, name)
        if os.path.isfile(p):
            out.append((f"{folder}/{name}", p))
    return out


def _channel_files(root, channel, day, plus_next_t00=False):
    d = os.path.join(root.root, "raw", channel)
    if not os.path.isdir(d):
        return []
    nxt = (dt.date.fromisoformat(day) + dt.timedelta(days=1)).isoformat()
    return [os.path.join(d, f) for f in sorted(os.listdir(d))
            if f.startswith(day + "T") or (plus_next_t00 and f == f"{nxt}T00.jsonl.gz")]


def _ranges(ids):
    """Missing ranges between consecutive sorted distinct ids."""
    out, n = [], 0
    for a, b in zip(ids, ids[1:]):
        if b > a + 1:
            n += 1
            if len(out) < MAX_RANGES:
                out.append([a + 1, b - 1])
    return out, n


def _sig3(x):
    return float(f"{x:.3g}") if x > 0 else 0.0


def _percentile(hist, q):
    n = sum(hist.values())
    if not n:
        return None
    k, acc = q * (n - 1), 0
    for v in sorted(hist):
        acc += hist[v]
        if acc > k:
            return v
    return max(hist)


def _iso(ns):
    return dt.datetime.fromtimestamp(ns / 1e9, dt.timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _parse_iso(s):
    try:
        return dt.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


class _MinMax:
    def __init__(self):
        self.lo = self.hi = None

    def add(self, v):
        if v is None:
            return
        self.lo = v if self.lo is None or v < self.lo else self.lo
        self.hi = v if self.hi is None or v > self.hi else self.hi

    def out(self, fmt=lambda v: v):
        return {"first": fmt(self.lo) if self.lo is not None else None,
                "last": fmt(self.hi) if self.hi is not None else None}


def build(root, day, sources=(), rest_kinds=("assetpairs", "systemstatus")):
    """The manifest dict for `day` (YYYY-MM-DD). sources: the sources.csv rows; rest_kinds: the REST kinds polled."""
    d0 = dt.datetime.fromisoformat(day).replace(tzinfo=dt.timezone.utc).timestamp()
    d0_ns, d1_ns = int(d0 * 1e9), int((d0 + DAY_S) * 1e9)
    files = [{"path": rel, "bytes": os.path.getsize(p), "sha256": sha_file(p)} for rel, p in _day_files(root, day)]
    damage = {"members": 0, "bad_members": 0, "bad_lines": 0, "cut_lines": 0}
    ids, malformed = {}, {}
    book = {"snapshots": 0, "updates": 0, "checksum_pass": 0, "checksum_mismatch": 0, "unchecked": 0}
    books, book_syms = {}, set()
    spans = {}                                             # (conn_id, channel) -> _MinMax of arrival_ns in the day
    arrival, ingestion, exchange = _MinMax(), _MinMax(), _MinMax()
    lag = {}                                               # ingestion lag in ms (3 significant figures) -> count
    frames = {}
    # every WebSocket channel of the day: spans, times, lags; then the trade and book specifics
    for ch in WS_CHANNELS:
        for p in _channel_files(root, ch, day, plus_next_t00=(ch == "trade")):
            in_day = os.path.basename(p).startswith(day + "T")
            for r in iter_records(p, damage):
                a, g = r.get("arrival_ns"), r.get("ingestion_ns")
                if in_day and isinstance(a, int):
                    frames[ch] = frames.get(ch, 0) + 1
                    spans.setdefault((str(r.get("conn_id")), ch), _MinMax()).add(min(max(a, d0_ns), d1_ns))
                    arrival.add(a)
                    if isinstance(g, int):
                        ingestion.add(g)
                        k = _sig3((g - a) / 1e6)
                        lag[k] = lag.get(k, 0) + 1
                if ch == "trade":
                    _trade(r, day, ids, malformed, exchange)
                elif ch == "book" and in_day:
                    _book(r, book, books, book_syms, malformed, exchange)
    trades = {}
    for sym, s in sorted(ids.items()):
        srt = sorted(s)
        rng, n = _ranges(srt)
        trades[sym] = {"first_trade_id": srt[0], "last_trade_id": srt[-1], "count": len(srt),
                       "expected": srt[-1] - srt[0] + 1, "missing_ranges": rng, "missing_range_count": n}
    control = _control(root, day, damage)
    gaps = _gaps(root, day, d0, d0 + DAY_S)
    connected = {}
    by_conn = {}
    for (conn, ch), mm in spans.items():
        connected[ch] = connected.get(ch, 0.0) + (mm.hi - mm.lo) / 1e9
        by_conn.setdefault(conn, _MinMax()).add(mm.lo)
        by_conn[conn].add(mm.hi)
    connected["any"] = sum((mm.hi - mm.lo) / 1e9 for mm in by_conn.values())
    selection = _selection(root, day)
    with_trades, with_book = set(ids), book_syms
    sel = selection.get("symbols") or []
    completeness = {
        "selection_file": bool(selection), "symbols_selected": len(sel),
        "symbols_with_trades": len(set(sel) & with_trades), "symbols_with_book": len(set(sel) & with_book),
        "selected_without_data": sorted(set(sel) - with_trades - with_book)[:MAX_LIST],
        "seconds_connected": {k: round(v, 3) for k, v in sorted(connected.items())}, "seconds_in_day": DAY_S,
        "frames": frames, "reconnects": gaps["by_reason"].get("reconnect", 0),
        "resyncs": gaps["by_reason"].get("resync", 0), "malformed_frames": frames.get("malformed", 0),
        "gap_minutes": gaps["minutes"]}
    polls = _polls(root, day, damage)
    scheduled = _scheduled(root, day, sources, rest_kinds, polls, damage, bool(selection))
    timestamps = {"exchange": exchange.out(_iso), "arrival": arrival.out(_iso), "ingestion": ingestion.out(_iso),
                  "ingestion_lag_ms": {"n": sum(lag.values()), "p50": _percentile(lag, 0.5),
                                       "p99": _percentile(lag, 0.99), "max": max(lag) if lag else None,
                                       "resolution": "3 significant figures"},
                  "clock": _clock(root, day)}
    provenance = {"rest": polls["provenance"],
                  "websocket": {"endpoint": WS_ENDPOINT, "connections": control["connections"],
                                "subscriptions": control["subscriptions"]}}
    return {"day": day, "self_reported": True, "built_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "files": files, "trades": trades, "book": book, "malformed": malformed, "raw_damage": damage,
            "completeness": completeness, "scheduled": scheduled, "timestamps": timestamps, "provenance": provenance,
            "subscriptions": control["subscriptions"], "connections": control["connections"],
            "gaps": {"count": gaps["count"], "by_reason": gaps["by_reason"]},
            "note": "Self-reported by the collector. Book checksums are re-verified from the raw frames; a book that "
                    "starts mid-day without a snapshot is counted as unchecked until its next snapshot. Times are the "
                    "collector's clock (see timestamps.clock). First-seen times bound our discovery only."}


def _trade(r, day, ids, malformed, exchange):
    try:
        m = json.loads(r.get("frame", ""))
    except ValueError:
        malformed["trade"] = malformed.get("trade", 0) + 1
        return
    if not isinstance(m, dict) or m.get("channel") != "trade":
        return
    for t in m.get("data") or []:
        try:
            ts = str(t["timestamp"])
            if ts[:10] == day:
                ids.setdefault(t["symbol"], set()).add(int(t["trade_id"]))
                v = _parse_iso(ts)
                exchange.add(int(v * 1e9) if v is not None else None)
        except (KeyError, TypeError, ValueError):
            malformed["trade"] = malformed.get("trade", 0) + 1


def _book(r, book, books, syms, malformed, exchange):
    try:
        m = tlc_book.parse(r.get("frame", ""))
    except ValueError:
        malformed["book"] = malformed.get("book", 0) + 1
        return
    if not isinstance(m, dict) or m.get("channel") != "book":
        return
    for d in m.get("data") or []:
        kind = m.get("type")
        book["snapshots" if kind == "snapshot" else "updates"] += 1
        try:
            ok, _, _ = books.setdefault((r.get("conn_id"), d["symbol"]), tlc_book.Book()).on_data(kind, d)
            syms.add(d["symbol"])
            if d.get("timestamp"):
                v = _parse_iso(d["timestamp"])
                exchange.add(int(v * 1e9) if v is not None else None)
        except (KeyError, TypeError, ValueError, ArithmeticError):
            malformed["book"] = malformed.get("book", 0) + 1
            continue
        book["unchecked" if ok is None else "checksum_pass" if ok else "checksum_mismatch"] += 1


def _control(root, day, damage):
    """Per-day counts from raw\\control (subscribe/unsubscribe acknowledgements, refused ones listed) and raw\\status
    (Kraken's connection ids and API versions), so the process keeps only a bounded list in memory (K-7)."""
    subs = {"acks": 0, "refused": 0, "refused_detail": []}
    conns = {}
    for folder in ("control", "status"):
        for p in _channel_files(root, folder, day):
            for r in iter_records(p, damage):
                try:
                    m = json.loads(r.get("frame", ""))
                except ValueError:
                    continue
                if not isinstance(m, dict):
                    continue
                if folder == "control":
                    subs["acks"] += 1
                    if m.get("method") == "subscribe" and m.get("success") is False:
                        subs["refused"] += 1
                        if len(subs["refused_detail"]) < MAX_RANGES:
                            res = m.get("result") if isinstance(m.get("result"), dict) else {}
                            subs["refused_detail"].append({"conn_id": r.get("conn_id"), "channel": res.get("channel"),
                                                           "symbol": res.get("symbol"), "error": str(m.get("error"))[:200]})
                else:
                    for x in m.get("data") or []:
                        if isinstance(x, dict) and x.get("connection_id") is not None:
                            conns.setdefault(str(x["connection_id"]), (r.get("conn_id"), x.get("api_version")))
    return {"subscriptions": subs, "connections": {"count": len(conns),
                                                   "ids": [{"connection_id": k, "conn_id": v[0], "api_version": v[1]}
                                                           for k, v in sorted(conns.items())][:MAX_RANGES]}}


def _gaps(root, day, t0, t1):
    rows = []
    gp = os.path.join(root.root, "manifests", "gaps.csv")
    if os.path.isfile(gp):
        with open(gp, encoding="utf-8", newline="") as f:
            rows = [g for g in csv.DictReader(f) if str(g.get("from", ""))[:10] == day or str(g.get("to", ""))[:10] == day]
    minutes, by_reason_min = 0.0, {}
    for g in rows:
        a, b = _parse_iso(g.get("from", "")), _parse_iso(g.get("to", ""))
        if a is None or b is None or b < a:
            continue
        m = max(0.0, min(b, t1) - max(a, t0)) / 60
        minutes += m
        by_reason_min[g.get("reason", "")] = by_reason_min.get(g.get("reason", ""), 0.0) + m
    return {"count": len(rows), "by_reason": _count(rows, "reason"),
            "minutes": {"total": round(minutes, 3), "by_reason": {k: round(v, 3) for k, v in sorted(by_reason_min.items())},
                        "note": "rows with both ends known; '*' rows (reconnects) count once for all symbols"}}


def _selection(root, day):
    p = os.path.join(root.root, "selection", f"{day}.json")
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _polls(root, day, damage):
    """REST poll records of the day (raw\\rest_polls): counts per kind (and per source), provenance."""
    counts, prov = {}, {}
    for p in _channel_files(root, "rest_polls", day):
        for r in iter_records(p, damage):
            try:
                m = json.loads(r.get("frame", ""))
            except ValueError:
                continue
            if not isinstance(m, dict):
                continue
            key = f"{m.get('kind')}:{m['name']}" if m.get("name") else str(m.get("kind"))
            c = counts.setdefault(key, {"ok": 0, "failed": 0})
            c["ok" if m.get("ok") else "failed"] += 1
            pv = prov.setdefault(key, {"url": m.get("url"), "host": m.get("host"), "status_counts": {}, "etags": [],
                                       "last_modified": [], "response_sha256": []})
            st = str(m.get("status"))
            pv["status_counts"][st] = pv["status_counts"].get(st, 0) + 1
            for field, val in (("etags", m.get("etag")), ("last_modified", m.get("last_modified")),
                               ("response_sha256", m.get("sha256"))):
                if val and val not in pv[field] and len(pv[field]) < MAX_LIST:
                    pv[field].append(val)
    return {"counts": counts, "provenance": prov}


def _scheduled(root, day, sources, rest_kinds, polls, damage, have_selection):
    c = polls["counts"]
    out = {}
    for kind, per in (("assetpairs", 900), ("systemstatus", 300), ("futures_tickers", 300)):
        if kind in rest_kinds:
            got = c.get(kind, {"ok": 0, "failed": 0})
            out[kind] = {"expected": DAY_S // per, "actual": got["ok"], "failed": got["failed"]}
    if "futures_tickers" in rest_kinds:
        out["futures_tickers"]["per_contract"] = _ticker_counts(root, day, damage)
        out["futures_tickers"]["expected_per_contract"] = DAY_S // 300
    for s in sources:
        got = c.get(f"feed:{s['name']}", {"ok": 0, "failed": 0})
        out[f"feed:{s['name']}"] = {"expected": DAY_S // int(s["poll_seconds"]), "actual": got["ok"],
                                    "failed": got["failed"]}
    clock = _clock(root, day)
    out["clock"] = {"expected": DAY_S // 600, "actual": clock["checks"], "ok": clock["ok"]}
    out["selection"] = {"expected": 1, "actual": int(have_selection)}
    return out


def _ticker_counts(root, day, damage):
    per = {}
    for p in _channel_files(root, "rest_futures_tickers", day):
        for r in iter_records(p, damage):
            try:
                j = json.loads(r.get("frame", ""))
            except ValueError:
                continue
            for x in (j.get("tickers") or []) if isinstance(j, dict) else []:
                if isinstance(x, dict) and x.get("symbol") and (x.get("tag") == "perpetual" or "fundingRate" in x):
                    per[x["symbol"]] = per.get(x["symbol"], 0) + 1
    return dict(sorted(per.items()))


def _clock(root, day):
    p = os.path.join(root.root, "health", "clock", f"{day}.jsonl")
    out = {"checks": 0, "ok": 0, "offset_min_s": None, "offset_max_s": None, "uncertainty_max_s": None,
           "discontinuities": 0}
    if not os.path.isfile(p):
        return out
    with open(p, encoding="ascii", errors="replace") as f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            out["checks"] += 1
            out["discontinuities"] += bool(r.get("discontinuity"))
            if r.get("ok"):
                out["ok"] += 1
                o, u = r.get("offset_s"), r.get("uncertainty_s")
                if isinstance(o, (int, float)):
                    out["offset_min_s"] = o if out["offset_min_s"] is None else min(out["offset_min_s"], o)
                    out["offset_max_s"] = o if out["offset_max_s"] is None else max(out["offset_max_s"], o)
                if isinstance(u, (int, float)):
                    out["uncertainty_max_s"] = u if out["uncertainty_max_s"] is None else max(out["uncertainty_max_s"], u)
    return out


def _count(rows, key):
    out = {}
    for r in rows:
        out[r.get(key, "")] = out.get(r.get(key, ""), 0) + 1
    return out


def write(root, guard, day, sources=(), rest_kinds=("assetpairs", "systemstatus")):
    """Build and write the day's manifest. Returns its path, or None if the guard refused or the write failed
    (K-2: an OSError, from reading the raw files or writing, is recorded by the guard and the collector keeps going)."""
    def go():
        m = build(root, day, sources, rest_kinds)
        body = (json.dumps(m, indent=1, sort_keys=True) + "\n").encode("utf-8")
        if not guard.allow_write(len(body)):
            return None
        p = root.path("manifests", f"{day}.json")
        part = root.path("manifests", f".{day}.json.partial")
        with open(part, "wb") as f:
            f.write(body)
        os.replace(part, p)
        guard.wrote(len(body))
        return p
    return guard.attempt("manifest", go)
