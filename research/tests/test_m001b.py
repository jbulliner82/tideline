"""M-001b building blocks on synthetic data (no real data): the segment-locked loader, the provenance guard (N5/N6),
R-14b controls, the vectorised block bootstrap, and the weekly and event engines' bookkeeping.
Run:  python -m unittest discover -s research/tests"""
import hashlib, math, os, shutil, sys, tempfile, unittest
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(1, os.path.dirname(os.path.dirname(HERE)))                   # autopilot (pure helpers only)
from lib import controls, costs, events, provenance as PV, segments, stats, weekly  # noqa: E402

DAY = 86400


def ts(s):
    return int(pd.Timestamp(s, tz="UTC").timestamp())


# ---------------------------------------------------------------------------------------------- segments
class SegmentLoader(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, "kraken", "parquet"))
        rows = [{"pair": "AAAUSD", "ts": t, "o": 1.0, "h": 1.0, "l": 1.0, "c": 1.0, "v": 1.0, "trades": 1}
                for t in range(ts("2024-11-25"), ts("2026-04-05"), DAY)]
        pd.DataFrame(rows).to_parquet(os.path.join(self.root, "kraken", "parquet", "ohlcvt_1440.parquet"), index=False)

    def tearDown(self):
        shutil.rmtree(self.root)

    def test_A_and_C_refused(self):
        for s in ("A", "C"):
            with self.assertRaises(segments.SegmentError):
                segments.SegmentData(s, self.root)

    def test_B_reads_only_B(self):
        sd = segments.SegmentData("B", self.root)
        df = sd.load(1440)
        self.assertEqual(int(df["ts"].min()), ts("2024-12-01"))
        self.assertEqual(int(df["ts"].max()), ts("2026-03-31"))              # last bar that closes inside B
        self.assertTrue((df["available_at"] == df["ts"] + DAY).all())
        with self.assertRaises(segments.SegmentError):
            sd.check("2024-11-30")
        with self.assertRaises(segments.SegmentError):
            sd.check("2026-04-01")
        sd.check("2025-06-01")

    def test_B1_B2_split(self):
        b1 = segments.SegmentData("B1", self.root).load(1440)
        b2 = segments.SegmentData("B2", self.root).load(1440)
        self.assertEqual(int(b1["ts"].max()), ts("2025-07-31"))
        self.assertEqual(int(b2["ts"].min()), ts("2025-08-01"))


