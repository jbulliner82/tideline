"""M-001b rev 3 evidence: the N2 occupied-block record (Research Lab request, 2026-12-07 05:42 UTC). COVERAGE ONLY:
no p, no bootstrap, no strategy or control returns. Segment B only (segments.SegmentData("B") via the M-001b Lab).

    $PY research/m001b_n2_coverage.py

Writes (new files; refuses to overwrite) in research/results/2026-12-07-M001b/:
  n2_coverage.csv         every N2-weekly replicate of the B run, attempt 2 (seeds 2,000,000-2,000,999)
  n2_family_coverage.csv  the N2 arm (arm 1, seed 7,000,000 + 10 * rep + 1) of every N7 family replicate, attempt 2
                          (n7_family.csv, n7_family_p350.csv, n7_family_p700.csv: reps 0-999)
Columns: sim, seed, shift_days, covered, covered_weeks, first_week, last_week, covered_months, occupied_blocks_3m,
events_per_block.

Definitions (each the same as the run that made the attempt-2 files, so the record describes what the bootstrap saw):
- shift_days, covered: Lab.n2_feature's draw and rule (>= 8 Mondays of B with >= 15 eligible coins holding a shifted
  value). An uncovered N2 draw ran no N2 test (B run: a row with p empty; family: the arm was replaced by N1).
- covered_weeks: the weeks the N2 test ran, from the first covered Monday to B's last Monday (the `weeks` slice), the
  same number as the attempt-2 nulls_N2-weekly.csv column. first_week, last_week: the first and last Monday of that slice.
- covered_months: the distinct months (YYYY-MM) of those Mondays: the months the block bootstrap was given.
- Blocks: 3 calendar months from a fixed origin, the month of B's first Monday with >= 15 eligible coins (2025-03), so
  block b holds origin + 3b .. origin + 3b + 2. A partial last block counts as a block. occupied_blocks_3m: blocks
  holding at least one of the slice's weeks. events_per_block: weeks per occupied block, in calendar order.
Every row is checked against the attempt-2 files (shift_days, covered, covered_weeks; family: the arm label and
n2_replaced); any mismatch stops the script before anything is written."""
import csv, datetime as dt, hashlib, json, os, subprocess, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import m001b_false_discovery as M  # noqa: E402

OUT = M.OUT
COLS = ["sim", "seed", "shift_days", "covered", "covered_weeks", "first_week", "last_week", "covered_months",
        "occupied_blocks_3m", "events_per_block"]
B_RUN = "nulls_N2-weekly.csv"
FAMILY = ("n7_family.csv", "n7_family_p350.csv", "n7_family_p700.csv")
EXPECT_ORIGIN = "2025-03"


def mindex(m):
    y, mo = map(int, m.split("-"))
    return y * 12 + mo - 1


class Coverage:
    def __init__(self, lab):
        self.lab, self.P, self.W = lab, lab.P, lab.W
        self.months = [self.P.days[i].strftime("%Y-%m") for i in self.W.mondays]
        self.dates = [self.P.days[i].strftime("%Y-%m-%d") for i in self.W.mondays]
        self.origin = self.months[0]
        self.k0, self.k1 = lab.week_range("B")
        self._cov = {}
        self.inner_gaps = {}                                  # shift -> uncovered Mondays inside the slice

    def cov(self, s):
        if s not in self._cov:
            self._cov[s] = self.lab.n2_coverage(self.lab.shifted21(s))
        return self._cov[s]

    def row(self, sim, seed):
        s = int(np.random.default_rng(seed).integers(180, 541))          # Lab.n2_feature's draw
        cov = self.cov(s)
        ks = [k for k in range(self.k0, self.k1) if cov[k]]
        r = {"sim": sim, "seed": seed, "shift_days": s}
        if len(ks) < 8:                                                  # Lab.n2_feature's min_weeks
            r.update({"covered": False, "covered_weeks": 0, "first_week": "", "last_week": "", "covered_months": "",
                      "occupied_blocks_3m": 0, "events_per_block": ""})
            return r, None
        sl = range(ks[0], self.k1)
        self.inner_gaps[s] = sum(not cov[k] for k in sl)
        months = [self.months[k] for k in sl]
        o = mindex(self.origin)
        per = {}
        for m in months:
            b = (mindex(m) - o) // 3
            per[b] = per.get(b, 0) + 1
        r.update({"covered": True, "covered_weeks": len(sl), "first_week": self.dates[sl[0]],
                  "last_week": self.dates[sl[-1]], "covered_months": ";".join(sorted(set(months))),
                  "occupied_blocks_3m": len(per), "events_per_block": ";".join(str(per[b]) for b in sorted(per))})
        return r, (ks[0], self.k1)


