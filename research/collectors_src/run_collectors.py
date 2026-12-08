"""R-13b public-data collector: C0 selection, C1 Kraken WebSocket v2 trade/book, C2 AssetPairs/SystemStatus status
transitions, C3 first-seen log of primary sources, C4 Kraken Futures tickers (only if futures.kraken.com is listed).
Research only: public data, no key, no account calls, nothing from the trader. Runtime contract:
research/specs/R-13b_RUNTIME_CONTRACT.md.

  <release>\\python\\python.exe -I -B <release>\\code\\run_collectors.py --root "E:\\tideline-research"
  ... run_collectors.py --root <root> --self-test

Status: SOURCE ONLY. Interim code check 2026-12-07 (K-1 to K-7 fixed); C2-C4 and the rest of the §7a manifest written
after it, not yet checked; not release-checked, not released, not installed. See README.md."""
import sys
sys.dont_write_bytecode = True                                          # never write __pycache__ into the release

import argparse, asyncio, datetime as dt, hashlib, json, os, platform, time  # noqa: E402

import tlc_clock, tlc_feeds, tlc_gaps, tlc_gate, tlc_health, tlc_lock, tlc_manifest, tlc_paths, tlc_raw  # noqa: E402
import tlc_rest, tlc_select, tlc_ws  # noqa: E402
from tlc_disk import DiskGuard  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
HOSTS, SOURCES = os.path.join(HERE, "hosts.txt"), os.path.join(HERE, "sources.csv")
SOURCE_COLS = ["name", "url", "type", "poll_seconds", "terms_note"]
SOURCE_TYPES = {"rss", "atom", "discourse_json"}
NAME_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789_-")


def load_sources(path, gate):
    """sources.csv rows; every URL must pass the gate (its host in hosts.txt)."""
    import csv
    with open(path, encoding="utf-8", newline="") as f:
        r = csv.DictReader(f)
        if r.fieldnames != SOURCE_COLS:
            raise ValueError(f"sources.csv header must be {','.join(SOURCE_COLS)}")
        rows = list(r)
    seen = set()
    for n, row in enumerate(rows, 2):
        gate.check_url(row["url"], ("https",))
        if row["type"] not in SOURCE_TYPES or not row["poll_seconds"].isdigit() or int(row["poll_seconds"]) < 60:
            raise ValueError(f"sources.csv line {n}: bad type or poll_seconds")
        name = row["name"] or ""
        if not name or len(name) > 40 or name in seen or not all(c in NAME_CHARS for c in name):
            raise ValueError(f"sources.csv line {n}: name must be unique, 1-40 of a-z 0-9 _ -")
        seen.add(name)
    return rows


def site_packages_hash():
    """sha256 of the sorted name==version list of installed distributions (importlib.metadata; no pip needed)."""
    from importlib import metadata
    names = sorted({f"{d.metadata['Name']}=={d.version}" for d in metadata.distributions() if d.metadata["Name"]})
    return hashlib.sha256("\n".join(names).encode()).hexdigest(), names


