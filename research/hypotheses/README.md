# Hypothesis registry

Register a hypothesis **before** testing it: what you expect, the exact rule, the data window, the point-in-time
universe rule, the cost assumption, how many variants you will try, and what result would count as failure.
Record every variant tried, including the failures; report results in `research/results/`.

| ID | Hypothesis | Status | Result |
|---|---|---|---|
| H-001 | Momentum breakouts (20-day high, 2.5× volume, above 50-day average) beat random entries | Tested Dec 5 | **Failed** point-in-time (−5.2% vs −5.4% random); re-test registered as H-001R |
| H-002 | A news theme running hot + the coin breaking its 5-day high on 2× volume predicts a 7–30 day gain | Shadow since Dec 6 | Pending (needs 30+ graded signals) |
| H-003 | Token unlocks: large unlocks (> 2% of supply) lead to negative returns from 7 days before to 7 days after | To test (phase 2) | |
| H-004 | Crowd crowding: very high futures funding plus a stalling price precedes drops over 3–14 days | Recording since Dec 6 | |
| H-005 | Search attention: a coin entering CoinGecko's trending list early in a move (before +30%) keeps rising over 7 days | Recording since Dec 6 | |
| H-006 | Lead-lag: after a theme leader jumps (e.g. STRK on quantum news), same-theme coins follow within 1–3 days | To test (phase 4) | |
| H-007 | After a broad crash day (most coins −10%+), coins that held up best lead the rebound | To test (phase 4) | |
| H-008 | Big moves (±40% in 7 days) are preceded by measurable changes (volume, funding, breadth, news) more often than comparable non-events | To test: the all-coins study | |
| H-009 | After BTC falls 30% from its 90-day high, entries beat nearby ordinary days; staged vs lump vs wait-for-20-day-high | Registered Dec 6 ([spec](H-009_crash_recovery.md)) | |
| H-001R | H-001 redone on Kraken's archive: unseen 2019–Nov 2024 segment, 200-seed date-matched controls, realistic fills | Registered Dec 6 ([spec](H-001R_momentum_redo.md)) | |
| H-010 | Quantum-security news Nov 30–Dec 5: who moved first, who followed, who didn't (descriptive, n = 1) | Registered Dec 6 ([spec](H-010_quantum_event_study.md)) | |
| H-011 | Exit families on H-001R's matched sample; a variant replaces the live exits only if it also helps random entries | Registered Dec 6 ([spec](H-011_exit_families.md)); runs after H-001R | |

## Registered file fingerprints (`research/lib/prereg.py` checks these before a run)
In this published copy the registrations were lightly cleaned (owner name, account figures), so the
fingerprints below are recomputed for the cleaned files. The originals were fingerprinted and committed before any
confirmatory test ran.

| File | sha256 | Registered |
|---|---|---|
| H-009_crash_recovery.md | b2e4a327d68988dfec1a4684df671bf1c0db64794e0031aa0ba4b11e2795b6c9 | 2026-12-06 |
| H-001R_momentum_redo.md | e2354c4e6d7df99e5fc88be723ef609279fc59a2fb3460b1cbe6dfabfd9fe25e | 2026-12-06 |
| H-010_quantum_event_study.md | 84cc49ad86695b87e2bc69b57e2f2b219c57ee6af25f64912111f9597d6ee88e | 2026-12-06 |
| H-011_exit_families.md | cdc5c55860b7c56ec5e7b81d7db7510ae39da984710939833f3d64561a47d20e | 2026-12-06 |
| H-012-021_COMMON.md | eb878103794e40dc67733bb9da3e012ff852bbb137a8682782c6543359bcd715 | 2026-12-06 |
| H-012_relative_strength_weekly.md | 9bafb2b26af62dd8de336df49796aecf672afb208772498de1984df1a71cd46d | 2026-12-06 |
| H-013_trend_score.md | 2e021ff545dd550646e72c2ce4bec74eee6cf3848655d0ab90c80f52c7545e64 | 2026-12-06 |
| H-014_breakout_btc_uptrend.md | ca6a144dc4147313bf7afe9e1abae074bc1be5e595173d928befe3546dd59492 | 2026-12-06 |
| H-015_breakout_news_attention.md | 9b8a67545154b624a9afa23d53306f3649b6b371e48528304f29992738bb62f1 | 2026-12-06 |
| H-016_breakout_crowding.md | c501009dd4206e8aed679ad4bc3bb54081aae6ee398b64e520b49350c23f596e | 2026-12-06 |
| H-017_token_unlocks.md | bf2f4efff662a7273ed51a0c77246a1630c28a250393ee57b3d7bb6dea8fff18 | 2026-12-06 |
| H-018_forced_selling_rebound.md | 43216c3558ae6b6c4597e474b32e0f4ab3d36488af35edc73d8ce0e268bf9de1 | 2026-12-06 |
| H-019_sector_leader_follower.md | 813f24605089ce61a688c11edb44d5b673e01d289d38d002628362aa14d3bc70 | 2026-12-06 |
| H-020_attention_before_price.md | d559f5a1b0b46552a09405313860278464c9284c0595af0088c23d52420ab24d | 2026-12-06 |
| H-021_listing_news_speed.md | 9ea7fd01cc89ea0b6839d2a388104d86ed492d5f7a9efd57c20d39b7a827bfaa | 2026-12-06 |
| M-001b_false_discovery_lab.md | e5acf7d77729b49f335fbfcb435c2cf6ef213a4893a587ba462d7d41cda387c4 | 2026-12-06 |
| F-001b_locked_forecasts.md | c2999e567489447975597262fd035bbeedb6771c7080af9d33e5c70a09075bde | 2026-12-06 |

A registered file is never edited. A change is a new file (e.g. `H-009b_...md`) with a line saying what changed and
whether any result had been seen. A copy of each registration is also saved in the claude.ai project as an
outside timestamp.

