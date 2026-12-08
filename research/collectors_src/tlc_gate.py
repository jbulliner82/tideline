"""The host gate (R-13b runtime contract §5): every network connection the collector makes goes through here.

hosts.txt (in the release, beside this file; admin-write only): one exact host name per line for HTTPS/WSS on port 443,
and exactly one line `ntp <host>` for the UDP 123 clock check. `#` starts a comment. No wildcards, no IP addresses.
Defence in depth, not containment: the OS firewall is the containment (Ops & Security).

Allowed: https:// and wss:// to a listed host on port 443, no user info in the URL; UDP 123 to the clock host. Redirects
are re-checked; proxies from the environment or registry are never used; certificate checks always on."""
import re, ssl, urllib.error, urllib.parse, urllib.request

HOST_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")
UA = "research-collector/1.0"
MAX_BYTES = 32 * 1024 * 1024
CONDITIONAL = ("If-None-Match", "If-Modified-Since")                  # the only request headers a caller may add


class GateError(Exception):
    pass


def parse_hosts(text):
    """(set of HTTPS/WSS hosts, clock host). Raises GateError on anything it doesn't understand."""
    hosts, ntp = set(), []
    for n, line in enumerate(text.splitlines(), 1):
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        if len(parts) == 2 and parts[0] == "ntp":
            h = parts[1].lower()
            if not HOST_RE.match(h) or re.fullmatch(r"[0-9.]+", h):
                raise GateError(f"hosts.txt line {n}: bad clock host")
            ntp.append(h)
        elif len(parts) == 1:
            h = parts[0].lower()
            if not HOST_RE.match(h) or re.fullmatch(r"[0-9.]+", h):
                raise GateError(f"hosts.txt line {n}: not an exact host name")
            hosts.add(h)
        else:
            raise GateError(f"hosts.txt line {n}: expected '<host>' or 'ntp <host>'")
    if len(ntp) != 1:
        raise GateError(f"hosts.txt needs exactly one 'ntp <host>' line (found {len(ntp)})")
    if not hosts:
        raise GateError("hosts.txt lists no hosts")
    return hosts, ntp[0]


class Gate:
    def __init__(self, hosts_text):
        self.hosts, self.ntp_host = parse_hosts(hosts_text)

    @classmethod
    def from_file(cls, path):
        with open(path, encoding="ascii") as f:
            return cls(f.read())

    def check_url(self, url, schemes=("https", "wss")):
        """The parsed URL if allowed, else GateError. Port must be absent or 443."""
        u = urllib.parse.urlsplit(url)
        if u.scheme not in schemes:
            raise GateError(f"scheme {u.scheme!r} not allowed")
        if u.username is not None or u.password is not None or "@" in u.netloc:
            raise GateError("user info in URL not allowed")
        host = (u.hostname or "").lower()
        if host not in self.hosts:
            raise GateError(f"host {host!r} not in hosts.txt")
        try:
            port = u.port
        except ValueError as e:
            raise GateError(f"bad port: {e}") from None
        if port not in (None, 443):
            raise GateError(f"port {port} not allowed")
        return u

    def clock_target(self):
        return (self.ntp_host, 123)

    def opener(self):
        gate = self

        class Redirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                gate.check_url(urllib.parse.urljoin(req.full_url, newurl), ("https",))
                return super().redirect_request(req, fp, code, msg, headers, newurl)

        return urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                           urllib.request.HTTPSHandler(context=ssl.create_default_context()), Redirect())

    def request(self, url, data=None, timeout=30, max_bytes=MAX_BYTES, conditional=None):
        """(status, headers, body) for an HTTPS GET (or POST with data). Reads at most max_bytes. `conditional` may give
        If-None-Match / If-Modified-Since (and nothing else): a 304 comes back as (304, headers, b"")."""
        self.check_url(url, ("https",))
        headers = {"User-Agent": UA}
        for k, v in (conditional or {}).items():
            if k not in CONDITIONAL or not isinstance(v, str) or not v or not v.isprintable():
                raise GateError(f"header {k!r} not allowed")
            headers[k] = v
        req = urllib.request.Request(url, data=data, headers=headers)
        try:
            with self.opener().open(req, timeout=timeout) as r:
                body = r.read(max_bytes + 1)
                if len(body) > max_bytes:
                    raise GateError("response larger than the limit")
                return r.status, dict(r.headers), body
        except urllib.error.HTTPError as e:
            return e.code, dict(e.headers or {}), b""
