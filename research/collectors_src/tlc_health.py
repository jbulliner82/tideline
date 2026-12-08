"""Health and the monitoring link (R-13b runtime contract §3).

<root>\\private\\healthcheck_url.txt is read once at start (missing: run without pings, and say so). Its host must be in
hosts.txt. A success ping once a minute while healthy (trade or book frames in the last 2 minutes, not heartbeats;
clock file fresh; disk guard not tripped); /fail with a short reason (<= 200 bytes, no URLs, no collected content)
when a subscription is refused, there is no symbol selection, the guard trips, no trade or book frames arrive for 5
minutes, or before a fatal exit. The URL is never written anywhere: health files say only
"ping ok/failed", and an error is recorded by its class name only."""
import datetime as dt, json, os, re, time

import tlc_gate


def clean_reason(text):
    t = re.sub(r"[a-z]+://\S+", "[url]", str(text))
    t = re.sub(r"[^\x20-\x7e]", "?", t)
    return t.encode("ascii")[:200]


class Health:
    def __init__(self, root, gate, guard, wall=time.time, mono=time.monotonic):
        self.root, self.gate, self.guard, self.wall, self.mono = root, gate, guard, wall, mono
        self._url = None
        self.ping_state = "no monitoring link"
        p = root.private_file("healthcheck_url.txt")
        if os.path.isfile(p):
            with open(p, encoding="ascii", errors="replace") as f:
                url = f.read().strip()
            try:
                gate.check_url(url, ("https",))
                self._url = url
                self.ping_state = "link read"
            except tlc_gate.GateError:
                self.ping_state = "monitoring link refused (host not in hosts.txt or not https)"
        self.last_ping = None
        self.failed_sent = False

    @property
    def has_link(self):
        return self._url is not None

    def _send(self, suffix="", body=None):
        if not self._url:
            return False
        try:
            st, _, _ = self.gate.request(self._url + suffix, data=body, timeout=15, max_bytes=4096)
            ok = 200 <= st < 300
        except Exception as e:                                         # noqa: BLE001 (recorded by class name only)
            ok, self.ping_state = False, f"ping failed ({type(e).__name__})"
            return False
        self.ping_state = "ping ok" if ok else "ping failed"
        return ok

    def success(self):
        self.last_ping = self.mono()
        self.failed_sent = False
        return self._send()

    def fail(self, reason):
        self.failed_sent = True
        return self._send("/fail", clean_reason(reason))

    def write_status(self, status):
        """health\\status.json: the collector's own view. Never contains the monitoring URL."""
        status = dict(status, utc=dt.datetime.fromtimestamp(self.wall(), dt.timezone.utc).isoformat(timespec="seconds"),
                      monitoring=self.ping_state, disk_guard={"tripped": self.guard.tripped, "reason": self.guard.reason})
        body = (json.dumps(status, indent=1, sort_keys=True) + "\n").encode("utf-8")
        if self._url and self._url.encode() in body:
            raise RuntimeError("status would contain the monitoring link")
        p, part = self.root.path("health", "status.json"), self.root.path("health", ".status.json.partial")

        def write():
            with open(part, "wb") as f:
                f.write(body)
            os.replace(part, p)
            return True
        return self.guard.attempt("status.json", write) is True           # K-2: a refused write is skipped
