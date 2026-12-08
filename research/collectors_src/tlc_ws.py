"""C1: Kraken spot WebSocket v2, public channels `trade` and `book` (depth 10). Kraken docs read 2026-12-07:
wss://ws.kraken.com/v2; subscribe {"method": "subscribe", "params": {"channel": "book", "symbol": [...], "depth": 10,
"snapshot": true}}; book frames {"channel": "book", "type": "snapshot"|"update", "data": [{symbol, bids, asks,
checksum, timestamp}]}.

Raw first: every frame goes to the raw writer before anything parses it. Then:
- trade: trade_id jumps -> gaps.csv;
- book: the checksum of every snapshot and update is verified; a mismatch writes a resync marker, unsubscribes and
  resubscribes that symbol, and the time until its new snapshot is a gap;
- status: Kraken's connection id and API version are kept (the last 1,000; the manifest counts them per day);
- control: subscribe acknowledgements; a refused one (success false) is counted for /fail and status.json;
- a frame that isn't JSON is stored in raw\\malformed and counted.
At the start of each UTC day the book is resubscribed for every symbol (unsubscribe, then subscribe with a snapshot),
so each day's files start with a snapshot (code check K-5); a `daily_snapshot` marker goes to raw\\collector.

`Adapter` is the only place the third-party package `websockets` is used (imported lazily, so everything else runs
and is tested without it). Tests drive `Session` and `collect` with a fake connection."""
import asyncio, collections, json, time

import tlc_book
from tlc_gaps import iso_ns

URL = "wss://ws.kraken.com/v2"
KNOWN = {"trade", "book", "status", "heartbeat", "instrument"}
RECV_TIMEOUT = 30
BACKOFF = (1, 2, 5, 10, 30, 60)
KEEP = 1000                                                             # acks and connections kept in memory (K-7)


class Adapter:
    """websockets.asyncio.client.connect behind the host gate: wss only, listed host, port 443, no proxy from the
    environment (proxy=None), the system certificate store."""
    def __init__(self, gate):
        self.gate = gate

    async def connect(self, url):
        import ssl
        self.gate.check_url(url, ("wss",))
        from websockets.asyncio.client import connect                  # the release's one third-party package
        return await connect(url, ssl=ssl.create_default_context(), proxy=None, open_timeout=20, ping_interval=20,
                             ping_timeout=20, close_timeout=5, max_size=8 * 1024 * 1024)


