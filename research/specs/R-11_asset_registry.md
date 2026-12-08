# R-11 spec: asset registry v0 (a sourcing job, not a test)

- **Universe:** the 50 coins with the highest 30-day median dollar volume among `universe.eligible(today)` plus
  BTC/ETH/SOL and every plan coin (ZEC, HYPE, STRK, ALGO, NEAR, TAO). Record the date and the list.
- **One JSON record per coin** in `research/registry/<ASSET>.json`:
  `asset, kraken_pair, what_it_does (2 sentences, own words), sector, theme_tags, max_supply, circulating_supply
  (with as_of date), next_unlocks [{date, amount, pct_of_circulating, source}], main_catalysts [{date or "ongoing",
  what, source}], ecosystem_notes, sources [{url, accessed_at}], last_checked`.
- **Rules:** every number has a source and an as-of date; primary sources (project docs, token-unlock pages, governance
  forums) before aggregators; "unknown" is a valid answer; no price predictions; no copying of source text.
- **Feeds:** K-11 (the unlock guard currently knows only STRK) and theme mappings (R-11). Unlock dates feed the
  builder only through a reviewed change, never directly into `config.json`.
- **Done when:** 50 + plan coins have records; a summary table with unlock dates in the next 90 days is in
  `research/results/2026-12-xx-R11-registry.md`.
