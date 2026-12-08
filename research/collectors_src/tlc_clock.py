"""Clock file (R-13b, every 10 minutes): one SNTP query to the clock host in hosts.txt (UDP 123, through the gate),
giving the offset and its uncertainty (half the round-trip delay), plus discontinuities: the wall clock and the
monotonic clock disagreeing by more than 1 s between two checks. health\\clock\\YYYY-MM-DD.jsonl, one line per check."""
import datetime as dt, json, socket, struct, time

NTP_EPOCH = 2208988800                   # seconds from 1900-01-01 to 1970-01-01


def _ntp_ts(b):
    sec, frac = struct.unpack("!II", b)
    return sec - NTP_EPOCH + frac / 2**32


def sntp(gate, timeout=5.0, sock_factory=socket.socket, wall=time.time):
    """{'offset_s', 'uncertainty_s', 'delay_s', 'stratum'} from one query, or raises OSError/ValueError."""
    host, port = gate.clock_target()
    pkt = bytearray(48)
    pkt[0] = (0 << 6) | (4 << 3) | 3                                     # LI 0, version 4, client
    with sock_factory(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        t1 = wall()
        s.sendto(bytes(pkt), (host, port))
        data, _ = s.recvfrom(512)
        t4 = wall()
    if len(data) < 48:
        raise ValueError("short SNTP reply")
    mode, stratum = data[0] & 7, data[1]
    if mode != 4 or stratum == 0:
        raise ValueError(f"bad SNTP reply (mode {mode}, stratum {stratum})")
    t2, t3 = _ntp_ts(data[32:40]), _ntp_ts(data[40:48])
    delay = (t4 - t1) - (t3 - t2)
    return {"offset_s": ((t2 - t1) + (t3 - t4)) / 2, "delay_s": delay, "uncertainty_s": delay / 2, "stratum": stratum}


class Clock:
    def __init__(self, root, guard, gate, wall=time.time, mono=time.monotonic, query=sntp):
        self.root, self.guard, self.gate, self.wall, self.mono, self.query = root, guard, gate, wall, mono, query
        self.prev = None
        self.last_ok = None

    def check(self):
        w, m = self.wall(), self.mono()
        rec = {"utc": dt.datetime.fromtimestamp(w, dt.timezone.utc).isoformat(timespec="milliseconds")}
        if self.prev is not None:
            jump = (w - self.prev[0]) - (m - self.prev[1])
            rec["wall_minus_monotonic_s"] = jump
            rec["discontinuity"] = abs(jump) > 1.0
        self.prev = (w, m)
        try:
            rec.update(self.query(self.gate))
            rec["ok"] = True
            self.last_ok = m
        except (OSError, ValueError) as e:
            rec.update({"ok": False, "error": type(e).__name__})
        line = (json.dumps(rec) + "\n").encode("ascii")
        if self.guard.allow_write(len(line)):
            def write():
                self.root.makedirs("health", "clock")
                with open(self.root.path("health", "clock", rec["utc"][:10] + ".jsonl"), "ab") as f:
                    f.write(line)
                self.guard.wrote(len(line))
            self.guard.attempt("clock", write)                          # K-2: a refused write is skipped, not fatal
        return rec

    def fresh(self, max_age=1200):
        return self.last_ok is not None and self.mono() - self.last_ok <= max_age
