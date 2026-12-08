"""R-13b collector source (research/collectors_src), offline: no network, no websockets package, scratch roots only.
Run:  python -m unittest discover -s research/tests"""
import ast, asyncio, base64, csv, errno, gzip, io, json, os, shutil, struct, sys, tempfile, unittest
import unittest.mock
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(os.path.dirname(HERE), "collectors_src")
sys.path.insert(0, SRC)
import run_collectors, tlc_book, tlc_clock, tlc_disk, tlc_gaps, tlc_gate, tlc_health, tlc_lock, tlc_manifest  # noqa: E402
import tlc_feeds, tlc_paths, tlc_raw, tlc_rest, tlc_select, tlc_ws  # noqa: E402

HOSTS = "ws.kraken.com\napi.kraken.com\nhc-ping.com\nntp time.example.org\n"
def read_text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


NS = 1_765_065_600 * 10**9                     # 2025-12-07 00:00 UTC in ns (any fixed time works)


class FakeGuard:
    def __init__(self):
        self.tripped, self.reason, self.allow = False, "", True

    def allow_write(self, n=0):
        return self.allow

    def wrote(self, n):
        pass

    def write_failed(self, e):
        return tlc_disk.is_space_error(e)

    def attempt(self, what, fn):
        return tlc_disk.DiskGuard.attempt(self, what, fn)

    @property
    def write_errors(self):
        return self.__dict__.setdefault("_errors", {})


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = tlc_paths.Root(os.path.join(self.tmp, "root"), forbidden=())

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


# ---------------------------------------------------------------------------------------------- the host gate
class Gate(unittest.TestCase):
    def setUp(self):
        self.g = tlc_gate.Gate(HOSTS)

    def test_parse(self):
        self.assertEqual(self.g.hosts, {"ws.kraken.com", "api.kraken.com", "hc-ping.com"})
        self.assertEqual(self.g.clock_target(), ("time.example.org", 123))
        for bad in ("*.kraken.com\nntp a.b\n", "1.2.3.4\nntp a.b\n", "a.b\n", "a.b\nntp c.d\nntp e.f\n",
                    "a.b c.d\nntp e.f\n", "ntp a.b\n"):
            with self.assertRaises(tlc_gate.GateError, msg=bad):
                tlc_gate.parse_hosts(bad)

    def test_urls(self):
        for ok in ("wss://ws.kraken.com/v2", "https://api.kraken.com/0/public/Time", "https://API.Kraken.com:443/x"):
            self.g.check_url(ok)
        for bad in ("http://api.kraken.com/x", "wss://ws-auth.kraken.com/v2", "https://evil.api.kraken.com/x",
                    "https://api.kraken.com:8443/x", "https://user@api.kraken.com/x", "ftp://api.kraken.com/x",
                    "https://api.kraken.com.evil.org/x", "https://127.0.0.1/x"):
            with self.assertRaises(tlc_gate.GateError, msg=bad):
                self.g.check_url(bad)
        with self.assertRaises(tlc_gate.GateError):
            self.g.check_url("wss://ws.kraken.com/v2", ("https",))

    def test_no_proxy_from_environment(self):
        old = os.environ.get("https_proxy")
        os.environ["https_proxy"] = "http://proxy.invalid:3128"
        try:
            op = self.g.opener()
            px = [h for h in op.handlers if h.__class__.__name__ == "ProxyHandler"]
            self.assertEqual([h.proxies for h in px if h.proxies], [])           # the default proxy handler is replaced
            self.assertFalse(any(hasattr(h, "https_open") and h.__class__.__name__ == "ProxyHandler" for h in op.handlers))
        finally:
            if old is None:
                os.environ.pop("https_proxy", None)
            else:
                os.environ["https_proxy"] = old

    def test_redirect_rechecked(self):
        op = self.g.opener()
        red = [h for h in op.handlers if isinstance(h, tlc_gate.urllib.request.HTTPRedirectHandler)][0]
        req = tlc_gate.urllib.request.Request("https://api.kraken.com/a")
        with self.assertRaises(tlc_gate.GateError):
            red.redirect_request(req, io.BytesIO(), 302, "Found", {}, "https://elsewhere.example.com/b")
        self.assertIsNotNone(red.redirect_request(req, io.BytesIO(), 302, "Found", {}, "https://api.kraken.com/b"))

    def test_request_refuses_before_connecting(self):
        with self.assertRaises(tlc_gate.GateError):
            self.g.request("https://example.com/")


# ---------------------------------------------------------------------------------------------- paths, lock, disk
class Paths(Scratch):
    def test_folders_and_refusals(self):
        for f in tlc_paths.FOLDERS:
            self.assertTrue(os.path.isdir(os.path.join(self.root.root, f)))
        self.assertTrue(self.root.path("raw", "trade", "x.gz").startswith(self.root.root))
        for parts in (("..", "x"), ("a/b",), ("a\\b",), ("C:x",), (os.path.abspath(os.sep),), ("",)):
            with self.assertRaises(tlc_paths.PathError, msg=parts):
                self.root.path("raw", *parts)
        with self.assertRaises(tlc_paths.PathError):
            self.root.path("data", "x")

    def test_root_rules(self):
        with self.assertRaises(tlc_paths.PathError):
            tlc_paths.Root("relative\\root", forbidden=())
        prod = os.path.join(self.tmp, "prod")
        os.makedirs(prod)
        with self.assertRaises(tlc_paths.PathError):
            tlc_paths.Root(os.path.join(prod, "research"), forbidden=(prod,))
        self.assertIn(r"E:\tideline", tlc_paths.FORBIDDEN)

    @unittest.skipUnless(os.name == "nt", "junctions are a Windows feature")
    def test_junction_refused(self):
        import _winapi
        target = os.path.join(self.tmp, "elsewhere")
        os.makedirs(target)
        r2 = os.path.join(self.tmp, "root2")
        os.makedirs(r2)
        _winapi.CreateJunction(target, os.path.join(r2, "raw"))
        with self.assertRaises(tlc_paths.PathError):
            tlc_paths.Root(r2, forbidden=())
        _winapi.CreateJunction(target, os.path.join(self.tmp, "root3"))
        with self.assertRaises(tlc_paths.PathError):
            tlc_paths.Root(os.path.join(self.tmp, "root3"), forbidden=())


class LockTest(Scratch):
    def test_single_instance(self):
        p = self.root.path("health", "collector.lock")
        a = tlc_lock.Lock(p)
        with self.assertRaises(tlc_lock.AlreadyRunning):
            tlc_lock.Lock(p)
        a.release()
        tlc_lock.Lock(p).release()


class Disk(unittest.TestCase):
    def make(self, free, size):
        self.t = [0.0]
        self.free, self.size = [free], [size]
        U = type("U", (), {})
        def usage(_):
            u = U(); u.free = self.free[0]; return u
        return tlc_disk.DiskGuard("x", clock=lambda: self.t[0], usage=usage, walk=lambda _: self.size[0])

    def test_trips_and_rechecks(self):
        g = self.make(40 * tlc_disk.GB, 1)
        self.assertTrue(g.tripped)
        self.assertFalse(g.allow_write(10))
        self.free[0] = 60 * tlc_disk.GB
        self.t[0] = 599
        self.assertFalse(g.allow_write(10))                        # not re-checked before 10 minutes
        self.t[0] = 600
        self.assertTrue(g.allow_write(10))
        self.size[0] = 201 * tlc_disk.GB
        self.t[0] = 1200
        self.assertFalse(g.allow_write(10))
        self.assertIn("above 200 GB", g.reason)

    def test_counts_writes_and_quota(self):
        g = self.make(60 * tlc_disk.GB, 200 * tlc_disk.GB - 100)
        self.assertTrue(g.allow_write(50))
        g.wrote(50)
        self.assertFalse(g.allow_write(60))
        g2 = self.make(60 * tlc_disk.GB, 0)
        self.assertTrue(g2.write_failed(OSError(errno.ENOSPC, "full")))
        self.assertTrue(g2.tripped)
        self.assertFalse(g2.write_failed(OSError(errno.EACCES, "denied")))