def self_test(root_dir, probe=True):
    ok = True

    def line(passed, what):
        nonlocal ok
        ok &= bool(passed)
        print(("PASS " if passed else "FAIL ") + what)

    print(f"python {platform.python_version()}")
    h, names = site_packages_hash()
    print(f"packages sha256 {h} ({len(names)}: {', '.join(names) or 'none'})")
    gate = None
    try:
        gate = tlc_gate.Gate.from_file(HOSTS)
        line(True, f"hosts.txt parses ({len(gate.hosts)} hosts, clock host set)")
    except (OSError, tlc_gate.GateError) as e:
        line(False, f"hosts.txt: {e}")
    if gate:
        try:
            rows = load_sources(SOURCES, gate)
            line(True, f"sources.csv parses and every host is in hosts.txt ({len(rows)} sources)")
        except (OSError, ValueError, tlc_gate.GateError) as e:
            line(False, f"sources.csv: {e}")
    try:
        root = tlc_paths.Root(root_dir)
        p = root.path("health", ".selftest")
        with open(p, "wb") as f:
            f.write(b"ok")
        os.remove(p)
        line(True, "root writable, no junctions or links")
        line(True, "monitoring link file present" if os.path.isfile(root.private_file("healthcheck_url.txt"))
             else "monitoring link file absent (runs without pings)")
    except (OSError, tlc_paths.PathError) as e:
        line(False, f"root: {e}")
    if gate and probe:
        try:
            st, _, body = gate.request("https://api.kraken.com/0/public/SystemStatus", timeout=20)
            line(st == 200 and not json.loads(body).get("error"), f"GET api.kraken.com SystemStatus (HTTP {st})")
        except Exception as e:                                          # noqa: BLE001
            line(False, f"GET api.kraken.com SystemStatus ({type(e).__name__})")
    print("SELF-TEST " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


class Collector:
    SELECT_RETRY = 3600                                                 # K-4: a failed selection is retried hourly
    MANIFEST_RETRY = 3600
    TICK = 60                                                           # housekeeping runs once a minute

    def __init__(self, root_dir, connect=None, select=tlc_select.select, wall=time.time, mono=time.monotonic,
                 guard=None, forbidden=tlc_paths.FORBIDDEN):
        self.gate = tlc_gate.Gate.from_file(HOSTS)
        self.sources = load_sources(SOURCES, self.gate)
        self.root = tlc_paths.Root(root_dir, forbidden=forbidden)
        self.lock = tlc_lock.Lock(self.root.path("health", "collector.lock"))
        self.guard = guard(self.root.root) if guard else DiskGuard(self.root.root)
        self.health = tlc_health.Health(self.root, self.gate, self.guard)
        self.clock = tlc_clock.Clock(self.root, self.guard, self.gate)
        self.gaps = tlc_gaps.Gaps(self.root, self.guard)
        self.writer = tlc_raw.RawWriter(self.root, self.guard, gaps=self.gaps)
        run_id = time.strftime("%Y%m%dT%H%M%SZ-", time.gmtime(wall()))   # conn_ids stay unique across restarts
        self.session = tlc_ws.Session(self.writer, self.gaps, tlc_gaps.TradeIds(self.gaps), [], run_id=run_id)
        self.rest = tlc_rest.Observations(self.root, self.gate, self.guard, self.writer, wall=wall)
        self.feeds = tlc_feeds.Feeds(self.root, self.gate, self.guard, self.writer, self.sources, wall=wall)
        self.job_errors = {}
        self.connect = connect or tlc_ws.Adapter(self.gate).connect
        self.select, self.wall, self.mono = select, wall, mono
        self.sel_day = None
        self.sel_kept = None                                            # the selection date in use, if not today's
        self.sel_failure = ""
        self.sel_retry_at = 0.0
        self.book_day = None                                            # the UTC day the book was last snapshotted
        self.manifest_retry_at = {}
        self.refused_reported = 0

    def _today(self):
        return dt.datetime.fromtimestamp(self.wall(), dt.timezone.utc).strftime("%Y-%m-%d")

    def newest_selection(self, before):
        """(date, selection) of the newest selection file dated before `before`, or (None, None)."""
        d = self.root.path("selection")
        names = sorted(f for f in os.listdir(d) if f.endswith(".json") and f[:10] < before) if os.path.isdir(d) else []
        for name in reversed(names):
            try:
                with open(os.path.join(d, name), encoding="utf-8") as f:
                    sel = json.load(f)
                if sel.get("symbols"):
                    return name[:10], sel
            except (OSError, ValueError):
                continue
        return None, None

    def ensure_selection(self):
        """Today's selection: read it if written, else make it (C0). Returns True if the symbols changed.
        K-4: if C0 fails, keep the newest selection (on a first start with none, run idle), record the failure in
        gaps.csv and status.json, and retry hourly."""
        day = self._today()
        if day == self.sel_day or self.mono() < self.sel_retry_at:
            return False
        p = self.root.path("selection", f"{day}.json")
        sel = None
        if os.path.isfile(p):
            try:
                with open(p, encoding="utf-8") as f:
                    sel = json.load(f)
            except (OSError, ValueError):
                sel = None
        if sel is None:
            try:
                sel = self.select(self.gate)
            except Exception as e:                                      # noqa: BLE001 (recorded; retried hourly)
                self.sel_retry_at = self.mono() + self.SELECT_RETRY
                kept, old = ((self.sel_kept or self.sel_day), None) if self.session.symbols else self.newest_selection(day)
                self.sel_failure = f"selection failed ({type(e).__name__}), kept {kept or 'none'}"
                self.gaps.add("*", "selection", tlc_gaps.iso_ns(int(self.wall() * 1e9)), "", "selection failed",
                              f"{type(e).__name__}; kept {kept or 'none'}; retry in 1 hour")
                if old is not None:
                    self.sel_kept = kept
                    self.session.symbols = list(old["symbols"])
                    return True
                return False
            body = (json.dumps(sel, indent=1, sort_keys=True) + "\n").encode()
            if self.guard.allow_write(len(body)):
                def write():
                    with open(p, "wb") as f:
                        f.write(body)
                    self.guard.wrote(len(body))
                self.guard.attempt("selection", write)                  # K-2: a refused write is skipped
        self.sel_day, self.sel_kept, self.sel_failure, self.sel_retry_at = day, None, "", 0.0
        changed = sel["symbols"] != self.session.symbols
        self.session.symbols = list(sel["symbols"])
        return changed

    def status(self):
        st = self.session.stats
        return {"symbols": len(self.session.symbols), "frames": st["frames"], "by_channel": st["by_channel"],
                "malformed": st["malformed"], "reconnects": st["reconnects"], "resyncs": st["resyncs"],
                "checksum_pass": st["checksum_pass"], "checksum_mismatch": st["checksum_mismatch"],
                "subscribe_refused": st["subscribe_refused"], "last_refused": self.session.last_refused,
                "daily_snapshots": st["daily_snapshots"], "crash_tail_cuts": self.writer.tail_cuts,
                "dropped_by_disk_guard": self.writer.dropped, "gaps": self.gaps.count,
                "write_errors": self.guard.write_errors, "clock_fresh": self.clock.fresh(),
                "rest": self.rest.stats, "feeds": self.feeds.stats, "revisions_pending": len(self.feeds.state["revisions"]),
                "job_errors": self.job_errors,
                "selection": {"day": self.sel_day, "kept": self.sel_kept, "failure": self.sel_failure}}

    def data_frames(self):
        """K-3: health counts trade and book frames only (heartbeats arrive even when nothing is subscribed)."""
        by = self.session.stats["by_channel"]
        return by.get("trade", 0) + by.get("book", 0)

    async def housekeeping(self, stop, restart):
        last_frames, last_frame_t = -1, self.mono()
        next_clock = 0.0
        if self.book_day is None:
            self.book_day = self._today()                               # the connection's own snapshot covers today
        while not stop.is_set():
            now = self.mono()
            if now >= next_clock:
                await asyncio.to_thread(self.clock.check)
                next_clock = now + 600
            utc = dt.datetime.fromtimestamp(self.wall(), dt.timezone.utc)
            today = utc.strftime("%Y-%m-%d")
            if today != self.book_day:                                  # K-5: each UTC day starts with a snapshot
                self.book_day = today
                self.session.daily_resubscribe(int(self.wall() * 1e9))
            if utc.hour == 0 and utc.minute >= 10 or utc.hour > 0 or not self.session.symbols:   # C0 at 00:10 UTC
                if await asyncio.to_thread(self.ensure_selection):
                    restart.set()
            yday = (utc - dt.timedelta(days=1)).strftime("%Y-%m-%d")
            if (utc.hour >= 2 and now >= self.manifest_retry_at.get(yday, 0.0)  # after the next day's T00 file is complete
                    and not os.path.isfile(self.root.path("manifests", f"{yday}.json"))):
                self.writer.close_all()
                if await asyncio.to_thread(tlc_manifest.write, self.root, self.guard, yday, self.sources,
                                           tuple(self.rest.kinds())) is None:
                    self.manifest_retry_at[yday] = now + self.MANIFEST_RETRY
            frames = self.data_frames()
            if frames != last_frames:
                last_frames, last_frame_t = frames, now
            self.guard.allow_write(0)
            refused = self.session.stats["subscribe_refused"]
            healthy = (not self.guard.tripped and now - last_frame_t <= 120 and self.clock.fresh())
            if refused > self.refused_reported:                         # K-3: every new refusal sends /fail
                self.refused_reported = refused
                await asyncio.to_thread(self.health.fail, f"subscribe refused ({refused} since start)")
            elif not self.session.symbols and not self.health.failed_sent:
                await asyncio.to_thread(self.health.fail, "no symbol selection: " + (self.sel_failure or "none yet"))
            elif self.guard.tripped and not self.health.failed_sent:
                await asyncio.to_thread(self.health.fail, "disk guard: " + self.guard.reason)
            elif now - last_frame_t > 300 and not self.health.failed_sent:
                await asyncio.to_thread(self.health.fail, "no trade or book frames for 5 minutes")
            elif healthy:
                await asyncio.to_thread(self.health.success)
            self.health.write_status(self.status())
            try:
                await asyncio.wait_for(stop.wait(), self.TICK)
            except asyncio.TimeoutError:
                pass

    # ------------------------------------------------------------------ C2, C3, C4: scheduled public REST observations
    def jobs(self):
        """(name, period seconds, network part, record part). The network part runs in a worker thread; the record
        part (all writes) runs on the collector's own thread, so the writers are never used from two threads."""
        out = []
        for kind in self.rest.kinds():
            out.append((f"rest:{kind}", tlc_rest.KINDS[kind][1], lambda k=kind: self.rest.fetch(k),
                        lambda r, k=kind: self.rest.record(k, r)))
        for src in self.sources:
            n = src["name"]
            out.append((f"feed:{n}", int(src["poll_seconds"]), lambda n=n: self.feeds.fetch(n),
                        lambda r, n=n: self.feeds.record(n, r)))
        return out

    def _next(self, period):
        """The next wall-clock multiple of the period (polls line up with the clock, so a day has exactly 86,400 / period
        of them)."""
        return (int(self.wall() // period) + 1) * period

    async def scheduled(self, stop, max_revisions=10):
        jobs = self.jobs()
        nxt = {j[0]: self._next(j[1]) for j in jobs}
        next_rev = 0.0
        while not stop.is_set():
            now = self.wall()
            due = [j for j in jobs if now >= nxt[j[0]]]
            if due:
                got = await asyncio.gather(*(asyncio.to_thread(j[2]) for j in due), return_exceptions=True)
                for j, r in zip(due, got):
                    self._record_job(j[0], j[3], r)
                    nxt[j[0]] = self._next(j[1])
            if now >= next_rev:                                         # C3 revisions: +1 h, +24 h, +7 d
                revs = self.feeds.due_revisions()[:max_revisions]
                got = await asyncio.gather(*(asyncio.to_thread(self.feeds.fetch_page, r) for r in revs),
                                           return_exceptions=True)
                for rev, r in zip(revs, got):
                    self._record_job("revision", lambda x, rev=rev: self.feeds.record_revision(rev, x), r)
                next_rev = now + 60
            wake = min(list(nxt.values()) + [next_rev]) - self.wall()
            try:
                await asyncio.wait_for(stop.wait(), max(0.05, min(wake, 30)))
            except asyncio.TimeoutError:
                pass

    def _record_job(self, name, record, result):
        """A job's failure is recorded (status.json, job_errors) and never ends the collector."""
        try:
            if isinstance(result, BaseException):
                raise result
            record(result)
        except Exception as e:                                          # noqa: BLE001 (recorded; the next poll retries)
            rec = self.job_errors.setdefault(name, {"count": 0, "last": ""})
            rec["count"] += 1
            rec["last"] = type(e).__name__

    async def main(self, stop=None):
        stop, restart = stop or asyncio.Event(), asyncio.Event()
        await asyncio.to_thread(self.ensure_selection)
        try:
            await asyncio.gather(tlc_ws.collect(self.connect, self.session, stop, restart=restart),
                                 self.housekeeping(stop, restart), self.scheduled(stop))
        finally:
            self.writer.close_all()
            self.health.write_status(self.status())
            self.lock.release()


def main(argv=None):
    ap = argparse.ArgumentParser(description="R-13b public-data collector (research only)")
    ap.add_argument("--root", required=True, help="research data root, e.g. E:\\tideline-research")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    if a.self_test:
        return self_test(a.root)
    try:
        c = Collector(a.root)
    except tlc_lock.AlreadyRunning:
        print("another collector is already running; exiting")
        return 3
    try:
        asyncio.run(c.main())
    except KeyboardInterrupt:
        return 0
    except Exception as e:                                              # noqa: BLE001 (fatal: /fail first, then exit)
        c.health.fail(f"fatal: {type(e).__name__}")
        raise
    return 0


if __name__ == "__main__":
    sys.exit(main())
