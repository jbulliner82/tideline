"""QUEUE item 2c: Step 0 data for H-015 (GDELT), H-019 (CoinGecko sectors), H-020 (Wikipedia pageviews).
Outcome-blind: nothing here reads a price or a return. Frozen lists live in research/step0/ (committed, sha256 in
research/step0/RUN_LOG.md before any fetch that depends on them); raw responses go to data/research/<source>/.

  python research/step0_collect.py freeze-gdelt      write gdelt_queries.csv from coins.csv, log its sha256
  python research/step0_collect.py fetch-gdelt       TimelineVol + TimelineVolRaw, 2017-01-01 -> 2024-11-30
  python research/step0_collect.py resolve-wiki      coin -> English Wikipedia article (titles only), freeze wiki_map.csv
  python research/step0_collect.py fetch-wiki        daily user pageviews, 2015-07-01 -> 2024-11-30
  python research/step0_collect.py fetch-coingecko   each coin's category list, once
  python research/step0_collect.py freeze-sectors    keep sector/use-case categories by name only, freeze sector_map.csv
Requests carry a generic User-Agent; failures are logged, never skipped silently."""
import csv, datetime as dt, hashlib, json, os, sys, time, urllib.error, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
S0 = os.path.join(HERE, "step0")
RAW = os.path.join(ROOT, "data", "research")
UA = {"User-Agent": "research-fetch/1.0"}
LOG = os.path.join(S0, "RUN_LOG.md")
START, END = "20170101000000", "20241130235959"


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def log(line):
    with open(LOG, "a", encoding="utf-8", newline="\n") as f:
        f.write(f"- {now()} {line}\n")
    print(line, flush=True)


def coins():
    return list(csv.DictReader(open(os.path.join(S0, "coins.csv"), encoding="utf-8")))


def get(url, timeout=90):
    return urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout).read()