# ---------------------------------------------------------------------------------------------- provenance
def bar_panel(n_days=100, pairs=("A", "B", "C"), start="2025-01-01"):
    idx = pd.date_range(start, periods=n_days, freq="D", tz="UTC")
    rng = np.random.default_rng(0)
    close = pd.DataFrame(np.cumprod(1 + rng.normal(0, 0.02, (n_days, len(pairs))), 0), index=idx, columns=list(pairs))
    avail = pd.DataFrame(np.repeat(((idx - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(seconds=1)).to_numpy()[:, None] + DAY,
                                   len(pairs), 1).astype(float), index=idx, columns=list(pairs))
    return close, avail


class Provenance(unittest.TestCase):
    def setUp(self):
        self.close, self.avail = bar_panel()
        self.row = self.close.index[40]
        self.decision = int((self.row - pd.Timestamp(0, tz="UTC")).total_seconds()) + DAY     # next day's 00:00

    def test_real_lookback_accepted(self):
        v = PV.ret_feature(self.close, self.avail, 21).at(self.decision, self.row)
        exp = self.close.iloc[40] / self.close.iloc[19] - 1
        pd.testing.assert_series_equal(v, exp, check_names=False)

    def test_N5_next_week_return_refused(self):
        with self.assertRaises(PV.LookAheadError):
            PV.ret_feature(self.close, self.avail, 7, lead=7).at(self.decision, self.row)

    def test_N6_volume_from_later_bars_refused(self):
        with self.assertRaises(PV.LookAheadError):
            PV.sum_feature(self.close, self.avail, 30, lead=30).at(self.decision, self.row)
        with self.assertRaises(PV.LookAheadError):                         # even one day late
            PV.sum_feature(self.close, self.avail, 30, lead=1).at(self.decision, self.row)

    def test_N6_record_written_after_its_date_refused(self):
        f = PV.ret_feature(self.close, self.avail, 21)
        late = PV.Feature(f.values, f.available_at + 3 * DAY, "late record")
        with self.assertRaises(PV.LookAheadError):
            late.at(self.decision, self.row)
        unknown = PV.Feature(f.values, f.available_at * np.nan, "no availability")
        with self.assertRaises(PV.LookAheadError):
            unknown.at(self.decision, self.row)

    def test_shift_without_wrap(self):
        f = PV.ret_feature(self.close, self.avail, 5)
        s = PV.shifted(f, 20)
        self.assertTrue(s.values.iloc[:25].isna().all().all())               # 20 shifted + 5 lookback rows: no wrap
        pd.testing.assert_series_equal(s.at(self.decision, self.row), f.values.iloc[20], check_names=False)


# ---------------------------------------------------------------------------------------------- controls
def table(n=12, band="L2", vt=1, extra=None):
    rows = {f"C{i:02d}USD": {"base": f"C{i:02d}", "band": band, "vol_tercile": vt} for i in range(n)}
    rows.update(extra or {})
    return pd.DataFrame.from_dict(rows, orient="index")


class R14b(unittest.TestCase):
    def test_seed_formula(self):
        want = int.from_bytes(hashlib.sha256(b"research|X|same-sector|3").digest()[:8], "big")
        self.assertEqual(controls.r14b_seed("research", "X", "same-sector", 3), want)

    def test_relaxation_order_and_flags(self):
        sig = {"SIGUSD": {"base": "SIG", "band": "L2", "vol_tercile": 1}}
        t = table(6, extra=sig)                                              # 6 same band + tercile
        p, lv = controls.r14b_pool(t, "SIGUSD", "sector-unaware")
        self.assertEqual((len(p), lv), (6, "band+vol"))
        t = table(3, extra={**sig, **{f"D{i}USD": {"base": f"D{i}", "band": "L2", "vol_tercile": 2} for i in range(3)}})
        p, lv = controls.r14b_pool(t, "SIGUSD", "sector-unaware")           # volatility relaxed first
        self.assertEqual((len(p), lv), (6, "band"))
        t = table(2, extra={**sig, **{f"E{i}USD": {"base": f"E{i}", "band": "L1", "vol_tercile": 1} for i in range(5)}})
        p, lv = controls.r14b_pool(t, "SIGUSD", "sector-unaware")           # then liquidity
        self.assertEqual((len(p), lv), (7, "any band"))
        t = table(2, extra=sig)
        d = controls.r14b_draw(t, "SIGUSD", "s1", n=50)["sector-unaware"]
        self.assertTrue(d["thin_control"] and d["replacement"])              # thin pools are kept and flagged
        self.assertEqual(len(d["draws"]), 50)

    def test_exclusions(self):
        sig = {"SIGUSD": {"base": "SIG", "band": "L2", "vol_tercile": 1}, "SIGEUR": {"base": "SIG", "band": "L2", "vol_tercile": 1}}
        p, _ = controls.r14b_pool(table(8, extra=sig), "SIGUSD", "sector-unaware", signalling={"C00USD", "C01USD"})
        self.assertNotIn("SIGUSD", p); self.assertNotIn("SIGEUR", p)          # the coin itself, on any quote
        self.assertNotIn("C00USD", p); self.assertNotIn("C01USD", p)          # coins signalling for the same book
        self.assertEqual(len(p), 6)

    def test_without_replacement_and_reproducible(self):
        t = table(30, extra={"SIGUSD": {"base": "SIG", "band": "L2", "vol_tercile": 1}})
        a = controls.r14b_draw(t, "SIGUSD", "s1", n=20)["sector-unaware"]
        b = controls.r14b_draw(t, "SIGUSD", "s1", n=20)["sector-unaware"]
        self.assertFalse(a["replacement"])
        self.assertEqual(len(set(a["draws"])), 20)
        self.assertEqual(a["draws"], b["draws"])
        self.assertNotEqual(a["draws"], controls.r14b_draw(t, "SIGUSD", "s2", n=20)["sector-unaware"]["draws"])

    def test_sector_groups(self):
        sec = {"SIGUSD": {"DeFi"}, "C00USD": {"DeFi"}, "C01USD": {"DeFi", "L1"}, "C02USD": {"Meme"}}
        t = table(6, extra={"SIGUSD": {"base": "SIG", "band": "L2", "vol_tercile": 1}})
        same, _ = controls.r14b_pool(t, "SIGUSD", "same-sector", sec)
        cross, _ = controls.r14b_pool(t, "SIGUSD", "cross-sector", sec)
        self.assertEqual(set(same), {"C00USD", "C01USD"})
        self.assertEqual(set(same) & set(cross), set())
        self.assertEqual(controls.r14b_groups("C05USD", sec), ["sector-unaware"])

    def test_seeded_choice_reproducible(self):
        pool = [f"P{i}" for i in range(40)]
        a = [controls.seeded_choice(pool, "X", "2025-01-01", s) for s in range(200)]
        self.assertEqual(a, [controls.seeded_choice(pool, "X", "2025-01-01", s) for s in range(200)])
        self.assertGreater(len(set(a)), 30)
        self.assertIsNone(controls.seeded_choice([], "X", "2025-01-01", 0))


# ---------------------------------------------------------------------------------------------- bootstrap
class Bootstrap(unittest.TestCase):
    def test_matches_the_loop_version(self):
        rng = np.random.default_rng(1)
        months = [f"2025-{m:02d}" for m in range(1, 13) for _ in range(5)]
        v = rng.normal(0.01, 0.05, len(months))
        e1, lo1, hi1 = stats.block_bootstrap(v, months, n=4000, block=3, seed=0)
        e2, lo2, hi2, p = stats.block_bootstrap_p(v, months, n=4000, block=3, seed=0)
        self.assertAlmostEqual(e1, e2)
        sd = np.std(v) / math.sqrt(len(v))
        self.assertLess(abs(lo1 - lo2), 0.3 * sd)
        self.assertLess(abs(hi1 - hi2), 0.3 * sd)

    def test_p_direction_and_empty_months(self):
        months = ["2025-01", "2025-01", "2025-04", "2025-06"]                # Feb, Mar, May empty but kept
        self.assertEqual(stats.block_bootstrap_p([0.1, 0.2, 0.1, 0.3], months, n=500)[3], 0.0)
        self.assertEqual(stats.block_bootstrap_p([-0.1, -0.2, -0.1, -0.3], months, n=500)[3], 1.0)
        self.assertEqual(len(stats.month_calendar(months)), 6)


# ---------------------------------------------------------------------------------------------- engines
class FakePanel:
    """The attributes the weekly and event engines read, on a synthetic market: n coins, flat or given prices."""
    def __init__(self, n=20, days=70, start="2025-03-02", price=None, band="L2"):
        self.days = pd.date_range(start, periods=days, freq="D", tz="UTC")
        self.day_ts = np.asarray((self.days - pd.Timestamp(0, tz="UTC")) // pd.Timedelta(seconds=1), dtype=np.int64)
        self.ix = {int(t): i for i, t in enumerate(self.day_ts)}
        self.pairs = [f"C{i:02d}USD" for i in range(n)]
        self.base = pd.Series([f"C{i:02d}" for i in range(n)], index=self.pairs)
        self.pos = {p: j for j, p in enumerate(self.pairs)}
        px = np.ones((days, n)) if price is None else price
        self.O = self.H = self.L = self.C = px.astype(float)
        self.C_ffill = self.C
        self.elig = np.ones((days, n), bool)
        self.band = np.full((days, n), band, dtype=object)
        self.vol_tercile = np.tile(np.arange(n) % 3, (days, 1))
        self.n_elig = self.elig.sum(1)
        self.delisted = np.zeros(n, bool)
        self.last_day = np.full(n, days - 1)
        self.bars = {p: [{"ts": int(self.day_ts[i]), "o": px[i, j], "h": px[i, j], "l": px[i, j], "c": px[i, j], "dv": 1e7}
                         for i in range(days)] for j, p in enumerate(self.pairs)}
        self.bar_ix = {p: {b["ts"]: k for k, b in enumerate(bs)} for p, bs in self.bars.items()}

    def day(self, t):
        return self.ix[int(t)]

    def first_trade_day(self, min_eligible=15):
        ok = np.flatnonzero(self.n_elig >= min_eligible)
        return int(ok[0]) if len(ok) else None


def score_feature(P, values, delay=DAY):
    idx = P.days
    v = pd.DataFrame(values, index=idx, columns=P.pairs)
    a = pd.DataFrame(np.repeat((P.day_ts + delay)[:, None], len(P.pairs), 1).astype(float), index=idx, columns=P.pairs)
    return PV.Feature(v, a, "test score")


class WeeklyEngine(unittest.TestCase):
    def test_look_ahead_refused(self):
        P = FakePanel()
        W = weekly.WeeklyEngine(P)
        with self.assertRaises(PV.LookAheadError):
            W.run(score_feature(P, np.random.default_rng(0).random((70, 20)), delay=2 * DAY), seeds=range(3))

    def test_flat_market_costs_only(self):
        """Flat prices, a fixed ranking: week 1 buys K = 4 coins (N = 20), nothing trades after; the book loses
        exactly the entry costs on the invested share, and every week after is flat."""
        P = FakePanel()
        W = weekly.WeeklyEngine(P)
        vals = np.tile(np.arange(20, 0, -1, dtype=float), (70, 1))          # C00 best, fixed
        out = W.run(score_feature(P, vals), seeds=range(5))
        s, t = costs.SLIP["L2"], costs.FEE["taker"]
        self.assertAlmostEqual(out["r_base"][0], 1 / ((1 + s) * (1 + t)) - 1, places=12)
        self.assertTrue(np.allclose(out["r_base"][1:], 0.0))
        self.assertEqual(out["log"]["entries"], 4)
        self.assertEqual(out["log"]["cash_weeks"], 0)
        self.assertTrue(np.allclose(out["r_controls"][0], out["r_base"][0]))   # same costs, same timing

    def test_too_few_coins_means_cash(self):
        P = FakePanel(n=14)
        W = weekly.WeeklyEngine(P, start_day=0)
        out = W.run(score_feature(P, np.random.default_rng(0).random((70, 14))), seeds=range(2))
        self.assertEqual(out["log"]["entries"], 0)
        self.assertTrue(np.allclose(out["r_base"], 0.0))

    def test_planted_effect_shows_up(self):
        P = FakePanel()
        W = weekly.WeeklyEngine(P)
        vals = np.tile(np.arange(20, 0, -1, dtype=float), (70, 1))
        out = W.run(score_feature(P, vals), seeds=range(5), planted=lambda k, j: 0.01)
        exc = out["r_base"] - out["r_controls"].mean(1)
        self.assertTrue(np.all(exc[1:-1] > 0.009))                            # ~ +1% a week on a fully invested book


    def test_controls_need_score(self):
        """N2: a coin with no score that Monday is not eligible as a control."""
        P = FakePanel()
        vals = np.tile(np.arange(20, 0, -1, dtype=float), (70, 1))
        vals[:, 10:] = np.nan                                                  # coins 10..19 have no score
        W = weekly.WeeklyEngine(P, min_eligible=5)
        picks = []
        orig = W._control_draws
        W._control_draws = lambda *a: picks.extend(orig(*a)) or picks[-len(a[3]):]
        W.run(score_feature(P, vals), seeds=range(30), controls_need_score=True)
        self.assertTrue(picks and all(c < 10 for c in picks))
        picks.clear()
        W.run(score_feature(P, vals), seeds=range(30))
        self.assertTrue(any(c >= 10 for c in picks))                          # the old behaviour, for contrast


class EventEngineBookkeeping(unittest.TestCase):
    def setUp(self):
        self.P = FakePanel(n=10, days=40)
        self.E = events.EventEngine(self.P, None)
        for t in range(1, 40):                                                 # every trade cached: +1%, exits 3 days later
            for j in range(10):
                self.E.cache[(j, t)] = {"filled": True, "ret_base": 0.01 * (j + 1), "ret_high": 0.0, "exit_day": t + 3}

    def test_reentry_block_and_controls(self):
        out = self.E.run([(0, 5), (0, 6), (0, 12), (1, 5)], seeds=range(50))
        got = [(e["j"], e["t"]) for e in out["events"]]
        # coin 0: entry day 6, exit day 9, blocked through day 9 + 5 - 1 = 13 -> the signal on day 12 (entry 13) is blocked
        self.assertEqual(got, [(0, 6), (1, 6)])
        self.assertEqual(out["missed"]["blocked"], 2)
        e0 = out["events"][0]
        self.assertTrue(np.all(np.isin(np.round(e0["ctrl"] * 100), np.arange(3, 11))))   # never coin 0 or the other signaller (coin 1)

    def test_uncached_trade_refused(self):
        with self.assertRaises(KeyError):
            self.E.trade(0, 0)

    def test_planted_added_after_round_trip_share(self):
        out = self.E.run([(2, 5)], seeds=range(5), planted=lambda e: 0.05)
        rt = costs.round_trip(costs.cost_class("C02", "L2"), "base")
        self.assertAlmostEqual(out["events"][0]["ret_base"], 0.03 + 0.05 * (1 - rt))


# ---------------------------------------------------------------------------------------------- csv helpers
class CsvHelpers(unittest.TestCase):
    """A results file keeps one meaning per column: a row whose keys differ from the header is refused (power.csv
    once got event rows written under the weekly condition names)."""
    def setUp(self):
        import m001b_false_discovery as M
        self.M, self.old, self.dir = M, M.OUT, tempfile.mkdtemp()
        M.OUT = self.dir

    def tearDown(self):
        self.M.OUT = self.old
        shutil.rmtree(self.dir)

    def test_header_mismatch_refused(self):
        self.M.append("x.csv", {"a": 1, "b": 2})
        self.M.append("x.csv", {"a": 3, "b": 4})
        with self.assertRaises(ValueError):
            self.M.append("x.csv", {"a": 5, "c": 6})
        with self.assertRaises(ValueError):
            self.M.append("x.csv", {"b": 7, "a": 8})            # same names, other order
        self.assertEqual([r["a"] for r in self.M.read("x.csv")], ["1", "3"])

    def test_mixed_engine_rows_share_one_header(self):
        M = self.M
        w = {"p": 0.1, "est": 0.0, "lo": 0.0, "hi": 0.0, "n": 5, "pass_rest": False, **{c: True for c in M.CONDS_W}}
        e = {"p": 0.2, "est": 0.0, "lo": 0.0, "hi": 0.0, "n": 5, "pass_rest": False, **{c: True for c in M.CONDS_E}}
        M.append("p.csv", M.clean({"id": "w", **M.result_row(w, "both")}))
        M.append("p.csv", M.clean({"id": "e", **M.result_row(e, "both")}))
        rw, re_ = M.read("p.csv")
        self.assertEqual(rw["c1_ci"], "")                      # not an event condition for a weekly row
        self.assertEqual(re_["c2_total_base"], "")             # not a weekly condition for an event row
        self.assertEqual(re_["c1_ci"], "True")


if __name__ == "__main__":
    unittest.main()
