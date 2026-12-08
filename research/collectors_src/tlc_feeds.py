"""C3: primary sources, first-seen log (R-13b C3, runtime contract §7c).

Each source in sources.csv (name, url, type rss/atom/discourse_json, poll_seconds, terms_note) is polled every
poll_seconds (at least 60), with If-None-Match / If-Modified-Since when the source gave an ETag or Last-Modified.
Every item gets one line in firstseen\\YYYY-MM-DD.jsonl (the day of seen_upper_bound):
  source, guid_or_id, url, title, source_published_at, seen_lower_bound (the last good poll without it),
  seen_upper_bound (the first good poll with it), content_sha256, plus kind "item", first_poll (true when no earlier
  poll of that source exists, so the lower bound is unknown) and revision_of (the earlier content hash when a known id
  comes back with new content).
First-seen is a bound on OUR discovery, not the true first public availability.
- guid_or_id: RSS guid (else link), Atom id, the Discourse topic id as a string (§7c).
- content_sha256: sha256 of the item as the feed gives it (the RSS item or Atom entry element as parsed and
  re-serialised; for Discourse the topic's id, title, slug and created_at, because its counters change all the time).
- De-duplication is by (source, guid_or_id, content_sha256), never by URL alone.
- Revisions: each new item's own page is fetched at +1 h, +24 h and +7 d (only if its host is in hosts.txt). Each
  fetch writes a kind "revision" line with the body's sha256 and whether it changed; a changed body is stored in
  raw\\feed_pages.
Feed bodies go to raw\\rest_feeds when they differ from the last one stored for that source; every poll writes a
record to raw\\rest_polls. All content is untrusted research data: parsed as XML or JSON, never executed, rendered
or handed to an AI agent as instructions. XML with entity declarations is refused before parsing."""
import datetime as dt, email.utils, hashlib, json, os, time, urllib.parse
import xml.etree.ElementTree as ET

ATOM = "{http://www.w3.org/2005/Atom}"
REVISION_STEPS = (("+1h", 3600), ("+24h", 86400), ("+7d", 7 * 86400))
KNOWN_KEEP = 3000                                        # keys remembered per source
MAX_FEED_BYTES = 8 * 1024 * 1024


class FeedError(ValueError):
    pass


def iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _text(el):
    return (el.text or "").strip() if el is not None else ""