def fetch_logged(url, dest, failures, key, retries=5, pause=6.0, check=None, wait429=None):
    """Download url to dest (bytes, sha256 into a .meta.json); on final failure append to the failures CSV.
    wait429(attempt) -> seconds to wait after a 429 (default 30 x attempt number)."""
    if os.path.exists(dest) and os.path.getsize(dest) > 0:
        return "have"
    err = ""
    for a in range(retries):
        try:
            body = get(url)
            if check:
                check(body)
            open(dest, "wb").write(body)
            json.dump({"url": url, "fetched_at": now(), "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()},
                      open(dest + ".meta.json", "w"), indent=1)
            time.sleep(pause)
            return "ok"
        except Exception as e:                                       # noqa: BLE001 (logged, retried)
            err = f"{type(e).__name__}: {str(e)[:160]}"
            code = getattr(e, "code", None)
            if code == 404:
                break                                                # no such data: retrying won't help
            time.sleep((wait429(a) if wait429 else 30 * (a + 1)) if code == 429 else pause * (a + 2))
    new = not os.path.exists(failures)
    with open(failures, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["key", "url", "attempts", "last_error", "utc"])
        w.writerow([key, url, retries, err, now()])
    return "failed"


# ------------------------------------------------------------------ H-015 GDELT
def freeze_gdelt():
    out = os.path.join(S0, "gdelt_queries.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["base", "query", "excluded_reason"])
        for c in coins():
            w.writerow([c["base"], c["gdelt_query"], c["gdelt_excluded_reason"]])
    log(f"FROZEN gdelt_queries.csv sha256 {sha(out)} (before any GDELT fetch). Modes per GDELT's DOC 2.0 API page: "
        f"TimelineVol (share of all monitored coverage, primary), TimelineVolRaw (article counts)")


def check_gdelt(body):
    j = json.loads(body)
    if "timeline" not in j:
        raise ValueError("no timeline in response: " + body[:120].decode("utf-8", "replace"))


def fetch_gdelt():
    rows = list(csv.DictReader(open(os.path.join(S0, "gdelt_queries.csv"), encoding="utf-8")))
    d = os.path.join(RAW, "gdelt_step0"); os.makedirs(d, exist_ok=True)
    fails = os.path.join(d, "gdelt_failures.csv")
    queries = sorted({r["query"] for r in rows if r["query"]})
    counts = {}
    for q in queries:
        qid = hashlib.sha256(q.encode()).hexdigest()[:12]
        for mode in ("TimelineVol", "TimelineVolRaw"):
            url = "https://api.gdeltproject.org/api/v2/doc/doc?" + urllib.parse.urlencode(
                {"query": q, "mode": mode, "startdatetime": START, "enddatetime": END, "format": "json"})
            # GDELT answered 429 on ~40% of requests at 20 s spacing with 30-150 s backoff (Dec 7, attempts 1-2):
            # 30 s spacing, up to 8 attempts, 429 backoff 60, 120, 180, 240, 300, 300, 300 s.
            st = fetch_logged(url, os.path.join(d, f"{qid}_{mode}.json"), fails, f"{q} | {mode}", retries=8, pause=30.0,
                              check=check_gdelt, wait429=lambda a: min(60 * (a + 1), 300))
            counts[st] = counts.get(st, 0) + 1
            print(st, mode, q, flush=True)
    json.dump({hashlib.sha256(q.encode()).hexdigest()[:12]: q for q in queries}, open(os.path.join(d, "query_ids.json"), "w"), indent=1)
    log(f"GDELT fetch: {len(queries)} unique queries x 2 modes: {counts}")


# ------------------------------------------------------------------ H-020 Wikipedia
def resolve_wiki():
    """Titles only, batched (50 per request, Wikipedia's limit), with backoff on 429."""
    out = os.path.join(S0, "wiki_map.csv")
    cs = coins()
    def cands(c):                                       # listed titles, then the same suffixed forms for every coin
        out = [t.strip() for t in c["wiki_candidates"].split(";") if t.strip()]
        for suf in ("cryptocurrency", "blockchain", "blockchain platform"):
            t = f"{c['name'].split(' (')[0]} ({suf})"
            if t not in out:
                out.append(t)
        return out
    titles = sorted({t for c in cs for t in cands(c)})
    info = {}                                          # asked title -> (final title or None, note)
    for i in range(0, len(titles), 50):
        batch = titles[i:i + 50]
        url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(
            {"action": "query", "titles": "|".join(batch), "redirects": 1, "prop": "pageprops", "ppprop": "disambiguation",
             "format": "json", "formatversion": 2})
        for a in range(6):
            try:
                j = json.loads(get(url)); break
            except urllib.error.HTTPError as e:
                if e.code != 429 or a == 5:
                    raise
                time.sleep(30 * (a + 1))
        q = j["query"]
        norm = {n["from"]: n["to"] for n in q.get("normalized", [])}
        red = {r["from"]: r["to"] for r in q.get("redirects", [])}
        pages = {p["title"]: p for p in q["pages"]}
        for t in batch:
            t1 = norm.get(t, t); t2 = red.get(t1, t1); p = pages.get(t2, {})
            if not p or p.get("missing"):
                info[t] = (None, f"'{t}' missing")
            elif p.get("pageprops", {}).get("disambiguation") is not None:
                info[t] = (None, f"'{t}' is a disambiguation page")
            elif t2 != t1 and t1.split(" (")[0].split()[0].lower() not in t2.lower():
                info[t] = (None, f"'{t}' redirects to '{t2}', not the coin's article (rejected)")
            else:
                info[t] = (t2, f"'{t}'" + (f" redirects to '{t2}'" if t2 != t1 else ""))
        time.sleep(5)
    rows = []
    for c in cs:
        got, notes = "", []
        for t in cands(c):
            art, note = info[t]; notes.append(note)
            if art:
                got = art; break
        rows.append({"base": c["base"], "article": got, "how": "; ".join(notes) or "no candidate title"})
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["base", "article", "how"], lineterminator="\n"); w.writeheader(); w.writerows(rows)
    log(f"wiki_map.csv resolved (titles only, before any pageview): {sum(1 for r in rows if r['article'])} of {len(rows)} coins")


def wiki_titles():
    """Each mapped article plus every redirect to it (titles only), frozen before pageviews. Pageviews are recorded under
    the title as it was when viewed, so a renamed article's earlier views sit under its old title (now a redirect);
    H-020 sums the article and its redirects."""
    rows = list(csv.DictReader(open(os.path.join(S0, "wiki_map.csv"), encoding="utf-8")))
    arts = sorted({r["article"] for r in rows if r["article"]})
    out = []
    for i in range(0, len(arts), 50):
        params = {"action": "query", "titles": "|".join(arts[i:i + 50]), "prop": "redirects", "rdlimit": "max",
                  "rdnamespace": 0, "format": "json", "formatversion": 2}
        while True:
            j = json.loads(get("https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(params)))
            for p in j["query"]["pages"]:
                for r in p.get("redirects", []):
                    out.append((p["title"], r["title"], "redirect"))
            if "continue" not in j:
                break
            params.update(j["continue"]); time.sleep(3)
        time.sleep(3)
    out += [(a, a, "article") for a in arts]
    path = os.path.join(S0, "wiki_titles.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["article", "title", "kind"]); w.writerows(sorted(set(out)))
    log(f"FROZEN wiki_titles.csv sha256 {sha(path)}: {len(arts)} articles + {len(set(out)) - len(arts)} redirects "
        f"(titles only, before any pageview is read). H-020 sums each article with its redirects")


def fetch_wiki():
    d = os.path.join(RAW, "wiki_step0"); os.makedirs(d, exist_ok=True)
    fails = os.path.join(d, "wiki_failures.csv")
    probe = os.path.join(d, "_probe_Bitcoin.json")                   # the series' real start date
    fetch_logged("https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/Bitcoin/daily/20150101/20150731",
                 probe, fails, "probe Bitcoin")
    first = json.load(open(probe))["items"][0]["timestamp"] if os.path.exists(probe) else "unknown"
    log(f"Wikimedia per-article pageviews: first day served for 'Bitcoin' (asked from 2015-01-01) = {first}")
    titles = sorted({r["title"] for r in csv.DictReader(open(os.path.join(S0, "wiki_titles.csv"), encoding="utf-8"))})
    counts = {}
    for t in titles:
        q = urllib.parse.quote(t.replace(" ", "_"), safe="")
        url = f"https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/en.wikipedia/all-access/user/{q}/daily/20150701/20241130"
        st = fetch_logged(url, os.path.join(d, hashlib.sha256(t.encode()).hexdigest()[:12] + ".json"), fails, t, pause=2.0)
        counts[st] = counts.get(st, 0) + 1
        print(st, t, flush=True)
    log(f"Wikipedia pageviews fetch ({len(titles)} titles; 404 = no views recorded under that title in the window): {counts}")


# ------------------------------------------------------------------ H-019 CoinGecko
def fetch_coingecko():
    d = os.path.join(RAW, "coingecko_step0"); os.makedirs(d, exist_ok=True)
    fails = os.path.join(d, "coingecko_failures.csv")
    counts = {}
    for cid in sorted({c["coingecko_id"] for c in coins() if c["coingecko_id"]}):
        url = (f"https://api.coingecko.com/api/v3/coins/{cid}?localization=false&tickers=false&market_data=false"
               "&community_data=false&developer_data=false&sparkline=false")
        st = fetch_logged(url, os.path.join(d, cid + ".json"), fails, cid, pause=13.0, check=lambda b: json.loads(b)["categories"])
        counts[st] = counts.get(st, 0) + 1
        print(st, cid, flush=True)
    log(f"CoinGecko categories fetch (fetch date {dt.date.today()}): {counts}")


DROP_WORDS = ("portfolio", "ecosystem", "launchpad", "launchpool", "binance", "coinbase", "investor", "holdings",
              "token standard", "erc", "bep", "brc-20", "spl", "fdv", "made in", "alleged", "airdrop", "index",
              "capital", "ventures", "labs portfolio", "a16z", "paradigm", "pantera", "multicoin", "galaxy", "dwf",
              "delphi", "polychain", "animoca", "dcg", "gmci", "world liberty", "bridged", "wrapped", "stablecoin",
              "listing", "hackathon", "tokenized", "us strategic", "proof of", "mineable", "coin98",
              "murad picks", "base native", "avalanche l1", "doggone doggerel", "parody", "celebrity", "political")


def freeze_sectors():
    d = os.path.join(RAW, "coingecko_step0")
    rows, allcats = [], {}
    for c in coins():
        p = os.path.join(d, c["coingecko_id"] + ".json")
        cats = json.load(open(p, encoding="utf-8"))["categories"] if c["coingecko_id"] and os.path.exists(p) else None
        for cat in (cats or []):
            if cat:
                allcats[cat] = allcats.get(cat, 0) + 1
        rows.append((c["base"], c["coingecko_id"], cats))
    keep = {cat for cat in allcats if not any(w in cat.lower() for w in DROP_WORDS)}
    with open(os.path.join(S0, "coingecko_categories_all.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["category", "coins", "kept"])
        for cat in sorted(allcats):
            w.writerow([cat, allcats[cat], cat in keep])
    out = os.path.join(S0, "sector_map.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f, lineterminator="\n"); w.writerow(["base", "coingecko_id", "sectors", "note"])
        for b, cid, cats in rows:
            w.writerow([b, cid, ";".join(sorted(c for c in (cats or []) if c in keep)),
                        "no CoinGecko data" if cats is None else ("" if any(c in keep for c in cats) else "no sector category")])
    log(f"FROZEN sector_map.csv sha256 {sha(out)} ({len(keep)} of {len(allcats)} category names kept, by name only)")


# ------------------------------------------------------------------ H-021 listing announcements (Binance)
BINANCE = "https://www.binance.com/bapi/composite/v1/public/cms/article/list/query?type=1&catalogId=48&pageSize=50&pageNo={}"


def fetch_binance():
    """Binance's official 'New Cryptocurrency Listing' announcement feed (catalog 48), every page, raw."""
    d = os.path.join(RAW, "binance_step0"); os.makedirs(d, exist_ok=True)
    fails = os.path.join(d, "binance_failures.csv")
    first = json.loads(get(BINANCE.format(1)))["data"]["catalogs"][0]
    pages = -(-first["total"] // 50)
    counts = {}
    for pg in range(1, pages + 1):
        st = fetch_logged(BINANCE.format(pg), os.path.join(d, f"page_{pg:03d}.json"), fails, f"page {pg}", pause=4.0,
                          check=lambda b: json.loads(b)["data"]["catalogs"][0]["articles"])
        counts[st] = counts.get(st, 0) + 1
    log(f"Binance listing-announcement feed: total {first['total']} articles, {pages} pages: {counts}")


def freeze_binance_events():
    """Spot listings announced by Binance on segment-A dates, for coins with a Kraken USD pair and >= 30 days of Kraken
    history at the announcement. Uses titles, publication times and Kraken first-bar dates only (no prices)."""
    import re
    d = os.path.join(RAW, "binance_step0")
    arts = {}
    for f in sorted(os.listdir(d)):
        if f.startswith("page_") and f.endswith(".json") and not f.endswith(".meta.json"):
            for a in json.load(open(os.path.join(d, f), encoding="utf-8"))["data"]["catalogs"][0]["articles"]:
                arts[a["code"]] = a
    man = json.load(open(os.path.join(RAW, "kraken", "MANIFEST.json"), encoding="utf-8"))
    first_usd = {}
    for r in man["pairs"]:
        if r["interval"] == 1440 and r["quote"] == "USD":
            first_usd[r["base"]] = min(first_usd.get(r["base"], r["first_bar"]), r["first_bar"])
    lo = dt.datetime(2020, 8, 31, tzinfo=dt.timezone.utc).timestamp(); hi = dt.datetime(2024, 12, 1, tzinfo=dt.timezone.utc).timestamp()
    spot = re.compile(r"^(Binance Will List|Introducing .+ on Binance (Launchpool|Launchpad|HODLer Airdrops))", re.I)
    rows, seen = [], 0
    for a in sorted(arts.values(), key=lambda a: a["releaseDate"]):
        t = a["releaseDate"] / 1000
        if not (lo <= t < hi) or not spot.search(a["title"]):
            continue
        seen += 1
        for tk in re.findall(r"\(([A-Z0-9]{2,12})\)", a["title"]):
            base = symbols_alias(tk)
            if tk == "LUNA" and "Terra 2.0" in a["title"]:
                base = "LUNA2"                       # Terra 2.0 trades on Kraken as LUNA2, not the old LUNA
            fb = first_usd.get(base)
            keep = fb is not None and t - fb >= 30 * 86400
            rows.append({"announced_utc": dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%d %H:%M"),
                         "ticker": tk, "kraken_base": base, "kept": keep,
                         "why": "kept" if keep else ("no Kraken USD pair" if fb is None else "< 30 days of Kraken history"),
                         "title": a["title"], "source": f"https://www.binance.com/en/support/announcement/{a['code']}",
                         "time_from": "Binance CMS feed releaseDate (publication time, ms)"})
    out = os.path.join(S0, "events_binance.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n"); w.writeheader(); w.writerows(rows)
    log(f"FROZEN events_binance.csv sha256 {sha(out)}: {seen} spot-listing announcements on segment-A dates, "
        f"{len(rows)} coin mentions, {sum(r['kept'] for r in rows)} kept (Kraken USD pair, >= 30 days of history). No price read")


def symbols_alias(tk):
    return {"XBT": "BTC", "XDG": "DOGE"}.get(tk, tk)


_CMDS = {"fetch-binance": fetch_binance, "freeze-binance-events": freeze_binance_events}


if __name__ == "__main__":
    {"freeze-gdelt": freeze_gdelt, "fetch-gdelt": fetch_gdelt, "resolve-wiki": resolve_wiki, "wiki-titles": wiki_titles, "fetch-wiki": fetch_wiki,
     "fetch-coingecko": fetch_coingecko, "freeze-sectors": freeze_sectors, **_CMDS}[sys.argv[1]]()
