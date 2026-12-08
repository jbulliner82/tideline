"""C2 (listing status and exchange status) and C4 (Kraken Futures public tickers): scheduled public REST observations.

C2, R-13b: AssetPairs every 15 minutes, SystemStatus every 5 minutes. Each status TRANSITION is stored with its bounds:
the last poll that showed the old state and the first poll that showed the new one. A poll shows when Kraken's status
changed in our view, not when a listing became effective. Transitions go to manifests\\status_transitions.csv
(append-only): a pair appearing, disappearing or changing `status`, and SystemStatus changing.
C4, R-13b: the Futures `tickers` list (funding, open interest, mark price for every perpetual) every 5 minutes; it runs
only when futures.kraken.com is in hosts.txt (R-13b: C4 after C1-C3 are stable).

Every poll, ok or not, writes one record to raw\\rest_polls (the collector's own record: kind, url, host, status, error
class, sha256 and size of the body, ETag and Last-Modified, whether the body was stored). Bodies go to
raw\\rest_<kind> exactly as received: SystemStatus and tickers every time, AssetPairs only when its sha256 differs from
the last one stored, because it rarely changes and is ~1 MB. Content is research data only: parsed as JSON, never
executed or rendered."""
import csv, hashlib, json, os, time, urllib.parse

API = "https://api.kraken.com/0/public/"
FUTURES_TICKERS = "https://futures.kraken.com/derivatives/api/v3/tickers"
KINDS = {                                   # kind -> (url, period in seconds)
    "assetpairs": (API + "AssetPairs", 900),
    "systemstatus": (API + "SystemStatus", 300),
    "futures_tickers": (FUTURES_TICKERS, 300),
}
STORE_ONLY_CHANGED = {"assetpairs"}
TRANSITION_COLS = ["kind", "key", "wsname", "field", "old", "new", "last_poll_before", "first_poll_after"]
STATE_KEEP = ("assetpairs", "systemstatus")


def iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


def body_frame(body):
    """The body as the raw writer stores it: text if it is UTF-8 (kept exactly), else bytes (base64)."""
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        return body


class Observations:
    def __init__(self, root, gate, guard, writer, wall=time.time):
        self.root, self.gate, self.guard, self.writer, self.wall = root, gate, guard, writer, wall
        self.state_path = root.path("health", "rest_state.json")
        self.state = self._load()
        self.last_stored = {}                                   # kind -> sha256 of the last body stored
        self.stats = {k: {"ok": 0, "failed": 0, "transitions": 0} for k in KINDS}

    def kinds(self):
        """The kinds this release polls: C4 only if its host is listed."""
        out = ["assetpairs", "systemstatus"]
        if urllib.parse.urlsplit(FUTURES_TICKERS).hostname in self.gate.hosts:
            out.append("futures_tickers")
        return out

    def _load(self):
        try:
            with open(self.state_path, encoding="utf-8") as f:
                s = json.load(f)
            return {k: s[k] for k in STATE_KEEP if isinstance(s.get(k), dict)}
        except (OSError, ValueError):
            return {}

    def _save(self):
        body = json.dumps(self.state, sort_keys=True).encode("utf-8")
        part = self.root.path("health", ".rest_state.json.partial")

        def write():
            with open(part, "wb") as f:
                f.write(body)
            os.replace(part, self.state_path)
            return True
        self.guard.attempt("rest_state", write)

    def fetch(self, kind):
        """Network part (runs in a worker thread): (time, status, headers, body, error class)."""
        url = KINDS[kind][0]
        t = self.wall()
        try:
            st, headers, body = self.gate.request(url, timeout=20)
            return t, st, headers, body, ""
        except Exception as e:                                  # noqa: BLE001 (recorded as a failed poll)
            return t, None, {}, b"", type(e).__name__

    def record(self, kind, fetched):
        """Store the poll and its body, then find transitions (runs on the collector's own thread)."""
        t, st, headers, body, err = fetched
        url = KINDS[kind][0]
        sha = hashlib.sha256(body).hexdigest() if body else ""
        ok = st == 200 and bool(body)
        result = None
        if ok:
            try:
                j = json.loads(body)
                result = self._result(kind, j)
            except ValueError:
                ok, err = False, "not JSON"
        if result is None and ok:
            ok, err = False, err or "error in response"
        store = bool(body) and (kind not in STORE_ONLY_CHANGED or sha != self.last_stored.get(kind))
        t_ns = int(t * 1e9)
        if store and self.writer.write(f"rest_{kind}", t_ns, "rest", body_frame(body)):
            self.last_stored[kind] = sha
        else:
            store = False
        lower = {k.lower(): v for k, v in (headers or {}).items()}
        self.writer.write("rest_polls", t_ns, "rest", json.dumps({
            "kind": kind, "url": url, "host": urllib.parse.urlsplit(url).hostname, "status": st, "error": err,
            "ok": ok, "sha256": sha, "bytes": len(body), "stored": store, "etag": lower.get("etag", ""),
            "last_modified": lower.get("last-modified", ""), "count": _count(kind, result) if ok else None},
            sort_keys=True))
        self.stats[kind]["ok" if ok else "failed"] += 1
        if ok and kind in STATE_KEEP:
            self._transitions(kind, result, iso(t))
        return ok

    @staticmethod
    def _result(kind, j):
        if not isinstance(j, dict):
            return None
        if kind == "futures_tickers":
            return j.get("tickers") if j.get("result") == "success" and isinstance(j.get("tickers"), list) else None
        if j.get("error"):
            return None
        return j.get("result") if isinstance(j.get("result"), dict) else None

    def _transitions(self, kind, result, now):
        if kind == "assetpairs":
            cur = {k: {"status": str(v.get("status", "")), "wsname": str(v.get("wsname", ""))}
                   for k, v in result.items() if isinstance(v, dict)}
        else:
            cur = {"*": {"status": str(result.get("status", "")), "wsname": ""}}
        prev = self.state.get(kind)
        rows = []
        if prev:
            before, old = prev["poll"], prev["items"]
            for key in sorted(set(old) | set(cur)):
                a, b = old.get(key), cur.get(key)
                ws = (b or a)["wsname"]
                if a is None:
                    rows.append([kind, key, ws, "listed", "absent", b["status"], before, now])
                elif b is None:
                    rows.append([kind, key, ws, "listed", a["status"], "absent", before, now])
                elif a["status"] != b["status"]:
                    rows.append([kind, key, ws, "status", a["status"], b["status"], before, now])
        if rows:
            self.stats[kind]["transitions"] += len(rows)
            self._append(rows)
        self.state[kind] = {"poll": now, "items": cur}
        self._save()

    def _append(self, rows):
        path = self.root.path("manifests", "status_transitions.csv")

        def write():
            new = not os.path.exists(path)
            with open(path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f, lineterminator="\n")
                if new:
                    w.writerow(TRANSITION_COLS)
                w.writerows(rows)
            return True
        self.guard.attempt("status_transitions.csv", write)


def _count(kind, result):
    """Items in a good response: pairs, 1 for SystemStatus, perpetual contracts for the tickers."""
    if kind == "futures_tickers":
        return sum(1 for x in result if isinstance(x, dict) and (x.get("tag") == "perpetual" or "fundingRate" in x))
    if kind == "assetpairs":
        return len(result)
    return 1
