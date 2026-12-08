"""Raw frames (R-13b C1 and runtime contract §7c): every received frame, as received, including malformed ones.

raw\\<channel>\\YYYY-MM-DDTHH.jsonl.gz, one file per channel per ARRIVAL hour (UTC), all symbols together. One JSON
object per line: arrival_ns (wall clock at the socket read), ingestion_ns (wall clock at the write), conn_id, frame
(the text frame exactly as received). A binary frame is kept as frame_b64 instead (see RAW_FORMAT.md). Each file is a
series of complete gzip members: the member is closed every MEMBER_SECONDS or MEMBER_BYTES, so a crash loses at most
the open member. Writes stop while the disk guard is tripped (the caller records the gap).

Crash tails (code check K-1): the first time a process opens an existing hour file, it checks that the file ends with
a complete member. If it doesn't (the last process stopped mid-member), the file is cut back to the end of its last
complete member before anything is appended, and the cut is recorded in gaps.csv ("crash tail cut", bytes removed).
The readers (iter_records, read_records) never raise on damage: a member that doesn't end cleanly gives its complete
lines up to the next member, and lines that aren't JSON objects are counted, not returned."""
import base64, datetime as dt, gzip, json, os, re, time, zlib

from tlc_gaps import iso_ns

CHANNEL_RE = re.compile(r"^[a-z0-9_]{1,32}$")
MEMBER_SECONDS, MEMBER_BYTES = 60, 4 * 1024 * 1024
CHUNK = 1 << 20
MAGIC = bytes((0x1F, 0x8B, 0x08))                     # the first bytes of a gzip member (deflate)


def hour_name(ns):
    return dt.datetime.fromtimestamp(ns / 1e9, dt.timezone.utc).strftime("%Y-%m-%dT%H") + ".jsonl.gz"