class Session:
    def __init__(self, writer, gaps, tradeids, symbols, wall_ns=time.time_ns, run_id=""):
        self.writer, self.gaps, self.tradeids, self.wall_ns = writer, gaps, tradeids, wall_ns
        self.run_id = run_id                                            # makes conn_ids unique across restarts
        self.symbols = list(symbols)
        self.books = {}
        self.pending_resync = {}                                        # symbol -> mismatch time (ISO)
        self.pending_daily = {}                                         # symbol -> daily resubscribe time (ISO)
        self.outbox = []                                                # messages for collect() to send
        self.stats = {"frames": 0, "by_channel": {}, "malformed": 0, "reconnects": 0, "resyncs": 0,
                      "checksum_pass": 0, "checksum_mismatch": 0, "unchecked": 0, "dropped": 0,
                      "acks": collections.deque(maxlen=KEEP), "connections": collections.deque(maxlen=KEEP),
                      "subscribe_refused": 0, "daily_snapshots": 0}
        self.last_arrival_ns = None
        self.last_refused = None
        self.conn_seq = 0

    def subscriptions(self):
        return [{"method": "subscribe", "params": {"channel": "trade", "symbol": self.symbols, "snapshot": True}},
                {"method": "subscribe", "params": {"channel": "book", "symbol": self.symbols, "depth": 10,
                                                   "snapshot": True}}]

    def classify(self, frame):
        """(raw channel name, parsed message or None)."""
        if isinstance(frame, (bytes, bytearray)):
            return "malformed", None
        try:
            m = tlc_book.parse(frame)
        except ValueError:
            return "malformed", None
        if not isinstance(m, dict):
            return "malformed", None
        if "method" in m:
            return "control", m
        ch = m.get("channel")
        return (ch if ch in KNOWN else "other"), m

    def on_frame(self, conn_id, frame, arrival_ns):
        """Store, then process one received frame. Returns messages to send (resubscriptions)."""
        channel, m = self.classify(frame)
        self.stats["frames"] += 1
        self.stats["by_channel"][channel] = self.stats["by_channel"].get(channel, 0) + 1
        self.last_arrival_ns = arrival_ns
        if not self.writer.write(channel, arrival_ns, conn_id, frame):
            self.stats["dropped"] += 1
        if m is None:
            self.stats["malformed"] += 1
            return []
        out = []
        if channel == "trade":
            good = []
            for t in m.get("data") or []:
                try:
                    good.append((t["symbol"], int(t["trade_id"]), str(t["timestamp"])))
                except (KeyError, TypeError, ValueError):
                    self.stats["malformed"] += 1
            for sym, tid, ts in sorted(good, key=lambda x: (x[0], x[1])):  # K-6: by trade_id within the message
                self.tradeids.on_trade(sym, tid, ts)
        elif channel == "book":
            kind = m.get("type")
            for d in m.get("data") or []:
                try:
                    sym = d["symbol"]
                    if kind == "snapshot" and sym in self.pending_resync:
                        self.gaps.add(sym, "book", self.pending_resync.pop(sym), iso_ns(arrival_ns), "resync",
                                      "checksum mismatch; book rebuilt from a new snapshot")
                    if kind == "snapshot" and sym in self.pending_daily:
                        self._daily_done(sym, arrival_ns)
                    ok, ours, theirs = self.books.setdefault(sym, tlc_book.Book()).on_data(kind, d)
                except (KeyError, TypeError, ValueError, ArithmeticError):
                    self.stats["malformed"] += 1
                    continue
                if ok is None:
                    self.stats["unchecked"] += 1
                elif ok:
                    self.stats["checksum_pass"] += 1
                else:
                    self.stats["checksum_mismatch"] += 1
                    out += self._resync(conn_id, sym, ours, theirs, arrival_ns)
        elif channel == "status":
            for d in m.get("data") or []:
                if isinstance(d, dict):
                    self.stats["connections"].append({"conn_id": conn_id, "api_version": d.get("api_version"),
                                                      "connection_id": str(d.get("connection_id")),
                                                      "system": d.get("system"), "version": d.get("version")})
        elif channel == "control":
            r = m.get("result") or {}
            ack = {"conn_id": conn_id, "method": m.get("method"), "success": m.get("success"),
                   "channel": r.get("channel") if isinstance(r, dict) else None,
                   "symbol": r.get("symbol") if isinstance(r, dict) else None, "error": m.get("error")}
            self.stats["acks"].append(ack)
            if ack["method"] == "subscribe" and ack["success"] is False:   # K-3: a refusal is a health failure
                self.stats["subscribe_refused"] += 1
                self.last_refused = ack
        return out

    def daily_resubscribe(self, now_ns, conn_id="collector"):
        """K-5: queue an unsubscribe and a subscribe-with-snapshot of the book for every symbol, and write a
        daily_snapshot marker to raw\\collector. The time until each symbol's new snapshot is recorded as one gap."""
        if not self.symbols:
            return []
        self.stats["daily_snapshots"] += 1
        for sym in self.symbols:
            self.pending_daily[sym] = iso_ns(now_ns)
        self.writer.write("collector", now_ns, conn_id, json.dumps({"event": "daily_snapshot",
                                                                    "symbols": len(self.symbols)}))
        msgs = [{"method": "unsubscribe", "params": {"channel": "book", "symbol": list(self.symbols)}},
                {"method": "subscribe", "params": {"channel": "book", "symbol": list(self.symbols), "depth": 10,
                                                   "snapshot": True}}]
        self.outbox += msgs
        return msgs

    def _daily_done(self, sym, arrival_ns):
        start = self.pending_daily.pop(sym)
        if not self.pending_daily:
            self.gaps.add("*", "book", start, iso_ns(arrival_ns), "daily snapshot",
                          "book unsubscribed and resubscribed for every symbol at the start of the UTC day")

    def take_outbox(self):
        out, self.outbox = self.outbox, []
        return out

    def _resync(self, conn_id, sym, ours, theirs, arrival_ns):
        self.stats["resyncs"] += 1
        self.pending_resync[sym] = iso_ns(arrival_ns)
        self.books[sym].reset()
        marker = json.dumps({"event": "resync_boundary", "symbol": sym, "reason": "checksum mismatch",
                             "ours": ours, "theirs": theirs})
        self.writer.write("collector", arrival_ns, conn_id, marker)
        return [{"method": "unsubscribe", "params": {"channel": "book", "symbol": [sym]}},
                {"method": "subscribe", "params": {"channel": "book", "symbol": [sym], "depth": 10, "snapshot": True}}]

    def on_disconnect(self, down_ns, up_ns, why):
        self.stats["reconnects"] += 1
        self.gaps.add("*", "all", iso_ns(down_ns), iso_ns(up_ns), "reconnect", why)
        for b in self.books.values():
            b.reset()
        for sym in list(self.pending_resync):
            self.gaps.add(sym, "book", self.pending_resync.pop(sym), iso_ns(up_ns), "resync", "closed by a reconnect")
        self.pending_daily.clear()                                      # the reconnect gap covers it
        self.outbox.clear()                                             # the new connection subscribes afresh


