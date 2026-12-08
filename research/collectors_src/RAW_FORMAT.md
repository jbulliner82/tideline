# Raw file format (R-13b runtime contract §7a, §7c)

## Raw frames: `raw\<channel>\YYYY-MM-DDTHH.jsonl.gz`
- One file per channel per **arrival** hour (UTC), all symbols together.
- Each file is gzip, possibly several complete gzip members one after another (the writer closes its member every 60
  seconds or 4 MiB, so a crash loses at most the open member). Any gzip reader reads all members in order. A truncated
  last member means the process stopped mid-write; the lines before it are good.
- After a crash, the next process cuts the incomplete member off before it appends to the same hour's file, and
  records the cut in `manifests\gaps.csv` ("crash tail cut", bytes removed), so a file it has written to is complete
  gzip throughout. `tlc_raw.iter_records` reads any file without raising: a damaged member gives its own complete
  lines only, and lines that aren't JSON objects are counted (the manifest's `raw_damage`).
- UTF-8 text, one JSON object per line:

| Field | Meaning |
|---|---|
| `arrival_ns` | Wall-clock time (ns since 1970, UTC) when the socket read returned the frame |
| `ingestion_ns` | Wall-clock time (ns) when the line was written |
| `conn_id` | The collector's connection: `<run start>-c<n>`, e.g. `20261208T000500Z-c3` (unique across restarts); `rest` for REST records, `feed:<source name>` for feed bodies and pages |
| `frame` | The text frame exactly as received, as a string (numbers keep the server's digits, trailing zeros included) |
| `frame_b64` | Instead of `frame`, for a binary frame: its bytes in base64 (Kraken sends text frames; a binary one is kept and counted as malformed) |

## Channel folders
| Folder | What goes there |
|---|---|
| `trade`, `book`, `status`, `heartbeat`, `instrument` | Kraken frames whose `channel` field has that value |
| `control` | Kraken method responses (`subscribe`, `unsubscribe` acknowledgements and errors) |
| `other` | JSON frames with an unknown `channel` |
| `malformed` | Frames that aren't a JSON object (kept exactly, counted) |
| `rest_polls` | **The collector's own record of each REST poll** (C2, C3, C4): `kind` (`assetpairs`, `systemstatus`, `futures_tickers`, `feed`, `page`), `name` (feeds), `url`, `host`, `status`, `error`, `ok`, `sha256` and `bytes` of the body, `stored`, `etag`, `last_modified`, `count` (pairs, perpetuals, feed items) |
| `rest_assetpairs`, `rest_systemstatus`, `rest_futures_tickers` | Response bodies exactly as received (AssetPairs only when its sha256 changed) |
| `rest_feeds` | Feed bodies as received, when they differ from the last one stored for that source |
| `feed_pages` | Item pages fetched for revisions (+1 h, +24 h, +7 d), when the body changed |
| `collector` | **Written by the collector, not received from Kraken**: resync boundary markers, `{"event": "resync_boundary", "symbol", "reason", "ours", "theirs"}`, and the daily book snapshot marker, `{"event": "daily_snapshot", "symbols"}`, in `frame`. Never counted as Kraken data |

## Other files under the root
| Path | Format |
|---|---|
| `selection\YYYY-MM-DD.json` | C0: `symbols` (WebSocket v2 names, `BTC/USD`), `inputs`, `method`, `responses` (url, status, sha256, bytes), `sha256` |
| `manifests\YYYY-MM-DD.json` | Self-reported daily manifest: `files` [{`path`, `bytes`, `sha256`}] (raw hours, selection, first-seen log, clock file), `completeness`, `scheduled`, `timestamps`, `provenance` (see the README), `trades` {symbol: {`first_trade_id`, `last_trade_id`, `count`, `expected`, `missing_ranges`}}, `book`, `malformed`, `raw_damage` {`members`, `bad_members`, `bad_lines`, `cut_lines`}, `subscriptions` {`acks`, `refused`, `refused_detail`}, `connections` {`count`, `ids`}, `gaps` |
| `manifests\status_transitions.csv` | C2: `kind,key,wsname,field,old,new,last_poll_before,first_poll_after`; append-only. `field` is `status` or `listed` (`absent` for a pair not in the response); `key` `*` for SystemStatus. The bounds are the polls on either side of the change |
| `firstseen\YYYY-MM-DD.jsonl` | C3, by the day of `seen_upper_bound`. `kind` `item`: `source`, `guid_or_id`, `url`, `title`, `source_published_at`, `seen_lower_bound` (null on a source's first poll), `seen_upper_bound`, `content_sha256`, `first_poll`, `revision_of`. `kind` `revision`: `source`, `guid_or_id`, `url`, `step` (+1h, +24h, +7d), `fetched_at`, `status`, `error`, `body_sha256`, `changed`, `stored` |
| `health\rest_state.json`, `health\feeds_state.json` | The collector's working state (last poll and items per kind; per source: last good poll, known items, validators; pending revisions), so bounds survive a restart. Not research data |
| `manifests\gaps.csv` | `symbol,channel,from,to,reason,detail`; append-only, never filled in. `*`/`all` for a reconnect. Reasons: trade_id jump, reconnect, resync, daily snapshot, crash tail cut, selection failed |
| `health\status.json` | The collector's own view (counts, refused subscriptions, crash tail cuts, write errors by file, the selection in use and any failure, disk guard, "ping ok/failed"); never the monitoring link |
| `health\clock\YYYY-MM-DD.jsonl` | One SNTP check per line: `utc`, `offset_s`, `uncertainty_s` (half the round trip), `delay_s`, `stratum`, `ok`, `wall_minus_monotonic_s`, `discontinuity` (> 1 s) |
| `health\collector.lock` | The single-instance lock |

A manifest's trade claim counts **distinct** `trade_id`s whose own `timestamp` falls on that UTC day, read from that
day's raw trade files plus the next day's `T00` file.