def _date(s):
    """An RSS (RFC 822) or ISO date as ISO UTC, or the original string if it can't be read."""
    s = (s or "").strip()
    if not s:
        return ""
    try:
        d = email.utils.parsedate_to_datetime(s)
    except (TypeError, ValueError, IndexError):
        try:
            d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except ValueError:
            return s
    if d.tzinfo is None:
        return s
    return d.astimezone(dt.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _sha(b):
    return hashlib.sha256(b).hexdigest()


def parse(kind, body, base_url=""):
    """Items of one feed body: [{guid_or_id, url, title, source_published_at, content_sha256}]."""
    if kind in ("rss", "atom"):
        if b"<!ENTITY" in body:
            raise FeedError("entity declarations refused")
        try:
            root = ET.fromstring(body)
        except ET.ParseError as e:
            raise FeedError(f"XML: {e}") from None
        items = []
        if kind == "rss":
            for it in root.iter("item"):
                link = _text(it.find("link"))
                guid = _text(it.find("guid")) or link
                if guid:
                    items.append({"guid_or_id": guid, "url": link, "title": _text(it.find("title")),
                                  "source_published_at": _date(_text(it.find("pubDate"))),
                                  "content_sha256": _sha(ET.tostring(it, encoding="utf-8"))})
        else:
            for e in root.iter(ATOM + "entry"):
                link = ""
                for ln in e.findall(ATOM + "link"):
                    if ln.get("rel", "alternate") == "alternate":
                        link = ln.get("href", "")
                        break
                guid = _text(e.find(ATOM + "id")) or link
                if guid:
                    items.append({"guid_or_id": guid, "url": link, "title": _text(e.find(ATOM + "title")),
                                  "source_published_at": _date(_text(e.find(ATOM + "published"))
                                                               or _text(e.find(ATOM + "updated"))),
                                  "content_sha256": _sha(ET.tostring(e, encoding="utf-8"))})
        return items
    if kind == "discourse_json":
        try:
            j = json.loads(body)
        except ValueError as e:
            raise FeedError(f"JSON: {e}") from None
        topics = (j.get("topic_list") or {}).get("topics") if isinstance(j, dict) else None
        if not isinstance(topics, list):
            raise FeedError("no topic_list.topics")
        u = urllib.parse.urlsplit(base_url)
        out = []
        for t in topics:
            if not isinstance(t, dict) or t.get("id") is None:
                continue
            tid, slug = str(t["id"]), str(t.get("slug") or "topic")
            stable = {"id": tid, "title": t.get("title"), "slug": slug, "created_at": t.get("created_at")}
            out.append({"guid_or_id": tid, "url": f"{u.scheme}://{u.netloc}/t/{urllib.parse.quote(slug)}/{tid}",
                        "title": str(t.get("title") or ""), "source_published_at": _date(str(t.get("created_at") or "")),
                        "content_sha256": _sha(json.dumps(stable, sort_keys=True).encode("utf-8"))})
        return out
    raise FeedError(f"unknown type {kind!r}")


class Feeds:
    def __init__(self, root, gate, guard, writer, sources, wall=time.time):
        self.root, self.gate, self.guard, self.writer, self.wall = root, gate, guard, writer, wall
        self.sources = {s["name"]: s for s in sources}
        self.state_path = root.path("health", "feeds_state.json")
        self.state = self._load()
        self.stats = {"polls_ok": 0, "polls_failed": 0, "items_new": 0, "revisions": 0}

    # ---------------------------------------------------------------- state (bounds and known items survive restarts)
    def _load(self):
        try:
            with open(self.state_path, encoding="utf-8") as f:
                s = json.load(f)
            if isinstance(s.get("sources"), dict) and isinstance(s.get("revisions"), list):
                return s
        except (OSError, ValueError):
            pass
        return {"sources": {}, "revisions": []}

    def _save(self):
        body = json.dumps(self.state, sort_keys=True).encode("utf-8")
        part = self.root.path("health", ".feeds_state.json.partial")

        def write():
            with open(part, "wb") as f:
                f.write(body)
            os.replace(part, self.state_path)
            return True
        self.guard.attempt("feeds_state", write)

    def _src(self, name):
        return self.state["sources"].setdefault(name, {"last_poll": None, "known": [], "ids": {}, "etag": "",
                                                       "last_modified": "", "last_stored": ""})

    # ---------------------------------------------------------------- writing
    def _line(self, rec, day_of):
        line = (json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
        if not self.guard.allow_write(len(line)):
            return False
        path = self.root.path("firstseen", day_of[:10] + ".jsonl")

        def write():
            with open(path, "ab") as f:
                f.write(line)
            self.guard.wrote(len(line))
            return True
        return self.guard.attempt("firstseen", write) is True

    def _poll_record(self, t, kind, name, url, st, err, body, stored, headers, count=None):
        lower = {k.lower(): v for k, v in (headers or {}).items()}
        self.writer.write("rest_polls", int(t * 1e9), "rest", json.dumps({
            "kind": kind, "name": name, "url": url, "host": urllib.parse.urlsplit(url).hostname, "status": st,
            "error": err, "ok": st in (200, 304) and not err, "sha256": _sha(body) if body else "",
            "bytes": len(body), "stored": stored, "etag": lower.get("etag", ""),
            "last_modified": lower.get("last-modified", ""), "count": count}, sort_keys=True))

    # ---------------------------------------------------------------- one poll of one source
    def fetch(self, name):
        """Network part (worker thread): (time, status, headers, body, error class)."""
        s, st8 = self.sources[name], self._src(name)
        cond = {k: v for k, v in (("If-None-Match", st8.get("etag", "")),
                                   ("If-Modified-Since", st8.get("last_modified", ""))) if v}
        t = self.wall()
        try:
            st, headers, body = self.gate.request(s["url"], timeout=20, max_bytes=MAX_FEED_BYTES, conditional=cond)
            return t, st, headers, body, ""
        except Exception as e:                                  # noqa: BLE001 (recorded as a failed poll)
            return t, None, {}, b"", type(e).__name__

    def record(self, name, fetched):
        """Store the poll, log new items with their bounds, queue revisions (collector's own thread)."""
        t, st, headers, body, err = fetched
        s, st8 = self.sources[name], self._src(name)
        items, stored = None, False
        if st == 200 and body:
            try:
                items = parse(s["type"], body, s["url"])
            except FeedError as e:
                err = f"FeedError: {str(e)[:80]}"
            sha = _sha(body)
            if sha != st8["last_stored"] and self.writer.write("rest_feeds", int(t * 1e9), f"feed:{name}", body):
                st8["last_stored"], stored = sha, True
        elif st == 200:
            err = err or "empty body"
        self._poll_record(t, "feed", name, s["url"], st, err, body, stored, headers,
                          len(items) if items is not None else None)
        ok = (st == 304 and not err) or items is not None
        self.stats["polls_ok" if ok else "polls_failed"] += 1
        if not ok:
            return False
        lower = {k.lower(): v for k, v in (headers or {}).items()}
        if st == 304:                                       # a 304 may leave out validators: keep the ones we have
            st8["etag"] = lower.get("etag", st8["etag"])
            st8["last_modified"] = lower.get("last-modified", st8["last_modified"])
        else:
            st8["etag"], st8["last_modified"] = lower.get("etag", ""), lower.get("last-modified", "")
        now, before, first = iso(t), st8["last_poll"], st8["last_poll"] is None
        known = set(st8["known"])
        for it in items or []:
            key = f"{it['guid_or_id']}\x1f{it['content_sha256']}"
            if key in known:
                continue
            prev = st8["ids"].get(it["guid_or_id"])
            rec = dict(it, kind="item", source=name, seen_lower_bound=before, seen_upper_bound=now, first_poll=first,
                       revision_of=prev)
            self._line(rec, now)
            self.stats["items_new"] += 1
            st8["known"].append(key)
            known.add(key)
            if prev is None:
                for step, sec in REVISION_STEPS:
                    self.state["revisions"].append({"source": name, "guid_or_id": it["guid_or_id"], "url": it["url"],
                                                    "step": step, "due": t + sec})
            st8["ids"][it["guid_or_id"]] = it["content_sha256"]
        if len(st8["known"]) > KNOWN_KEEP:
            st8["known"] = st8["known"][-KNOWN_KEEP:]
            keep = {k.split("\x1f", 1)[0] for k in st8["known"]}
            st8["ids"] = {g: h for g, h in st8["ids"].items() if g in keep}
        st8["last_poll"] = now
        self._save()
        return True

    # ---------------------------------------------------------------- revisions (+1 h, +24 h, +7 d)
    def due_revisions(self):
        now = self.wall()
        return [r for r in self.state["revisions"] if r["due"] <= now]

    def fetch_page(self, rev):
        t = self.wall()
        try:
            self.gate.check_url(rev["url"], ("https",))
        except Exception as e:                                  # noqa: BLE001 (host not listed, bad URL)
            return t, None, {}, b"", f"not fetched ({type(e).__name__})"
        try:
            st, headers, body = self.gate.request(rev["url"], timeout=20, max_bytes=MAX_FEED_BYTES)
            return t, st, headers, body, ""
        except Exception as e:                                  # noqa: BLE001
            return t, None, {}, b"", type(e).__name__

    def record_revision(self, rev, fetched):
        t, st, headers, body, err = fetched
        if rev in self.state["revisions"]:
            self.state["revisions"].remove(rev)
        pages = self.state.setdefault("pages", {})
        key = f"{rev['source']}\x1f{rev['guid_or_id']}"
        sha = _sha(body) if st == 200 and body else ""
        changed = bool(sha) and sha != pages.get(key, "")
        stored = False
        if changed and self.writer.write("feed_pages", int(t * 1e9), f"feed:{rev['source']}", body):
            stored = True
        if sha:
            pages[key] = sha
        self._poll_record(t, "page", rev["source"], rev["url"] or "", st, err, body if st == 200 else b"", stored,
                          headers)
        self._line({"kind": "revision", "source": rev["source"], "guid_or_id": rev["guid_or_id"], "url": rev["url"],
                    "step": rev["step"], "fetched_at": iso(t), "status": st, "error": err, "body_sha256": sha,
                    "changed": changed, "stored": stored}, iso(t))
        self.stats["revisions"] += 1
        if len(pages) > KNOWN_KEEP * max(1, len(self.sources)):
            for k in list(pages)[: len(pages) - KNOWN_KEEP * max(1, len(self.sources))]:
                pages.pop(k)
        self._save()