async def collect(connect, session, stop, url=URL, recv_timeout=RECV_TIMEOUT, backoff=BACKOFF, sleep=asyncio.sleep,
                  restart=None, idle=10):
    """Connect, subscribe, store and process frames until `stop` (an asyncio.Event) is set. Reconnects with backoff;
    each disconnection is a gap from the last frame before it to the first frame after it. `restart` (an Event) closes
    the connection so new subscriptions (a new selection) take effect. With no symbols (no selection yet, K-4) it
    waits without connecting. Messages the session queues (the daily resubscribe) are sent after the next frame."""
    attempt = 0
    down_ns, why = None, ""
    while not stop.is_set():
        if not session.symbols:
            if restart:
                restart.clear()
            try:
                await asyncio.wait_for(stop.wait(), idle)
            except asyncio.TimeoutError:
                pass
            continue
        session.conn_seq += 1
        conn_id = f"{session.run_id}c{session.conn_seq}"
        session.outbox.clear()                                          # a new connection subscribes afresh
        ws = None
        try:
            ws = await connect(url)
            for msg in session.subscriptions():
                await ws.send(json.dumps(msg))
            while not stop.is_set() and not (restart and restart.is_set()):
                frame = await asyncio.wait_for(ws.recv(), recv_timeout)
                arrival = session.wall_ns()
                if down_ns is not None:
                    session.on_disconnect(down_ns, arrival, why)
                    down_ns = None
                attempt = 0
                for out in session.on_frame(conn_id, frame, arrival) + session.take_outbox():
                    await ws.send(json.dumps(out))
            if restart and restart.is_set():
                restart.clear()
                down_ns, why = session.last_arrival_ns or session.wall_ns(), "restart (new selection)"
        except asyncio.CancelledError:
            raise
        except Exception as e:                                          # noqa: BLE001 (recorded as a gap; reconnects)
            if down_ns is None:
                down_ns = session.last_arrival_ns or session.wall_ns()
            why = type(e).__name__
        finally:
            if ws is not None:
                try:
                    await ws.close()
                except Exception:                                       # noqa: BLE001
                    pass
        if stop.is_set():
            break
        await sleep(backoff[min(attempt, len(backoff) - 1)])
        attempt += 1