# ---------------------------------------------------------------------------------------------- raw frames
class Raw(Scratch):
    def test_frames_exact_and_by_arrival_hour(self):
        t = [0.0]
        w = tlc_raw.RawWriter(self.root, FakeGuard(), clock_ns=lambda: NS + 5, mono=lambda: t[0])
        f1 = '{"channel":"trade","data":[{"price":0.10000000}]}'
        w.write("trade", NS, "c1", f1)
        t[0] = 61                                                    # a new gzip member
        w.write("trade", NS + 10, "c1", "not json {")
        w.write("trade", NS + 3600 * 10**9, "c1", f1)                # next hour, next file
        w.write("book", NS, "c1", b"\x00\x01")
        w.close_all()
        d = os.path.join(self.root.root, "raw", "trade")
        self.assertEqual(sorted(os.listdir(d)), ["2025-12-07T00.jsonl.gz", "2025-12-07T01.jsonl.gz"])
        recs = tlc_raw.read_records(os.path.join(d, "2025-12-07T00.jsonl.gz"))
        self.assertEqual([r["frame"] for r in recs], [f1, "not json {"])
        self.assertEqual((recs[0]["arrival_ns"], recs[0]["ingestion_ns"], recs[0]["conn_id"]), (NS, NS + 5, "c1"))
        b = tlc_raw.read_records(os.path.join(self.root.root, "raw", "book", "2025-12-07T00.jsonl.gz"))
        self.assertEqual(base64.b64decode(b[0]["frame_b64"]), b"\x00\x01")
        with self.assertRaises(ValueError):
            w.write("../x", NS, "c1", "x")

    def test_guard_stops_writes(self):
        g = FakeGuard()
        g.allow = False
        w = tlc_raw.RawWriter(self.root, g)
        self.assertFalse(w.write("trade", NS, "c1", "{}"))
        self.assertEqual(w.dropped, 1)

    def test_truncated_member_read_quietly(self):
        w = tlc_raw.RawWriter(self.root, FakeGuard())
        w.write("trade", NS, "c1", "{}")
        w.close_all()
        p = os.path.join(self.root.root, "raw", "trade", "2025-12-07T00.jsonl.gz")
        part = gzip.compress(b'{"arrival_ns":1,"ingestion_ns":1,"conn_id":"c","frame":"x"}\n' * 50)
        with open(p, "ab") as f:
            f.write(part[: len(part) // 2])
        self.assertGreaterEqual(len(tlc_raw.read_records(p)), 1)


# ---------------------------------------------------------------------------------------------- the book
EXAMPLE = ('{"asks": [[45285.2, 0.00100000], [45286.4, 1.54571953], [45286.6, 1.54571109], [45289.6, 1.54560911], '
           '[45290.2, 0.15890660], [45291.8, 1.54553491], [45294.7, 0.04454749], [45296.1, 0.35380000], '
           '[45297.5, 0.09945542], [45299.5, 0.18772827]], "bids": [[45283.5, 0.10000000], [45283.4, 1.54582015], '
           '[45282.1, 0.10000000], [45281.0, 0.10000000], [45280.3, 1.54592586], [45279.0, 0.07990000], '
           '[45277.6, 0.03310103], [45277.5, 0.30000000], [45277.3, 1.54602737], [45276.6, 0.15445238]]}')


def lv(levels):
    return [{"price": p, "qty": q} for p, q in levels]


class BookTest(unittest.TestCase):
    def test_kraken_worked_example(self):
        """Kraken's guide (spot-ws-book-v2): this snapshot's checksum is 3310070434."""
        j = tlc_book.parse(EXAMPLE)
        self.assertEqual(tlc_book.checksum(j["asks"], j["bids"]), 3310070434)
        b = tlc_book.Book()
        ok, ours, theirs = b.on_data("snapshot", {"asks": lv(j["asks"]), "bids": lv(j["bids"]), "checksum": 3310070434})
        self.assertTrue(ok)

    def test_float_parsing_would_fail(self):
        j = json.loads(EXAMPLE)                                              # binary floats drop trailing zeros
        asks = [(Decimal(repr(p)), Decimal(repr(q))) for p, q in j["asks"]]
        bids = [(Decimal(repr(p)), Decimal(repr(q))) for p, q in j["bids"]]
        self.assertNotEqual(tlc_book.checksum(asks, bids), 3310070434)

    def test_updates_removal_truncation(self):
        j = tlc_book.parse(EXAMPLE)
        b = tlc_book.Book()
        b.on_data("snapshot", {"asks": lv(j["asks"]), "bids": lv(j["bids"]), "checksum": 3310070434})
        new_bid = (Decimal("45284.0"), Decimal("2.00000000"))
        gone = j["asks"][0][0]
        asks = [a for a in j["asks"] if a[0] != gone]
        bids = sorted(j["bids"] + [new_bid], key=lambda x: -x[0])[:10]
        want = tlc_book.checksum(asks, bids)
        upd = {"bids": lv([new_bid]), "asks": [{"price": gone, "qty": Decimal("0")}], "checksum": want}
        self.assertEqual(b.on_data("update", upd), (True, want, want))
        self.assertEqual(len(b.bids), 10)                                     # truncated to depth
        self.assertEqual(b.on_data("update", dict(upd, bids=[], asks=[], checksum=want + 1))[0], False)

    def test_update_before_snapshot_unchecked(self):
        self.assertIsNone(tlc_book.Book().on_data("update", {"bids": [], "asks": [], "checksum": 1})[0])


# ---------------------------------------------------------------------------------------------- the WebSocket session
def book_frame(kind, sym, asks, bids, cs=None):
    return json.dumps({"channel": "book", "type": kind,
                       "data": [{"symbol": sym, "asks": [{"price": a, "qty": b} for a, b in asks],
                                 "bids": [{"price": a, "qty": b} for a, b in bids],
                                 "checksum": cs, "timestamp": "2025-12-07T00:00:01.000000Z"}]})


def snap_frame(sym="BTC/USD", bad=False):
    asks, bids = [("100.5", "1.00000000")], [("100.4", "2.50000000")]
    cs = tlc_book.checksum([(Decimal(a), Decimal(b)) for a, b in asks], [(Decimal(a), Decimal(b)) for a, b in bids])
    f = book_frame("snapshot", sym, [], [], cs + (1 if bad else 0))
    # write the numbers as JSON numbers with their trailing zeros, as Kraken does
    return f.replace('"asks": []', '"asks": [{"price": 100.5, "qty": 1.00000000}]').replace(
        '"bids": []', '"bids": [{"price": 100.4, "qty": 2.50000000}]')


def trade_frame(sym, tid, ts="2025-12-07T00:00:02.000000Z"):
    return json.dumps({"channel": "trade", "type": "update", "data": [
        {"symbol": sym, "side": "buy", "price": 1.5, "qty": 2.0, "ord_type": "market", "trade_id": tid, "timestamp": ts}]})


class SessionTest(Scratch):
    def make(self):
        self.guard = FakeGuard()
        self.w = tlc_raw.RawWriter(self.root, self.guard)
        self.gaps = tlc_gaps.Gaps(self.root, self.guard)
        return tlc_ws.Session(self.w, self.gaps, tlc_gaps.TradeIds(self.gaps), ["BTC/USD"], wall_ns=lambda: NS)

    def gap_rows(self):
        import csv
        with open(self.root.path("manifests", "gaps.csv"), encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def test_frames_stored_then_checked(self):
        s = self.make()
        self.assertEqual(s.on_frame("c1", snap_frame(), NS), [])
        self.assertEqual(s.stats["checksum_pass"], 1)
        out = s.on_frame("c1", book_frame("update", "BTC/USD", [], [], 12345), NS + 1)
        self.assertEqual([m["method"] for m in out], ["unsubscribe", "subscribe"])
        self.assertEqual(s.stats["resyncs"], 1)
        s.on_frame("c1", snap_frame(), NS + 2)                              # new snapshot closes the resync gap
        s.on_frame("c1", trade_frame("BTC/USD", 100), NS + 3)
        s.on_frame("c1", trade_frame("BTC/USD", 105), NS + 4)                # 101..104 missing
        s.on_frame("c1", "{broken", NS + 5)
        s.on_frame("c1", json.dumps({"method": "subscribe", "success": True, "result": {"channel": "book",
                                                                                          "symbol": "BTC/USD"}}), NS + 6)
        s.on_frame("c1", json.dumps({"channel": "status", "type": "update", "data": [
            {"api_version": "v2", "connection_id": 123, "system": "online", "version": "2.0"}]}), NS + 7)
        self.w.close_all()
        reasons = [g["reason"] for g in self.gap_rows()]
        self.assertEqual(reasons, ["resync", "trade_id jump"])
        self.assertEqual(self.gap_rows()[1]["detail"], "trade_id 101..104 missing")
        raw = os.path.join(self.root.root, "raw")
        self.assertEqual(sorted(os.listdir(raw)), ["book", "collector", "control", "malformed", "status", "trade"])
        self.assertEqual(s.stats["malformed"], 1)
        self.assertEqual(s.stats["connections"][0]["connection_id"], "123")
        marker = tlc_raw.read_records(os.path.join(raw, "collector", os.listdir(os.path.join(raw, "collector"))[0]))
        self.assertEqual(json.loads(marker[0]["frame"])["event"], "resync_boundary")

    def test_collect_reconnects_and_records_the_gap(self):
        s = self.make()

        class Fake:
            def __init__(self, frames, then):
                self.frames, self.then, self.sent, self.closed = list(frames), then, [], False

            async def send(self, m):
                self.sent.append(json.loads(m))

            async def recv(self):
                if self.frames:
                    return self.frames.pop(0)
                if isinstance(self.then, Exception):
                    raise self.then
                self.then.set()
                await asyncio.sleep(0)
                return trade_frame("BTC/USD", 201)

            async def close(self):
                self.closed = True

        async def go():
            stop = asyncio.Event()
            conns = [Fake([snap_frame(), trade_frame("BTC/USD", 200)], ConnectionError("dropped")),
                     Fake([snap_frame()], stop)]
            made = []

            async def connect(url):
                self.assertEqual(url, "wss://ws.kraken.com/v2")
                c = conns.pop(0)
                made.append(c)
                return c

            async def nosleep(_):
                return None
            await asyncio.wait_for(tlc_ws.collect(connect, s, stop, sleep=nosleep), 5)
            return made
        made = asyncio.run(go())
        self.assertEqual(len(made), 2)
        for c in made:
            self.assertEqual([m["params"]["channel"] for m in c.sent[:2]], ["trade", "book"])
            self.assertTrue(c.closed)
        self.w.close_all()
        self.assertEqual([g["reason"] for g in self.gap_rows()], ["reconnect"])
        self.assertEqual(s.stats["reconnects"], 1)

    def test_adapter_checks_the_gate_first(self):
        a = tlc_ws.Adapter(tlc_gate.Gate(HOSTS))
        with self.assertRaises(tlc_gate.GateError):
            asyncio.run(a.connect("wss://ws-auth.kraken.com/v2"))


# ---------------------------------------------------------------------------------------------- manifest
class Manifest(Scratch):
    def test_distinct_ids_by_trade_day_and_book_counts(self):
        w = tlc_raw.RawWriter(self.root, FakeGuard())
        day_ns = NS
        for tid in (10, 11, 11, 14):                                          # 11 twice, 12-13 missing
            w.write("trade", day_ns + tid, "c1", trade_frame("ETH/USD", tid))
        late = NS + 86400 * 10**9 + 60 * 10**9                                # next day's T00 file, trade dated the day
        w.write("trade", late, "c1", trade_frame("ETH/USD", 15))
        w.write("trade", late, "c1", trade_frame("ETH/USD", 16, ts="2025-12-08T00:00:30.000000Z"))
        w.write("book", day_ns, "c1", snap_frame())
        w.write("book", day_ns + 1, "c1", snap_frame(bad=True))
        w.close_all()
        m = tlc_manifest.build(self.root, "2025-12-07")
        t = m["trades"]["ETH/USD"]
        self.assertEqual((t["first_trade_id"], t["last_trade_id"], t["count"], t["expected"]), (10, 15, 4, 6))
        self.assertEqual(t["missing_ranges"], [[12, 13]])
        self.assertEqual((m["book"]["checksum_pass"], m["book"]["checksum_mismatch"]), (1, 1))
        self.assertEqual(sorted(f["path"] for f in m["files"]), ["raw/book/2025-12-07T00.jsonl.gz",
                                                                   "raw/trade/2025-12-07T00.jsonl.gz"])
        p = tlc_manifest.write(self.root, FakeGuard(), "2025-12-07")
        self.assertTrue(os.path.isfile(p))
        self.assertFalse(any(f.endswith(".partial") for f in os.listdir(os.path.dirname(p))))


# ---------------------------------------------------------------------------------------------- health, clock, C0
class HealthClock(Scratch):
    def test_url_never_written(self):
        os.makedirs(os.path.join(self.root.root, "private"))
        url = "https://hc-ping.com/0123-secret-uuid"
        with open(self.root.private_file("healthcheck_url.txt"), "w") as f:
            f.write(url + "\n")
        h = tlc_health.Health(self.root, tlc_gate.Gate(HOSTS), FakeGuard())
        self.assertTrue(h.has_link)
        h.write_status({"frames": 1})
        body = read_text(self.root.path("health", "status.json"))
        self.assertNotIn("0123-secret-uuid", body)
        self.assertEqual(tlc_health.clean_reason("see " + url + " now"), b"see [url] now")
        self.assertEqual(len(tlc_health.clean_reason("x" * 500)), 200)

    def test_unlisted_link_refused(self):
        os.makedirs(os.path.join(self.root.root, "private"))
        with open(self.root.private_file("healthcheck_url.txt"), "w") as f:
            f.write("https://elsewhere.example.com/ping\n")
        h = tlc_health.Health(self.root, tlc_gate.Gate(HOSTS), FakeGuard())
        self.assertFalse(h.has_link)
        self.assertFalse(h.success())

    def test_sntp_and_discontinuity(self):
        def ntp(t):
            return struct.pack("!II", int(t) + tlc_clock.NTP_EPOCH, int((t % 1) * 2**32))

        class Sock:
            def __init__(self, *a):
                self.to = None

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def settimeout(self, t):
                pass

            def sendto(self, b, addr):
                self.to = addr

            def recvfrom(self, n):
                reply = bytearray(48)
                reply[0], reply[1] = 4, 2                                     # server mode, stratum 2
                reply[32:40], reply[40:48] = ntp(1000.6), ntp(1000.7)
                return bytes(reply), ("x", 123)

        times = iter([1000.0, 1001.0])
        r = tlc_clock.sntp(tlc_gate.Gate(HOSTS), sock_factory=Sock, wall=lambda: next(times))
        self.assertAlmostEqual(r["offset_s"], ((1000.6 - 1000.0) + (1000.7 - 1001.0)) / 2, places=6)
        self.assertAlmostEqual(r["uncertainty_s"], ((1001.0 - 1000.0) - 0.1) / 2, places=6)
        w, m = [5000.0], [10.0]
        c = tlc_clock.Clock(self.root, FakeGuard(), None, wall=lambda: w[0], mono=lambda: m[0],
                            query=lambda g: {"offset_s": 0.0, "uncertainty_s": 0.01, "delay_s": 0.02, "stratum": 2})
        c.check()
        w[0], m[0] = 5602.5, 610.0                                            # wall moved 2.5 s more than monotonic
        self.assertTrue(c.check()["discontinuity"])
        self.assertTrue(c.fresh())

    def test_selection(self):
        ap = {"error": [], "result": {
            "XXBTZUSD": {"altname": "XBTUSD", "wsname": "XBT/USD"}, "XETHZUSD": {"altname": "ETHUSD", "wsname": "ETH/USD"},
            "SOLUSD": {"altname": "SOLUSD", "wsname": "SOL/USD"}, "USDTZUSD": {"altname": "USDTUSD", "wsname": "USDT/USD"},
            "XDGUSD": {"altname": "XDGUSD", "wsname": "XDG/USD"}, "ADAUSD": {"altname": "ADAUSD", "wsname": "ADA/USD"},
            "ADAEUR": {"altname": "ADAEUR", "wsname": "ADA/EUR"}}}
        now = 1_765_065_600 + 600                                              # 00:10 UTC
        dvs = {"XBTUSD": 1e9, "ETHUSD": 5e8, "SOLUSD": 1e8, "USDTUSD": 9e9, "XDGUSD": 2e7, "ADAUSD": 3e7}

        class G:
            def request(self, url):
                if url.endswith("AssetPairs"):
                    return 200, {}, json.dumps(ap).encode()
                alt = url.split("pair=")[1].split("&")[0]
                rows = [[now // 86400 * 86400 - i * 86400, "1", "1", "1", "1", "1", str(dvs[alt]), 1] for i in range(31, 0, -1)]
                return 200, {}, json.dumps({"error": [], "result": {alt: rows, "last": 0}}).encode()
        s = tlc_select.select(G(), now=now, sleep=lambda _: None)
        self.assertEqual(s["symbols"], ["BTC/USD", "ETH/USD", "SOL/USD", "ADA/USD", "DOGE/USD"])
        self.assertEqual(s["date"], "2025-12-07")
        self.assertEqual(len(s["sha256"]), 64)


# ---------------------------------------------------------------------------------------------- code check K-1 to K-7
REC = b'{"arrival_ns":%d,"ingestion_ns":1,"conn_id":"c1","frame":"x%d"}\n'


def member(ids):
    return gzip.compress(b"".join(REC % (i, i) for i in ids))


def space_error(*a, **k):
    raise OSError(errno.ENOSPC, "No space left on device")


class StubGuard(tlc_disk.DiskGuard):
    """The real guard with a large disk and an empty root."""
    def __init__(self, root):
        Free = type("Usage", (), {"free": 10**15})
        super().__init__(root, usage=lambda p: Free(), walk=lambda r: 0)


class CrashTails(Scratch):
    """K-1: a crash, then a restart in the same hour."""
    def path(self):
        return os.path.join(self.root.root, "raw", "trade", "2025-12-07T00.jsonl.gz")

    def test_restart_cuts_the_crash_tail_and_keeps_both_runs(self):
        g = FakeGuard()
        gaps = tlc_gaps.Gaps(self.root, g)
        w1 = tlc_raw.RawWriter(self.root, g, gaps=gaps)
        for i in range(3):
            w1.write("trade", NS + i, "c1", f"first {i}")
        w1.close_all()
        whole = os.path.getsize(self.path())
        cut = member(range(100, 150))
        with open(self.path(), "ab") as f:                                   # the crash: half a member
            f.write(cut[: len(cut) // 2])
        w2 = tlc_raw.RawWriter(self.root, g, gaps=gaps)                     # the restart (a new process)
        w2.write("trade", NS + 10**9, "c2", "second 0")
        w2.write("trade", NS + 10**9 + 1, "c2", "second 1")
        w2.close_all()
        info = {}
        recs = tlc_raw.read_records(self.path(), info)
        self.assertEqual([r["frame"] for r in recs], ["first 0", "first 1", "first 2", "second 0", "second 1"])
        self.assertEqual((info["members"], info["bad_members"], info["bad_lines"]), (2, 0, 0))
        with gzip.open(self.path(), "rb") as f:                              # a standard gzip reader reads it all
            self.assertEqual(len(f.read().splitlines()), 5)
        rows = SessionTest.gap_rows(self)
        self.assertEqual([r["reason"] for r in rows], ["crash tail cut"])
        self.assertIn(f"{len(cut) // 2} bytes removed", rows[0]["detail"])
        self.assertEqual(rows[0]["from"], tlc_gaps.iso_ns(NS + 2))            # the last record kept
        self.assertEqual(w2.tail_cuts, 1)
        self.assertGreater(os.path.getsize(self.path()), whole)

    def test_reader_survives_damage_in_the_middle(self):
        """complete + truncated + complete (written by a process without the repair): every record of the first and
        last members, the damage counted, nothing raised; the manifest builds."""
        os.makedirs(os.path.dirname(self.path()))
        bad = member(range(10, 60))
        with open(self.path(), "wb") as f:
            f.write(member([1, 2]) + bad[: len(bad) // 3] + member([70, 71]) + gzip.compress(b"not json\n[1]\n"))
        info = {}
        recs = tlc_raw.read_records(self.path(), info)
        ids = [r["arrival_ns"] for r in recs]
        self.assertEqual(ids[:2], [1, 2])
        self.assertEqual(ids[-2:], [70, 71])
        self.assertTrue(set(ids[2:-2]) <= set(range(10, 60)))                # only lines of the cut member itself
        self.assertEqual(ids[2:-2], sorted(ids[2:-2]))
        self.assertEqual((info["bad_members"], info["bad_lines"]), (1, 2))
        m = tlc_manifest.build(self.root, "2025-12-07")
        self.assertEqual(m["raw_damage"]["bad_members"], 1)

    def test_tail_only_crash_and_empty_result(self):
        os.makedirs(os.path.dirname(self.path()))
        whole = member(range(5))
        with open(self.path(), "wb") as f:
            f.write(whole[:20])                                              # nothing complete at all
        self.assertEqual(tlc_raw.read_records(self.path()), [])
        self.assertEqual(tlc_raw.repair_tail(self.path()), (20, None))
        self.assertEqual(os.path.getsize(self.path()), 0)
        with open(self.path(), "wb") as f:
            f.write(whole)
        self.assertEqual(tlc_raw.repair_tail(self.path()), (0, 4))           # complete: nothing cut

    def test_failed_member_is_rechecked_at_next_open(self):
        w = tlc_raw.RawWriter(self.root, FakeGuard())
        w.write("trade", NS, "c1", "a")
        self.assertIn(self.path(), w.checked)
        w._close("trade", failed=True)
        self.assertNotIn(self.path(), w.checked)


class GuardedWrites(Scratch):
    """K-2: a quota or disk-full error on any write outside the raw writer skips that write; nothing raises."""
    def setUp(self):
        super().setUp()
        self.guard = StubGuard(self.root.root)

    def test_clock_file(self):
        from unittest import mock
        c = tlc_clock.Clock(self.root, self.guard, None, query=lambda g: {"offset_s": 0.0, "uncertainty_s": 0.01,
                                                                          "delay_s": 0.02, "stratum": 2})
        with mock.patch("tlc_clock.open", side_effect=space_error, create=True):
            self.assertTrue(c.check()["ok"])
        self.assertTrue(self.guard.tripped)
        self.assertEqual(self.guard.write_errors["clock"], {"count": 1, "last": "OSError"})

    def test_status_json(self):
        from unittest import mock
        h = tlc_health.Health(self.root, tlc_gate.Gate(HOSTS), self.guard)
        with mock.patch("tlc_health.open", side_effect=space_error, create=True):
            self.assertFalse(h.write_status({"frames": 1}))
        self.assertTrue(self.guard.tripped)
        self.assertTrue(h.write_status({"frames": 1}))                       # the next write goes ahead
        self.assertTrue(os.path.isfile(self.root.path("health", "status.json")))

    def test_manifest(self):
        from unittest import mock
        w = tlc_raw.RawWriter(self.root, FakeGuard())
        w.write("trade", NS, "c1", trade_frame("ETH/USD", 1))
        w.close_all()
        with mock.patch("tlc_manifest.open", side_effect=space_error, create=True):
            self.assertIsNone(tlc_manifest.write(self.root, self.guard, "2025-12-07"))
        self.assertTrue(self.guard.tripped)
        self.assertIn("manifest", self.guard.write_errors)

    def test_gaps_csv(self):
        from unittest import mock
        g = tlc_gaps.Gaps(self.root, self.guard)
        with mock.patch("tlc_gaps.open", side_effect=space_error, create=True):
            self.assertFalse(g.add("*", "all", "a", "b", "reconnect"))
        self.assertEqual(g.count, 1)
        self.assertTrue(self.guard.tripped)

    def test_selection_file(self):
        from unittest import mock
        c = CollectorTests.make(self)
        with mock.patch("run_collectors.open", side_effect=space_error, create=True):
            self.assertTrue(c.ensure_selection())
        self.assertEqual(c.session.symbols, ["BTC/USD", "ETH/USD"])
        self.assertIn("selection", c.guard.write_errors)
        c.lock.release()


class FakeHealth:
    def __init__(self):
        self.calls, self.failed_sent = [], False

    def fail(self, reason):
        self.calls.append(("fail", reason))
        self.failed_sent = True

    def success(self):
        self.calls.append(("ok", ""))
        self.failed_sent = False

    def write_status(self, st):
        self.status = st


class CollectorTests(Scratch):
    """K-3 health counts trade and book frames only, refusals send /fail; K-4 selection failures; K-5 the daily
    snapshot; K-6 trade ids sorted; K-7 bounded lists and per-day counts in the manifest."""
    SEL = {"date": "2025-12-07", "symbols": ["BTC/USD", "ETH/USD"]}

    def make(self, select=None, wall=None, mono=None):
        self.selects = []

        def sel(gate):
            self.selects.append(1)
            if select:
                return select(gate)
            return dict(CollectorTests.SEL)
        c = run_collectors.Collector(self.root.root, select=sel, wall=wall or (lambda: NS / 1e9 + 3600),
                                     mono=mono or (lambda: 0.0), guard=StubGuard, forbidden=())
        c.clock.query = lambda g: {"offset_s": 0.0, "uncertainty_s": 0.01, "delay_s": 0.02, "stratum": 2}
        return c

    def tearDown(self):
        c = getattr(self, "c", None)
        if c:
            c.lock.release()
        super().tearDown()

    def run_housekeeping_once(self, c):
        async def go():
            stop, restart = asyncio.Event(), asyncio.Event()
            t = asyncio.ensure_future(c.housekeeping(stop, restart))
            await asyncio.sleep(0.2)
            stop.set()
            await asyncio.wait_for(t, 5)
        asyncio.run(go())

    def test_heartbeats_are_not_health(self):
        t = [0.0]

        def mono():                                                          # 400 s pass between housekeeping rounds
            t[0] += 400.0
            return t[0]
        self.c = c = self.make(mono=mono)
        c.ensure_selection()
        c.health = FakeHealth()
        c.TICK = 0.03
        c.session.stats["by_channel"]["heartbeat"] = 500                    # heartbeats keep arriving
        self.run_housekeeping_once(c)
        self.assertEqual(c.data_frames(), 0)
        self.assertEqual(c.health.calls[-1], ("fail", "no trade or book frames for 5 minutes"))
        self.assertEqual(c.health.calls.count(("ok", "")), 1)               # only the first round (start-up grace)

    def test_refused_subscription_sends_fail(self):
        self.c = c = self.make()
        c.ensure_selection()
        c.health = FakeHealth()
        c.session.on_frame("c1", json.dumps({"method": "subscribe", "success": False, "error": "Currency pair not "
                                             "supported", "result": {"channel": "book", "symbol": "XYZ/USD"}}), NS)
        self.run_housekeeping_once(c)
        self.assertEqual(c.health.calls[0], ("fail", "subscribe refused (1 since start)"))
        self.assertEqual(c.health.status["subscribe_refused"], 1)
        self.assertEqual(c.health.status["last_refused"]["symbol"], "XYZ/USD")

    def test_selection_failure_first_start_then_retry(self):
        m = [0.0]

        def boom(gate):
            raise RuntimeError("AssetPairs down")
        self.c = c = self.make(select=boom, mono=lambda: m[0])
        self.assertFalse(c.ensure_selection())
        self.assertEqual(c.session.symbols, [])
        self.assertEqual(c.status()["selection"]["failure"], "selection failed (RuntimeError), kept none")
        c.health = FakeHealth()
        self.run_housekeeping_once(c)
        self.assertEqual(c.health.calls, [("fail", "no symbol selection: selection failed (RuntimeError), kept none")])
        self.assertEqual(len(self.selects), 1)                               # within the hour: not retried
        rows = SessionTest.gap_rows(self)
        self.assertEqual([r["reason"] for r in rows], ["selection failed"])
        m[0] = 3601.0
        c.select = lambda gate: dict(CollectorTests.SEL)                     # the hourly retry succeeds
        self.assertTrue(c.ensure_selection())
        self.assertEqual(c.session.symbols, ["BTC/USD", "ETH/USD"])
        self.assertEqual(c.status()["selection"], {"day": "2025-12-07", "kept": None, "failure": ""})

    def test_selection_failure_keeps_the_newest_file(self):
        os.makedirs(self.root.path("selection"), exist_ok=True)
        for day, syms in (("2025-12-05", ["BTC/USD"]), ("2025-12-06", ["BTC/USD", "SOL/USD"])):
            with open(self.root.path("selection", f"{day}.json"), "w", encoding="utf-8") as f:
                json.dump({"date": day, "symbols": syms}, f)

        def boom(gate):
            raise ConnectionError("no network")
        self.c = c = self.make(select=boom)
        self.assertTrue(c.ensure_selection())
        self.assertEqual(c.session.symbols, ["BTC/USD", "SOL/USD"])
        self.assertEqual(c.status()["selection"]["kept"], "2025-12-06")
        self.assertIn("kept 2025-12-06", SessionTest.gap_rows(self)[0]["detail"])

    def test_collect_waits_without_symbols(self):
        s = SessionTest.make(self)
        s.symbols = []
        called = []

        async def connect(url):
            called.append(url)

        async def go():
            stop = asyncio.Event()
            t = asyncio.ensure_future(tlc_ws.collect(connect, s, stop, idle=0.01))
            await asyncio.sleep(0.1)
            stop.set()
            await asyncio.wait_for(t, 5)
        asyncio.run(go())
        self.assertEqual(called, [])

    def test_daily_snapshot(self):
        self.c = c = self.make()
        c.ensure_selection()
        c.health = FakeHealth()
        c.book_day = "2025-12-06"                                            # the clock has just passed 00:00 UTC
        self.run_housekeeping_once(c)
        s = c.session
        self.assertEqual(s.stats["daily_snapshots"], 1)
        out = s.take_outbox()
        self.assertEqual([(m["method"], m["params"]["symbol"]) for m in out],
                         [("unsubscribe", ["BTC/USD", "ETH/USD"]), ("subscribe", ["BTC/USD", "ETH/USD"])])
        self.assertTrue(out[1]["params"]["snapshot"])
        c.writer.close_all()
        d = os.path.join(self.root.root, "raw", "collector")
        marker = tlc_raw.read_records(os.path.join(d, os.listdir(d)[0]))
        self.assertEqual(json.loads(marker[0]["frame"])["event"], "daily_snapshot")
        s.on_frame("c1", snap_frame("BTC/USD"), NS + 5)
        self.assertEqual(SessionTest.gap_rows(self) if os.path.isfile(self.root.path("manifests", "gaps.csv")) else [],
                         [])                                                 # one symbol still waiting
        s.on_frame("c1", snap_frame("ETH/USD"), NS + 6)
        rows = SessionTest.gap_rows(self)
        self.assertEqual([r["reason"] for r in rows], ["daily snapshot"])
        self.assertEqual(rows[0]["to"], tlc_gaps.iso_ns(NS + 6))

    def test_outbox_is_sent_on_the_connection(self):
        s = SessionTest.make(self)
        sent = []

        class Fake:
            def __init__(self):
                self.n = 0

            async def send(self, m):
                sent.append(json.loads(m))

            async def recv(self):
                self.n += 1
                if self.n == 2:
                    s.daily_resubscribe(NS)
                if self.n == 4:
                    stop.set()
                await asyncio.sleep(0)
                return trade_frame("BTC/USD", 300 + self.n)

            async def close(self):
                pass

        async def connect(url):
            return Fake()

        async def go():
            global stop
            stop = asyncio.Event()
            await asyncio.wait_for(tlc_ws.collect(connect, s, stop), 5)
        asyncio.run(go())
        self.assertEqual([m["method"] for m in sent], ["subscribe", "subscribe", "unsubscribe", "subscribe"])

    def test_trade_ids_sorted_within_a_message(self):
        s = SessionTest.make(self)
        s.on_frame("c1", trade_frame("BTC/USD", 100), NS)
        msg = json.dumps({"channel": "trade", "type": "snapshot", "data": [
            {"symbol": "BTC/USD", "trade_id": t, "timestamp": "2025-12-07T00:00:03.000000Z"} for t in (103, 101, 102)]})
        s.on_frame("c1", msg, NS + 1)
        self.assertFalse(os.path.isfile(self.root.path("manifests", "gaps.csv")))
        self.assertEqual(s.tradeids.repeats, 0)
        self.assertEqual(s.tradeids.last["BTC/USD"][0], 103)

    def test_bounded_lists_and_daily_counts(self):
        s = SessionTest.make(self)
        for i in range(1005):
            s.on_frame("c1", json.dumps({"method": "subscribe", "success": i != 7, "error": "x" if i == 7 else None,
                                         "result": {"channel": "trade", "symbol": f"S{i}/USD"}}), NS + i)
        for i in range(1003):
            s.on_frame("c1", json.dumps({"channel": "status", "type": "update", "data": [
                {"api_version": "v2", "connection_id": i, "system": "online", "version": "2"}]}), NS + i)
        self.assertEqual((len(s.stats["acks"]), len(s.stats["connections"])), (1000, 1000))
        self.assertEqual(s.stats["subscribe_refused"], 1)
        s.writer.close_all()
        m = tlc_manifest.build(self.root, "2025-12-07")
        self.assertEqual((m["subscriptions"]["acks"], m["subscriptions"]["refused"]), (1005, 1))
        self.assertEqual(m["subscriptions"]["refused_detail"][0]["symbol"], "S7/USD")
        self.assertEqual(m["connections"]["count"], 1003)


# ---------------------------------------------------------------------------------------------- C2, C3, C4, §7a
HOSTS_C4 = HOSTS + "futures.kraken.com\nblog.example.org\nforum.example.org\n"


class RestGate:
    """Answers the REST URLs from a dict url -> list of (status, headers, body); records each call."""
    def __init__(self, answers, hosts=HOSTS_C4):
        self.answers, self.calls = answers, []
        self.real = tlc_gate.Gate(hosts)
        self.hosts = self.real.hosts

    def check_url(self, url, schemes=("https",)):
        return self.real.check_url(url, schemes)

    def request(self, url, timeout=30, max_bytes=None, conditional=None):
        self.real.check_url(url, ("https",))
        self.calls.append((url, dict(conditional or {})))
        q = self.answers[url]
        a = q.pop(0) if len(q) > 1 else q[0]
        if isinstance(a, Exception):
            raise a
        return a


def ap_body(pairs):
    return json.dumps({"error": [], "result": {k: {"altname": k, "wsname": w, "status": st}
                                               for k, (w, st) in pairs.items()}}).encode()


class C2C4(Scratch):
    def records(self, channel):
        d = os.path.join(self.root.root, "raw", channel)
        out = []
        for f in sorted(os.listdir(d)) if os.path.isdir(d) else []:
            out += tlc_raw.read_records(os.path.join(d, f))
        return out

    def test_status_transitions_with_bounds(self):
        ap = tlc_rest.KINDS["assetpairs"][0]
        ss = tlc_rest.KINDS["systemstatus"][0]
        g = RestGate({ap: [(200, {"ETag": "a"}, ap_body({"XXBTZUSD": ("XBT/USD", "online"), "ADAUSD": ("ADA/USD", "online")})),
                           (200, {}, ap_body({"XXBTZUSD": ("XBT/USD", "online"), "ADAUSD": ("ADA/USD", "online")})),
                           (503, {}, b""),
                           (200, {}, ap_body({"XXBTZUSD": ("XBT/USD", "online"), "ADAUSD": ("ADA/USD", "reduce_only"),
                                              "NEWUSD": ("NEW/USD", "online")}))],
                      ss: [(200, {}, b'{"error":[],"result":{"status":"online","timestamp":"x"}}'),
                           (200, {}, b'{"error":[],"result":{"status":"maintenance","timestamp":"y"}}')]})
        t = [1_765_065_600.0]
        w = tlc_raw.RawWriter(self.root, FakeGuard())
        o = tlc_rest.Observations(self.root, g, FakeGuard(), w, wall=lambda: t[0])
        self.assertEqual(o.kinds(), ["assetpairs", "systemstatus", "futures_tickers"])
        for k in range(4):
            o.record("assetpairs", o.fetch("assetpairs"))
            t[0] += 900
        o.record("systemstatus", o.fetch("systemstatus"))
        o.record("systemstatus", o.fetch("systemstatus"))
        w.close_all()
        with open(self.root.path("manifests", "status_transitions.csv"), encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
        got = [(r["kind"], r["key"], r["field"], r["old"], r["new"], r["last_poll_before"], r["first_poll_after"])
               for r in rows]
        self.assertEqual(got, [
            ("assetpairs", "ADAUSD", "status", "online", "reduce_only", "2025-12-07T00:15:00Z", "2025-12-07T00:45:00Z"),
            ("assetpairs", "NEWUSD", "listed", "absent", "online", "2025-12-07T00:15:00Z", "2025-12-07T00:45:00Z"),
            ("systemstatus", "*", "status", "online", "maintenance", "2025-12-07T01:00:00Z", "2025-12-07T01:00:00Z")])
        polls = [json.loads(r["frame"]) for r in self.records("rest_polls")]
        self.assertEqual([p["ok"] for p in polls if p["kind"] == "assetpairs"], [True, True, False, True])
        self.assertEqual([p["stored"] for p in polls if p["kind"] == "assetpairs"], [True, False, False, True])
        self.assertEqual(polls[0]["etag"], "a")
        self.assertEqual(len(self.records("rest_assetpairs")), 2)            # unchanged bodies aren't stored again
        self.assertEqual(len(self.records("rest_systemstatus")), 2)
        o2 = tlc_rest.Observations(self.root, g, FakeGuard(), w, wall=lambda: t[0])   # a restart keeps the state
        self.assertEqual(o2.state["systemstatus"]["items"]["*"]["status"], "maintenance")

    def test_futures_only_when_listed_and_counts(self):
        o = tlc_rest.Observations(self.root, RestGate({}, hosts=HOSTS), FakeGuard(), None)
        self.assertEqual(o.kinds(), ["assetpairs", "systemstatus"])
        body = json.dumps({"result": "success", "serverTime": "z", "tickers": [
            {"symbol": "PF_XBTUSD", "tag": "perpetual", "fundingRate": 1e-6, "openInterest": 5, "markPrice": 1},
            {"symbol": "FI_XBTUSD_251226", "tag": "month", "markPrice": 1},
            {"symbol": "in_xbtusd", "last": 1}]}).encode()
        g = RestGate({tlc_rest.FUTURES_TICKERS: [(200, {}, body)]})
        w = tlc_raw.RawWriter(self.root, FakeGuard())
        o = tlc_rest.Observations(self.root, g, FakeGuard(), w, wall=lambda: NS / 1e9)
        self.assertTrue(o.record("futures_tickers", o.fetch("futures_tickers")))
        w.close_all()
        self.assertEqual(json.loads(self.records("rest_polls")[0]["frame"])["count"], 1)
        m = tlc_manifest.build(self.root, "2025-12-07", rest_kinds=("assetpairs", "systemstatus", "futures_tickers"))
        self.assertEqual(m["scheduled"]["futures_tickers"]["per_contract"], {"PF_XBTUSD": 1})
        self.assertEqual(m["scheduled"]["futures_tickers"]["expected_per_contract"], 288)

    def test_gate_conditional_headers_only(self):
        gt = tlc_gate.Gate(HOSTS)
        gt.opener = lambda: self.fail("the gate must refuse before any network use")
        for bad in ({"Authorization": "x"}, {"If-None-Match": "a\r\nX: y"}, {"If-None-Match": ""}):
            with self.assertRaises(tlc_gate.GateError):
                gt.request("https://api.kraken.com/0/public/Time", conditional=bad)


RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>Listing A</title><link>https://blog.example.org/a</link><guid>id-a</guid><pubDate>Sun, 07 Dec 2025 00:10:00 GMT</pubDate><description>one</description></item>
<item><title>Listing B</title><link>https://other.example.net/b</link><pubDate>Sun, 07 Dec 2025 00:20:00 +0000</pubDate></item>
</channel></rss>"""
ATOM_FEED = b"""<feed xmlns="http://www.w3.org/2005/Atom"><title>x</title>
<entry><id>urn:1</id><title>Advisory</title><link rel="alternate" href="https://blog.example.org/x"/><updated>2025-12-07T00:30:00Z</updated></entry>
</feed>"""


class C3(Scratch):
    SRC = [{"name": "blog", "url": "https://blog.example.org/feed", "type": "rss", "poll_seconds": "60", "terms_note": ""},
           {"name": "forum", "url": "https://forum.example.org/latest.json", "type": "discourse_json",
            "poll_seconds": "120", "terms_note": ""}]

    def lines(self):
        d = self.root.path("firstseen")
        out = []
        for f in sorted(os.listdir(d)):
            with open(os.path.join(d, f), encoding="utf-8") as fh:
                out += [json.loads(x) for x in fh]
        return out

    def test_parsers(self):
        items = tlc_feeds.parse("rss", RSS)
        self.assertEqual([(i["guid_or_id"], i["url"], i["source_published_at"]) for i in items],
                         [("id-a", "https://blog.example.org/a", "2025-12-07T00:10:00Z"),
                          ("https://other.example.net/b", "https://other.example.net/b", "2025-12-07T00:20:00Z")])
        a = tlc_feeds.parse("atom", ATOM_FEED)
        self.assertEqual((a[0]["guid_or_id"], a[0]["url"], a[0]["source_published_at"]),
                         ("urn:1", "https://blog.example.org/x", "2025-12-07T00:30:00Z"))
        d = tlc_feeds.parse("discourse_json", json.dumps({"topic_list": {"topics": [
            {"id": 42, "slug": "aip-7", "title": "AIP 7", "created_at": "2025-12-07T00:05:00.000Z", "views": 3}]}}).encode(),
            "https://forum.example.org/latest.json")
        self.assertEqual((d[0]["guid_or_id"], d[0]["url"]), ("42", "https://forum.example.org/t/aip-7/42"))
        d2 = tlc_feeds.parse("discourse_json", json.dumps({"topic_list": {"topics": [
            {"id": 42, "slug": "aip-7", "title": "AIP 7", "created_at": "2025-12-07T00:05:00.000Z", "views": 99}]}}).encode(),
            "https://forum.example.org/latest.json")
        self.assertEqual(d[0]["content_sha256"], d2[0]["content_sha256"])       # counters don't make a new item
        with self.assertRaises(tlc_feeds.FeedError):
            tlc_feeds.parse("rss", b'<!DOCTYPE r [<!ENTITY a "aaaa">]><rss>&a;</rss>')
        with self.assertRaises(tlc_feeds.FeedError):
            tlc_feeds.parse("rss", b"<rss><channel>")

    def test_first_seen_bounds_dedup_revisions(self):
        rss2 = RSS.replace(b"<description>one</description>", b"<description>two</description>").replace(
            b"</channel>", b"<item><title>C</title><link>https://blog.example.org/c</link><guid>id-c</guid></item></channel>")
        g = RestGate({"https://blog.example.org/feed": [(200, {"ETag": '"v1"'}, RSS), (304, {}, b""), (304, {}, b""),
                                                        (200, {}, rss2)],
                      "https://blog.example.org/a": [(200, {}, b"<html>a1</html>"), (200, {}, b"<html>a1</html>"),
                                                     (200, {}, b"<html>a2</html>")]})
        t = [1_765_065_600.0]
        w = tlc_raw.RawWriter(self.root, FakeGuard())
        f = tlc_feeds.Feeds(self.root, g, FakeGuard(), w, self.SRC[:1], wall=lambda: t[0])
        for k in range(4):
            f.record("blog", f.fetch("blog"))
            t[0] += 60
        self.assertEqual(g.calls[1][1], {"If-None-Match": '"v1"'})            # conditional GET after an ETag
        self.assertEqual(g.calls[2][1], {"If-None-Match": '"v1"'})            # a 304 without an ETag keeps it
        L = [x for x in self.lines() if x["kind"] == "item"]
        self.assertEqual([(x["guid_or_id"], x["seen_lower_bound"], x["seen_upper_bound"], x["first_poll"]) for x in L], [
            ("id-a", None, "2025-12-07T00:00:00Z", True),
            ("https://other.example.net/b", None, "2025-12-07T00:00:00Z", True),
            ("id-a", "2025-12-07T00:02:00Z", "2025-12-07T00:03:00Z", False),   # same id, new content: a new record
            ("id-c", "2025-12-07T00:02:00Z", "2025-12-07T00:03:00Z", False)])
        self.assertEqual(L[2]["revision_of"], L[0]["content_sha256"])
        # revisions: each new id gets +1h, +24h, +7d; the off-list host is recorded as not fetched
        self.assertEqual(len(f.state["revisions"]), 9)
        t[0] += 7 * 86400
        for rev in f.due_revisions():
            f.record_revision(rev, f.fetch_page(rev))
        R = [x for x in self.lines() if x["kind"] == "revision"]
        a = [(x["step"], x["changed"]) for x in R if x["guid_or_id"] == "id-a"]
        self.assertEqual(a, [("+1h", True), ("+24h", False), ("+7d", True)])
        b = [x for x in R if x["guid_or_id"] == "https://other.example.net/b"]
        self.assertTrue(all(x["error"].startswith("not fetched") and x["status"] is None for x in b))
        self.assertEqual(f.state["revisions"], [])
        w.close_all()
        f2 = tlc_feeds.Feeds(self.root, g, FakeGuard(), w, self.SRC[:1])         # a restart keeps bounds and ids
        self.assertEqual(f2.state["sources"]["blog"]["last_poll"], "2025-12-07T00:03:00Z")

    def test_failed_poll_keeps_the_lower_bound(self):
        g = RestGate({"https://blog.example.org/feed": [(200, {}, RSS), ConnectionError("x"), (500, {}, b""),
                                                        (200, {}, RSS.replace(b"</channel>",
                                                         b"<item><guid>id-d</guid><link>https://blog.example.org/d</link></item></channel>"))]})
        t = [1_765_065_600.0]
        f = tlc_feeds.Feeds(self.root, g, FakeGuard(), tlc_raw.RawWriter(self.root, FakeGuard()), self.SRC[:1],
                            wall=lambda: t[0])
        oks = []
        for k in range(4):
            oks.append(f.record("blog", f.fetch("blog")))
            t[0] += 60
        self.assertEqual(oks, [True, False, False, True])
        d = [x for x in self.lines() if x["guid_or_id"] == "id-d"][0]
        self.assertEqual((d["seen_lower_bound"], d["seen_upper_bound"]), ("2025-12-07T00:00:00Z", "2025-12-07T00:03:00Z"))


class Sources(Scratch):
    def test_sources_csv_checked(self):
        gt = tlc_gate.Gate(HOSTS_C4)
        head = "name,url,type,poll_seconds,terms_note\n"
        good = "blog,https://blog.example.org/feed,rss,300,public feed\n"
        bad = {"off-list host": "x,https://elsewhere.example.net/f,rss,300,\n",
               "too often": "x,https://blog.example.org/f,rss,59,\n",
               "unknown type": "x,https://blog.example.org/f,html,300,\n",
               "duplicate name": good,
               "bad name": "Blog Feed,https://blog.example.org/f,rss,300,\n",
               "http": "x,http://blog.example.org/f,rss,300,\n"}
        path = os.path.join(self.root.root, "s.csv")
        with open(path, "w", encoding="utf-8") as f:
            f.write(head + good)
        self.assertEqual([r["name"] for r in run_collectors.load_sources(path, gt)], ["blog"])
        for why, line in bad.items():
            with open(path, "w", encoding="utf-8") as f:
                f.write(head + good + line)
            with self.assertRaises((ValueError, tlc_gate.GateError), msg=why):
                run_collectors.load_sources(path, gt)
        with open(path, "w", encoding="utf-8") as f:
            f.write("name,url,type\n")
        with self.assertRaises(ValueError):
            run_collectors.load_sources(path, gt)


class Scheduler(Scratch):
    def test_jobs_run_on_clock_multiples_and_failures_dont_stop_it(self):
        t = [1_765_065_600.0 - 0.5]
        self.c = c = CollectorTests.make(self, wall=lambda: t[0])
        calls = []
        c.jobs = lambda: [("a", 300, lambda: calls.append("a") or 1, lambda r: None),
                          ("bad", 300, lambda: 1 / 0, lambda r: None),
                          ("rec", 300, lambda: 2, lambda r: (_ for _ in ()).throw(ValueError("x")))]

        async def go():
            stop = asyncio.Event()
            task = asyncio.ensure_future(c.scheduled(stop))
            await asyncio.sleep(0.1)
            self.assertEqual(calls, [])                                     # 00:00 not reached yet
            t[0] += 1.0
            await asyncio.sleep(0.2)
            stop.set()
            await asyncio.wait_for(task, 5)
        orig = asyncio.wait_for

        async def fast(aw, timeout):                                        # don't sleep up to 30 s in the test
            return await orig(aw, min(timeout, 0.02))
        with unittest.mock.patch("run_collectors.asyncio.wait_for", fast):
            asyncio.run(go())
        self.assertEqual(calls, ["a"])
        self.assertEqual(c.job_errors, {"bad": {"count": 1, "last": "ZeroDivisionError"},
                                        "rec": {"count": 1, "last": "ValueError"}})
        c.lock.release()

    def tearDown(self):
        super().tearDown()


class Manifest7a(Scratch):
    def test_completeness_scheduled_timestamps_provenance(self):
        os.makedirs(self.root.path("selection"), exist_ok=True)
        with open(self.root.path("selection", "2025-12-07.json"), "w", encoding="utf-8") as f:
            json.dump({"symbols": ["BTC/USD", "ETH/USD", "ADA/USD"]}, f)
        clock = [{"utc": "x", "ok": True, "offset_s": -0.2, "uncertainty_s": 0.03},
                 {"utc": "x", "ok": True, "offset_s": 0.1, "uncertainty_s": 0.01, "discontinuity": True},
                 {"utc": "x", "ok": False}]
        os.makedirs(self.root.path("health", "clock"), exist_ok=True)
        with open(self.root.path("health", "clock", "2025-12-07.jsonl"), "w", encoding="ascii") as f:
            f.write("".join(json.dumps(r) + "\n" for r in clock))
        ing = [NS + 100]
        w = tlc_raw.RawWriter(self.root, FakeGuard(), clock_ns=lambda: ing[0])
        s = 10**9
        w.write("status", NS + 10 * s, "r1-c1", json.dumps({"channel": "status", "type": "update", "data": [
            {"api_version": "v2", "connection_id": 7, "system": "online", "version": "2"}]}))
        ing[0] = NS + 20 * s + 2_000_000                                     # a 2 ms ingestion lag
        w.write("trade", NS + 20 * s, "r1-c1", trade_frame("BTC/USD", 5, ts="2025-12-07T00:00:19.500000Z"))
        ing[0] = NS + 110 * s + 1_000_000
        w.write("heartbeat", NS + 110 * s, "r1-c1", '{"channel":"heartbeat"}')
        ing[0] = NS + 3700 * s
        w.write("book", NS + 3700 * s, "r2-c1", snap_frame("ETH/USD"))
        ing[0] = NS + 3760 * s
        w.write("heartbeat", NS + 3760 * s, "r2-c1", '{"channel":"heartbeat"}')
        for k, ok in (("assetpairs", True), ("assetpairs", False), ("systemstatus", True)):
            w.write("rest_polls", NS + 5 * s, "rest", json.dumps({"kind": k, "url": "https://api.kraken.com/x",
                                                                  "host": "api.kraken.com", "status": 200 if ok else 503,
                                                                  "ok": ok, "sha256": "ab" if ok else "", "etag": "e1"}))
        w.write("rest_polls", NS + 6 * s, "rest", json.dumps({"kind": "feed", "name": "blog", "url": "https://b/f",
                                                              "host": "b", "status": 304, "ok": True, "sha256": ""}))
        w.close_all()
        g = tlc_gaps.Gaps(self.root, FakeGuard())
        g.add("*", "all", "2025-12-06T23:59:00.000000Z", "2025-12-07T00:02:00.000000Z", "reconnect", "x")
        src = [{"name": "blog", "url": "https://b/f", "type": "rss", "poll_seconds": "120", "terms_note": ""}]
        m = tlc_manifest.build(self.root, "2025-12-07", sources=src)
        c = m["completeness"]
        self.assertEqual((c["symbols_selected"], c["symbols_with_trades"], c["symbols_with_book"]), (3, 1, 1))
        self.assertEqual(c["selected_without_data"], ["ADA/USD"])
        self.assertEqual(c["seconds_connected"]["any"], 100.0 + 60.0)        # two runs' connections, not merged
        self.assertEqual(c["seconds_connected"]["heartbeat"], 0.0)
        self.assertEqual(c["gap_minutes"]["total"], 2.0)                    # clipped to the day
        self.assertEqual(c["reconnects"], 1)
        sc = m["scheduled"]
        self.assertEqual(sc["assetpairs"], {"expected": 96, "actual": 1, "failed": 1})
        self.assertEqual(sc["systemstatus"]["expected"], 288)
        self.assertEqual(sc["feed:blog"], {"expected": 720, "actual": 1, "failed": 0})
        self.assertEqual(sc["clock"], {"expected": 144, "actual": 3, "ok": 2})
        self.assertEqual(sc["selection"], {"expected": 1, "actual": 1})
        ts = m["timestamps"]
        self.assertEqual((ts["exchange"]["first"], ts["exchange"]["last"]),        # book 00:00:01, trade 00:00:19.5
                         ("2025-12-07T00:00:01.000000Z", "2025-12-07T00:00:19.500000Z"))
        self.assertEqual(ts["ingestion_lag_ms"]["max"], 2.0)
        self.assertEqual((ts["clock"]["offset_min_s"], ts["clock"]["offset_max_s"], ts["clock"]["uncertainty_max_s"],
                          ts["clock"]["discontinuities"]), (-0.2, 0.1, 0.03, 1))
        pv = m["provenance"]
        self.assertEqual(pv["rest"]["assetpairs"]["status_counts"], {"200": 1, "503": 1})
        self.assertEqual(pv["rest"]["assetpairs"]["etags"], ["e1"])
        self.assertEqual(pv["websocket"]["connections"]["ids"][0]["api_version"], "v2")
        self.assertEqual(pv["websocket"]["endpoint"], "wss://ws.kraken.com/v2")
        paths = [f["path"] for f in m["files"]]
        self.assertIn("health/clock/2025-12-07.jsonl", paths)
        self.assertIn("selection/2025-12-07.json", paths)
        self.assertTrue(any(x.startswith("raw/rest_polls/") for x in paths))


# ---------------------------------------------------------------------------------------------- boundaries
class Boundaries(unittest.TestCase):
    STDLIB = {"argparse", "asyncio", "base64", "csv", "datetime", "decimal", "errno", "gzip", "hashlib", "html", "io",
              "json", "msvcrt", "fcntl", "os", "platform", "re", "shutil", "socket", "ssl", "stat", "statistics",
              "struct", "sys", "time", "urllib", "zlib", "importlib", "_winapi", "collections", "email", "xml"}

    def test_imports_only_stdlib_own_modules_and_websockets(self):
        for f in sorted(os.listdir(SRC)):
            if not f.endswith(".py"):
                continue
            tree = ast.parse(read_text(os.path.join(SRC, f)))
            for n in ast.walk(tree):
                mods = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                    [n.module] if isinstance(n, ast.ImportFrom) and n.module else []
                for m in mods:
                    top = m.split(".")[0]
                    self.assertTrue(top in self.STDLIB or top.startswith("tlc_") or top == "websockets",
                                    f"{f} imports {m}")

    def test_no_path_or_environment_tricks_and_no_trader_names(self):
        bad = ("sys.path", "os.environ", "getenv", "live.py", "autopilot", "challenge", "config.json", "ws-auth",
               "\\data\\", "data\\\\", "secrets", "exec(", "eval(", "subprocess")
        for f in sorted(os.listdir(SRC)):
            if f.endswith((".py", ".txt", ".csv", ".lock")):
                text = read_text(os.path.join(SRC, f))
                for b in bad:
                    self.assertNotIn(b, text, f"{f} contains {b!r}")

    def test_self_test_offline(self):
        tmp = tempfile.mkdtemp()
        try:
            out = io.StringIO()
            old = sys.stdout
            sys.stdout = out
            try:
                code = run_collectors.self_test(os.path.join(tmp, "root"), probe=False)
            finally:
                sys.stdout = old
            self.assertEqual(code, 0, out.getvalue())
            self.assertIn("SELF-TEST PASS", out.getvalue())
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
