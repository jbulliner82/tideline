# Research

Point-in-time research on Kraken data: does anything public predict crypto returns after realistic costs? The
findings are summarized in [docs/RESEARCH.md](../docs/RESEARCH.md).

| Path | What it is |
|---|---|
| `lib/` | The research core: point-in-time universe (`universe.py`), data loading and segments that refuse data a study may not see (`data.py`, `segments.py`), matched random controls (`controls.py`), costs by liquidity band (`costs.py`), exits shared with the live engine (`exits.py`), events, regimes, statistics with block bootstrap (`stats.py`), pre-registration checks (`prereg.py`), provenance |
| `hypotheses/` | Pre-registered hypotheses, each written and fingerprinted before testing; `README.md` lists them |
| `specs/` | Specifications for the research core (R-01), the asset registry (R-11), the public-data collectors (R-13b) and matched controls (R-14b) |
| `results/` | Write-ups: momentum point-in-time, H-009 crash recovery (in-sample, holdout, addendum), the M-001b false-discovery lab |
| `collectors_src/` | Public-data collectors with a host allow-list, raw-file manifests, gap tracking and disk guards |
| `*.py` | Study scripts (each names its registration) |
| `tests/` | Tests for the library, the scripts and the collectors |

Not included: the datasets themselves (Kraken archives, REST fetches, research records), raw run outputs, the
experiment registry and the work queue. The scripts expect the data under a research data root outside the
repository.

```
python -m venv .venv-research
.venv-research/bin/python -m pip install -r research/requirements.txt
.venv-research/bin/python -m unittest discover -s research/tests
```
