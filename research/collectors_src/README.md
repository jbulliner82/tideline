# R-13b public-data collector: source

**Status: SOURCE ONLY (research thread on the PC, 2026-12-07).** Interim code check by the Research Lab
(`research/results/2026-12-07-research-lab/collector-C1-source-interim-check.md`, sha256 1d32a93a…); its K-1 to K-7
are fixed here, each with a test. C2, C3, C4 and the rest of the §7a manifest are written (2026-12-07, after the
interim check; not code-checked yet). Not release-checked, no release list, not installed, no startup task, and the
`websockets` package is not downloaded. Offline tests only (`research/tests/test_collectors.py`);
nothing here has connected to Kraken's WebSocket. Specs: `research/specs/R-13b_public_data_collectors.md` and
`R-13b_RUNTIME_CONTRACT.md`. Research only: public data, no key, no account calls, nothing from the trader.

## Files (what the release list will name, once the Research Lab's code check passes)
| File | Contract | What |
|---|---|---|
| `run_collectors.py` | §1 | Entry point (`--root` required, `--self-test`); the collector loop and housekeeping |
| `tlc_gate.py` | §5 | Host gate: `hosts.txt`, https/wss on 443 to listed hosts, UDP 123 to the clock host, redirects re-checked, no proxy |
| `tlc_paths.py` | §4 | Root and folders; refuses junctions/links, paths outside their folder, a root inside the production folder |
| `tlc_lock.py` | §1 | Single instance: exclusive lock on `health\collector.lock` |
| `tlc_disk.py` | §1 | Disk guard: < 50 GB free or > 200 GB under the root stops writes, re-checks every 10 minutes; quota refusals trip it |
| `tlc_raw.py` | C1, §7c | Raw frames as received, by channel and arrival hour, gzip members closed every 60 s |
| `tlc_book.py` | C1 | v2 book with checksum verification (matches Kraken's worked example, 3310070434) |
| `tlc_ws.py` | C1 | WebSocket session (store first, then trade_id gaps, book checks and resyncs) and the `websockets` adapter |
| `tlc_gaps.py` | C1 | `manifests\gaps.csv` and the trade_id tracker |
| `tlc_rest.py` | C2, C4 | AssetPairs (15 min) and SystemStatus (5 min) with status transitions; Futures tickers (5 min, only if its host is listed) |
| `tlc_feeds.py` | C3, §7c | `sources.csv` feeds: first-seen log with bounds, de-duplication, revisions at +1 h, +24 h, +7 d |
| `tlc_manifest.py` | §7a, §7c | Daily self-reported manifest: files, trades, book, completeness, scheduled counts, timestamps, provenance |
| `tlc_clock.py` | R-13b clock | SNTP offset, uncertainty, discontinuities, every 10 minutes |
| `tlc_health.py` | §3 | status.json and the monitoring pings; the link is never written |
| `tlc_select.py` | C0 | Daily symbol selection from Kraken public data |
| `hosts.txt`, `sources.csv` | §5 | Host list (clock host is a placeholder); feed list (empty until the Research Lab names the first sources) |
| `requirements.lock` | §2 | `websockets==17.4` with the wheel's sha256 (pin from the Research Lab; not installed) |
| `RAW_FORMAT.md` | §7a | The raw file format |

## Choices made here (for the code check)
1. `hosts.txt` format: one exact host per line; one `ntp <host>` line for the clock. The clock host
   (`time.windows.com`) is a placeholder until Ops & Security name the one their firewall allows.
2. The root gets a fifth folder, `firstseen\` (C3's first-seen log, named in §7c), beside §4's four.
3. `manifests\gaps.csv` holds the gaps (the spec names the file, not its folder).
4. Resync boundary markers go to `raw\collector\` (labelled as the collector's own, never Kraken data) and to gaps.csv.
5. C0 leaves stablecoins, fiat, gold and wrapped coins out of "the top 40 others" (the research universe's list).
   At start the collector selects for the day at once if that day's selection isn't written yet, even before 00:10.
6. The `trade` subscription asks for Kraken's snapshot (recent trades) on each connection, which can fill part of a
   reconnect gap; repeated trade_ids are counted once in the manifest.
7. The manifest re-verifies book checksums from the raw frames; a book that starts without a snapshot is "unchecked".

## Code check K-1 to K-7 (fixed 2026-12-07)
| Item | What changed | Test |
|---|---|---|
| K-1 crash tail | The first open of an existing hour file in a process checks it ends with a complete gzip member; if not, it is cut back to the last complete member before appending, and the cut goes to gaps.csv ("crash tail cut", bytes removed). The readers never raise: a damaged member gives only its own complete lines, and bad lines are counted (`raw_damage` in the manifest) | `CrashTails` |
| K-2 other writes | Selection, clock, status.json, manifest and gaps.csv writes go through `DiskGuard.attempt`: an OSError skips the write, a quota or disk-full refusal trips the guard, each error is counted in status.json (`write_errors`); a failed manifest is retried after an hour | `GuardedWrites` |
| K-3 health | Health counts trade and book frames only, not heartbeats. A refused subscription sends /fail ("subscribe refused (n since start)") and shows in status.json | `CollectorTests` |
| K-4 selection failure | C0 failing keeps the newest selection file (status.json and gaps.csv: "selection failed, kept <date>") and retries hourly; with no selection at all the collector doesn't connect, sends /fail and retries | `CollectorTests` |
| K-5 daily snapshot | Within the first minute of each UTC day: unsubscribe and resubscribe `book` with a snapshot for every symbol, a `daily_snapshot` marker in raw\collector, and one gap row ("daily snapshot") from the marker to the last new snapshot | `CollectorTests` |
| K-6 trade order | Each trade message's entries are sorted by trade_id before gap tracking | `CollectorTests` |
| K-7 memory | `acks` and `connections` keep the last 1,000; the manifest counts the day's acknowledgements (refused ones listed) and Kraken connection ids from the raw files | `CollectorTests` |

## C2, C3, C4 and the rest of §7a (written 2026-12-07, after the interim check)
| Part | What it does | Test |
|---|---|---|
| C2 status | AssetPairs every 900 s and SystemStatus every 300 s, at wall-clock multiples. A pair appearing, disappearing or changing `status`, and SystemStatus changing, appends a row to `manifests\status_transitions.csv` with `last_poll_before` and `first_poll_after` (a failed poll changes nothing, so the bounds stay wide). The bounds show when the change reached our view, not when a listing became effective. State survives restarts (`health\rest_state.json`) | `C2C4` |
| C2 storage | Every poll, good or not, writes a record to `raw\rest_polls`. Bodies go to `raw\rest_<kind>` as received: SystemStatus every time, AssetPairs only when its sha256 changes (it is ~1 MB and rarely changes) | `C2C4` |
| C3 feeds | Each `sources.csv` row (rss, atom or discourse_json; at least 60 s) is polled with If-None-Match / If-Modified-Since when the source gave them (a 304 that leaves them out keeps the ones held). New items go to `firstseen\<day of seen_upper_bound>.jsonl` with the §7c fields; `first_poll` true means no earlier poll, so the lower bound is unknown. De-duplication by (source, guid_or_id, content_sha256); a known id with new content gets `revision_of`. XML with entity declarations is refused before parsing. Bounds and known items survive restarts (`health\feeds_state.json`) | `C3` |
| C3 revisions | Each new item's own page is fetched at +1 h, +24 h and +7 d, only if its host is in `hosts.txt` (otherwise a "not fetched" line is written). Each fetch writes a `revision` line with the body's sha256 and whether it changed; a changed body goes to `raw\feed_pages` | `C3` |
| C4 | `https://futures.kraken.com/derivatives/api/v3/tickers` every 300 s, polled only when `futures.kraken.com` is in `hosts.txt` (R-13b: after C1–C3 are stable). Bodies to `raw\rest_futures_tickers`; perpetuals are counted per contract in the manifest | `C2C4` |
| Scheduler | Polls line up with the clock (each day has exactly 86,400 ÷ period of them). Network parts run in worker threads; every write runs on the collector's own thread. A failed job is counted in status.json (`job_errors`) and never stops the collector | `Scheduler` |
| §7a manifest | `completeness` (symbols selected vs with data, seconds connected per channel and in all, reconnects, resyncs, malformed frames, gap minutes clipped to the day), `scheduled` (expected vs actual for AssetPairs 96, SystemStatus 288, each source, futures tickers 288 per contract, clock 144, selection 1), `timestamps` (first and last exchange, arrival and ingestion times; ingestion lag p50, p99 and max; clock offset range, largest uncertainty, discontinuities), `provenance` (per REST kind and source: URL, host, status counts, ETags, Last-Modified values, response hashes; WebSocket endpoint, Kraken connection ids and API versions, subscription acknowledgements). `files` now also lists the day's clock file | `Manifest7a` |
| Config checks | `sources.csv`: the exact header, https URLs on listed hosts, a known type, poll seconds ≥ 60, unique names of 1–40 characters from a–z 0–9 _ - | `Sources` |
| Connection ids | `conn_id` is `<run start, YYYYMMDDTHHMMSSZ>-c<n>`, so ids stay unique across restarts and the manifest's seconds connected never merges two runs | `Manifest7a` |

## Still open (not this thread's to decide)
- `sources.csv` is empty. R-13b names the first sources (Kraken blog and status announcements, Coinbase blog, SEC and
  Federal Reserve press releases, CISA advisories, governance forums for plan coins). Each feed URL needs checking and
  its terms noted, and its host added to `hosts.txt`, before it goes in. The Research Lab picks them.
- C4 stays off until `futures.kraken.com` is added to `hosts.txt` (and the firewall rule), after C1–C3 are stable.
- The code check of these parts, the release list, the `websockets` download, the 24-hour pilot and the startup task
  follow the account procedure, not this thread.
