"""H-017 Step 0 helper (outcome-blind): prove a vesting schedule was public before an unlock, from the Internet Archive.

  snap BASE URL [--before YYYYMMDD]   earliest (or latest before a date) archived copy of URL with HTTP 200: fetch the
                                      original bytes (Wayback `id_`), keep them under data/research/h017_step0/raw/,
                                      append a row to research/step0/h017_sources.csv
  text FILE                           print the visible text of a kept copy (for reading the schedule)

Reads no price, volume or return. Writes only data/research/h017_step0/ and research/step0/h017_sources.csv."""
import csv, datetime as dt, hashlib, html.parser, json, os, sys, time, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "research", "h017_step0", "raw")
SOURCES = os.path.join(ROOT, "research", "step0", "h017_sources.csv")
UA = {"User-Agent": "research-fetch/1.0"}
COLS = ["base", "asked_url", "archived_url", "snapshot_utc", "original", "mimetype", "bytes", "sha256", "file",
        "fetched_at", "note"]


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def get(url, timeout=90, tries=4):
    err = None
    for a in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()
        except Exception as e:                                    # noqa: BLE001 (retried, then raised)
            err = e
            time.sleep(10 * (a + 1) if getattr(e, "code", None) == 429 else 3 * (a + 1))
    raise err


def cdx(url, before=None):
    """Archived copies of url with status 200: the earliest, or the latest at or before `before` (YYYYMMDD)."""
    q = {"url": url, "output": "json", "filter": "statuscode:200", "fl": "timestamp,original,mimetype,digest"}
    if before:
        q.update({"to": before, "limit": "-1"})                   # last capture up to that date
    else:
        q.update({"limit": "1"})                                  # first capture
    rows = json.loads(get("https://web.archive.org/cdx/search/cdx?" + urllib.parse.urlencode(q)) or b"[]")
    if len(rows) < 2 and not url.endswith("*"):                   # query strings vary (e.g. Medium's ?gi=): by prefix
        q.update({"url": url + "*", "limit": "2000"})
        rows = json.loads(get("https://web.archive.org/cdx/search/cdx?" + urllib.parse.urlencode(q)) or b"[]")
        hits = sorted(rows[1:], key=lambda r: r[0])
        if before:
            hits = [r for r in hits if r[0][:8] <= before]
        return hits[-1:] if before else hits[:1]
    return rows[1:] if rows else []


def snap(base, url, before=None, note=""):
    hits = cdx(url, before)
    if not hits:
        row = {"base": base, "asked_url": url, "archived_url": "", "snapshot_utc": "", "original": "", "mimetype": "",
               "bytes": 0, "sha256": "", "file": "", "fetched_at": now(), "note": ("no archived copy" +
               (f" at or before {before}" if before else "") + (f"; {note}" if note else ""))}
    else:
        ts, orig, mime, _ = hits[-1] if before else hits[0]
        aurl = f"https://web.archive.org/web/{ts}id_/{orig}"
        body = get(aurl)
        h = hashlib.sha256(body).hexdigest()
        os.makedirs(RAW, exist_ok=True)
        fn = f"{base}_{ts}_{h[:12]}" + (".pdf" if "pdf" in mime else ".html")
        with open(os.path.join(RAW, fn), "wb") as f:
            f.write(body)
        row = {"base": base, "asked_url": url, "archived_url": aurl,
               "snapshot_utc": dt.datetime.strptime(ts, "%Y%m%d%H%M%S").strftime("%Y-%m-%d %H:%M:%S"),
               "original": orig, "mimetype": mime, "bytes": len(body), "sha256": h, "file": fn, "fetched_at": now(),
               "note": note}
    new = not os.path.exists(SOURCES)
    with open(SOURCES, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS, lineterminator="\n")
        if new:
            w.writeheader()
        w.writerow(row)
    print(json.dumps(row))
    return row


class _Text(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.skip += 1
        if tag in ("p", "br", "li", "tr", "h1", "h2", "h3", "h4", "div", "td", "th"):
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.out.append(data.strip() + " ")


def text(fn):
    p = fn if os.path.isabs(fn) else os.path.join(RAW, fn)
    t = _Text()
    t.feed(open(p, "rb").read().decode("utf-8", "replace"))
    lines = [ln.strip() for ln in "".join(t.out).splitlines() if ln.strip()]
    print("\n".join(lines))


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "snap":
        before = a[a.index("--before") + 1] if "--before" in a else None
        snap(a[1], a[2], before)
    elif a and a[0] == "text":
        text(a[1])
    else:
        print(__doc__)