class RawWriter:
    def __init__(self, root, guard, clock_ns=time.time_ns, mono=time.monotonic, gaps=None):
        self.root, self.guard, self.clock_ns, self.mono, self.gaps = root, guard, clock_ns, mono, gaps
        self.open = {}                                   # channel -> [name, GzipFile, opened_at, bytes]
        self.checked = set()                             # hour files this process has checked for a crash tail
        self.dropped = 0
        self.written = 0
        self.tail_cuts = 0

    def write(self, channel, arrival_ns, conn_id, frame):
        """True if written; False if the disk guard refused it (counted in .dropped)."""
        if not CHANNEL_RE.match(channel):
            raise ValueError(f"bad channel name {channel!r}")
        rec = {"arrival_ns": int(arrival_ns), "ingestion_ns": 0, "conn_id": conn_id}
        if isinstance(frame, (bytes, bytearray)):
            rec["frame_b64"] = base64.b64encode(bytes(frame)).decode("ascii")
        else:
            rec["frame"] = frame
        rec["ingestion_ns"] = int(self.clock_ns())
        line = (json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8", "surrogatepass")
        if not self.guard.allow_write(len(line)):
            self.dropped += 1
            self.close_all()
            return False
        name = hour_name(arrival_ns)
        h = self.open.get(channel)
        if h and (h[0] != name or self.mono() - h[2] >= MEMBER_SECONDS or h[3] >= MEMBER_BYTES):
            self._close(channel)
            h = None
        try:
            if h is None:
                self.root.makedirs("raw", channel)
                path = self.root.path("raw", channel, name)
                if path not in self.checked:
                    self._repair(channel, name, path, arrival_ns)
                    self.checked.add(path)
                f = gzip.open(path, "ab")
                h = self.open[channel] = [name, f, self.mono(), 0]
            h[1].write(line)
        except OSError as e:
            self._close(channel, failed=True)
            if self.guard.write_failed(e):
                self.dropped += 1
                return False
            raise
        h[3] += len(line)
        self.guard.wrote(len(line))
        self.written += 1
        return True

    def _repair(self, channel, name, path, arrival_ns):
        """K-1: cut a crash tail (an incomplete last member) before appending, and record the cut."""
        if not os.path.isfile(path) or os.path.getsize(path) == 0:
            return
        removed, last_ns = repair_tail(path)
        if removed:
            self.tail_cuts += 1
            self.guard.wrote(-removed)
            if self.gaps is not None:
                self.gaps.add("*", channel, iso_ns(last_ns) if last_ns else "", iso_ns(arrival_ns), "crash tail cut",
                              f"raw/{channel}/{name}: {removed} bytes removed (an incomplete gzip member)")

    def _close(self, channel, failed=False):
        h = self.open.pop(channel, None)
        if h:
            if failed:                                   # the member may be incomplete: check the file at next open
                self.checked.discard(self.root.path("raw", channel, h[0]))
            try:
                h[1].close()
            except OSError as e:
                self.checked.discard(self.root.path("raw", channel, h[0]))
                if not self.guard.write_failed(e):
                    raise

    def close_all(self):
        for c in list(self.open):
            self._close(c)


# ------------------------------------------------------------------------------------------- reading raw files
def _member(f, start, end, sink=None):
    """Decode the gzip member starting at byte `start`, reading no further than `end`. Returns the offset just after
    it if it is complete (trailer and CRC checked), else None. Decoded bytes go to sink as they come."""
    d = zlib.decompressobj(31)
    pos = start
    try:
        while pos < end:
            f.seek(pos)
            chunk = f.read(min(CHUNK, end - pos))
            if not chunk:
                break
            out = d.decompress(chunk)
            if sink is not None and out:
                sink(out)
            if d.eof:
                return pos + len(chunk) - len(d.unused_data)
            pos += len(chunk)
        if sink is not None:
            out = d.flush()
            if out:
                sink(out)
    except zlib.error:
        pass
    return None


def _next_magic(f, start, end):
    pos = start
    while pos < end:
        f.seek(pos)
        buf = f.read(min(CHUNK + 2, end - pos))
        i = buf.find(MAGIC)
        if i >= 0:
            return pos + i
        if len(buf) <= 2:
            return None
        pos += len(buf) - 2
    return None


def _next_complete(f, start, end):
    """The first offset at or after `start` where a complete member begins, or None."""
    q = _next_magic(f, start, end)
    while q is not None and _member(f, q, end) is None:
        q = _next_magic(f, q + 1, end)
    return q


def members(f, size):
    """Yield (start, stop, complete, payload) for each gzip member of an open raw file. A member that doesn't end
    cleanly (a crash) runs to where the next complete member begins, or to the end of the file; its payload is what
    decodes from its own bytes, up to the next member header, so nothing after it leaks in."""
    pos = 0
    while pos < size:
        buf = []
        stop = _member(f, pos, size, buf.append)
        if stop is not None:
            yield pos, stop, True, b"".join(buf)
            pos = stop
            continue
        q = _next_complete(f, pos + 1, size)
        end = q if q is not None else size
        own = _next_magic(f, pos + 1, end) or end
        buf = []
        _member(f, pos, own, buf.append)
        yield pos, end, False, b"".join(buf)
        pos = end


def _lines(payload, complete, info):
    parts = payload.split(b"\n")
    tail = parts.pop()                                   # after the last newline: empty unless the member was cut
    if tail:
        info["cut_lines"] += 1
    for line in parts:
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except ValueError:
            info["bad_lines"] += 1
            continue
        if isinstance(r, dict):
            yield r
        else:
            info["bad_lines"] += 1


def iter_records(path, info=None):
    """Every record of one raw file, in order, never raising on damage. `info` (a dict) gets the counts:
    members, bad_members (incomplete), bad_lines (not a JSON object), cut_lines (a line a crash cut off)."""
    info = {} if info is None else info
    for k in ("members", "bad_members", "bad_lines", "cut_lines"):
        info.setdefault(k, 0)
    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        for _, _, complete, payload in members(f, size):
            info["members"] += 1
            info["bad_members"] += not complete
            yield from _lines(payload, complete, info)


def read_records(path, info=None):
    """iter_records as a list."""
    return list(iter_records(path, info))


def repair_tail(path):
    """If the file doesn't end with a complete member, cut it back to the end of its last complete member.
    Returns (bytes removed, arrival_ns of the last record kept or None)."""
    with open(path, "r+b") as f:
        size = os.fstat(f.fileno()).st_size
        last_end, last_ns = 0, None
        for _, stop, complete, payload in members(f, size):
            if complete:
                last_end = stop
                for line in reversed(payload.split(b"\n")):
                    if line.strip():
                        try:
                            last_ns = int(json.loads(line)["arrival_ns"])
                        except (ValueError, KeyError, TypeError):
                            pass
                        break
        if last_end >= size:
            return 0, last_ns
        f.truncate(last_end)
        return size - last_end, last_ns