def read(name):
    with open(os.path.join(OUT, name), encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def write_new(name, rows):
    path = os.path.join(OUT, name)
    if os.path.exists(path):
        raise SystemExit(f"{name} exists; result files are append-only, not overwritten")
    tmp = path + ".partial"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=COLS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def main():
    t0 = time.time()
    lab = M.Lab()
    C = Coverage(lab)
    assert C.origin == EXPECT_ORIGIN, C.origin
    # the same code path as the runs, for a sample: Lab.n2_feature's own weeks slice
    for seed in list(range(2_000_000, 2_000_020)) + [7_000_001 + 10 * r for r in range(20)]:
        f, s, weeks = lab.n2_feature(seed)
        r, w2 = C.row(0, seed)
        assert (s, weeks) == (r["shift_days"], w2), (seed, s, weeks, w2)

    # 1) B run, attempt 2
    old = {int(r["sim"]): r for r in read(B_RUN)}
    assert sorted(old) == list(range(1000)), "the B run file must hold sims 0-999"
    rows, bad = [], []
    for sim in range(1000):
        seed = M.SEED_BASE["N2-weekly"] + sim
        r, _ = C.row(sim, seed)
        o = old[sim]
        same = (int(o["seed"]) == seed and int(o["shift_days"]) == r["shift_days"] and
                (o["covered"] == "True") == r["covered"] and int(o["covered_weeks"]) == r["covered_weeks"])
        if not same:
            bad.append(sim)
        rows.append(r)
    if bad:
        raise SystemExit(f"B run mismatch for sims {bad[:20]} ({len(bad)}); nothing written")
    b_rows = rows

    # 2) N7 family, attempt 2: arm 1 of every replicate
    fam = {}
    for name in FAMILY:
        for r in read(name):
            fam[int(r["rep"])] = r
    assert sorted(fam) == list(range(1000)), "the family files must hold reps 0-999"
    rows, bad = [], []
    for rep in range(1000):
        seed = M.SEED_BASE["family"] + 10 * rep + 1
        r, _ = C.row(rep, seed)
        arm = json.loads(fam[rep]["arms"])[1]
        same = (arm == "N2") == r["covered"] and (arm in ("N2", "N1 (N2 uncovered)")) and \
            int(fam[rep]["n2_replaced"]) == (0 if r["covered"] else 1)
        if not same:
            bad.append(rep)
        rows.append(r)
    if bad:
        raise SystemExit(f"family mismatch for reps {bad[:20]} ({len(bad)}); nothing written")
    f_rows = rows

    h1 = write_new("n2_coverage.csv", b_rows)
    h2 = write_new("n2_family_coverage.csv", f_rows)

    def summary(rs):
        cv = [r for r in rs if r["covered"]]
        ob = [r["occupied_blocks_3m"] for r in cv]
        return {"rows": len(rs), "covered": len(cv),
                "occupied_blocks_3m": {str(k): ob.count(k) for k in sorted(set(ob))},
                "covered_weeks_min_median_max": [min(r["covered_weeks"] for r in cv),
                                                 float(np.median([r["covered_weeks"] for r in cv])),
                                                 max(r["covered_weeks"] for r in cv)] if cv else None,
                "first_week_range": [min(r["first_week"] for r in cv), max(r["first_week"] for r in cv)] if cv else None,
                "covered_months_count": {str(k): sum(1 for r in cv if len(r["covered_months"].split(";")) == k)
                                         for k in sorted({len(r["covered_months"].split(";")) for r in cv})}}
    P = lab.P
    eday = np.flatnonzero(P.elig[1:].any(1)) + 1                         # entry days with an eligible coin
    out = {"n2_coverage.csv": h1, "n2_family_coverage.csv": h2,
           "b_run": summary(b_rows), "family": summary(f_rows),
           "origin_month": C.origin, "b_mondays": [C.dates[0], C.dates[-1], len(C.dates)],
           "b_weekly_calendar_full": [C.months[0], C.months[-1]],
           "event_entry_days_with_eligible_coin": [P.days[eday[0]].strftime("%Y-%m-%d"),
                                                   P.days[eday[-1]].strftime("%Y-%m-%d")],
           "panel_days": [P.days[0].strftime("%Y-%m-%d"), P.days[-1].strftime("%Y-%m-%d")],
           "shifts_with_uncovered_mondays_inside_slice": {str(s): g for s, g in sorted(C.inner_gaps.items()) if g},
           "script_sha256": hashlib.sha256(open(__file__, "rb").read()).hexdigest(),
           "m001b_sha256": hashlib.sha256(open(M.__file__, "rb").read()).hexdigest(),
           "git_head": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, cwd=ROOT).stdout.strip(),
           "run_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "seconds": round(time.time() - t0, 1)}
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
