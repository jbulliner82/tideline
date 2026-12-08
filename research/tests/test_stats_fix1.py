"""M-001b fix 1, section 2 (DRAFT): the small-sample block bootstrap p, on known answers. Synthetic data only.
Run:  python -m unittest discover -s research/tests"""
import math, os, sys, unittest
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from lib import stats  # noqa: E402


def months_from(y, m, count):
    out = []
    for _ in range(count):
        out.append(f"{y:04d}-{m:02d}")
        m += 1
        if m == 13:
            y, m = y + 1, 1
    return out


class StudentT(unittest.TestCase):
    """Table values (two-sided 95% and one-sided 5% critical points)."""
    def test_tail_table(self):
        for t, df, p in ((2.132, 4, 0.05), (2.776, 4, 0.025), (1.746, 16, 0.05), (2.120, 16, 0.025),
                         (12.706, 1, 0.025), (3.182, 3, 0.025), (1.645, 1e7, 0.05)):
            self.assertAlmostEqual(stats.t_sf(t, df), p, delta=2e-4, msg=(t, df))

    def test_symmetry_and_centre(self):
        self.assertAlmostEqual(stats.t_sf(0.0, 5), 0.5, places=12)
        for x in (0.3, 1.7, 4.2):
            self.assertAlmostEqual(stats.t_sf(-x, 7), 1 - stats.t_sf(x, 7), places=12)

    def test_quantiles(self):
        for q, df, t in ((0.975, 4, 2.776), (0.975, 16, 2.120), (0.975, 3, 3.182), (0.95, 4, 2.132)):
            self.assertAlmostEqual(stats.t_ppf(q, df), t, delta=1e-3)
        self.assertAlmostEqual(stats.t_sf(stats.t_ppf(0.9917, 16), 16), 0.0083, places=9)


class BlockBootstrapT(unittest.TestCase):
    def series(self, n_months, seed=1, mu=0.0, per_month=3):
        rng = np.random.default_rng(seed)
        ms = months_from(2025, 1, n_months)
        months = [m for m in ms for _ in range(per_month)]
        return rng.normal(mu, 0.05, len(months)), months

    def test_block_counts(self):
        """k = ceil(M / 3): 12 months -> 4 (testable), 13 -> 5, 51 -> 17; 9 -> 3 (too short); <= 3 -> no p."""
        for M, k, short in ((12, 4, False), (13, 5, False), (51, 17, False), (10, 4, False), (9, 3, True), (4, 2, True)):
            v, m = self.series(M)
            r = stats.block_bootstrap_t(v, m, block=3, n=2000)
            self.assertEqual((r["k"], r["df"], r["months"]), (k, k - 1, M))
            self.assertEqual(r["too_short"], short)
            self.assertEqual(r["can_pass"], not short)

    def test_sparse_values_count_only_blocks_that_hold_values(self):
        """Rev 2: a 51-month calendar has 17 three-month blocks, but values in 3 of them give k = 3: too short."""
        cal = months_from(2021, 1, 51)                                     # 2021-01 .. 2025-03
        months = ["2021-01", "2021-02", "2022-06", "2022-06", "2025-03"]  # blocks 0, 5 and 16
        v = [0.02, 0.01, 0.03, -0.01, 0.02]
        r = stats.block_bootstrap_t(v, months, block=3, n=2000, calendar=cal)
        self.assertEqual((r["k"], r["k_draw"], r["df"], r["months"]), (3, 17, 2, 51))
        self.assertTrue(r["too_short"])
        self.assertFalse(r["can_pass"])
        # the same values in 5 different blocks: k = 5, testable
        months5 = ["2021-01", "2021-07", "2022-06", "2023-09", "2025-03"]  # blocks 0, 2, 5, 10, 16
        r5 = stats.block_bootstrap_t(v, months5, block=3, n=2000, calendar=cal)
        self.assertEqual((r5["k"], r5["df"]), (5, 4))
        self.assertFalse(r5["too_short"])
        # blocks are cut from the calendar's first month: two values in adjacent months that straddle a cut are 2 blocks
        r2 = stats.block_bootstrap_t([0.1, 0.2], ["2021-03", "2021-04"], block=3, n=500, calendar=cal)
        self.assertEqual(r2["k"], 2)

    def test_values_in_one_block_refused(self):
        """A long calendar whose values all sit in one block gives no p."""
        cal = months_from(2021, 1, 24)
        with self.assertRaises(ValueError):
            stats.block_bootstrap_t([0.1, 0.2, 0.3], ["2021-01", "2021-02", "2021-03"], block=3, n=500, calendar=cal)

    def test_one_block_refused(self):
        for M in (1, 2, 3):
            v, m = self.series(M)
            with self.assertRaises(ValueError):
                stats.block_bootstrap_t(v, m, block=3, n=500)

    def test_block_is_required(self):
        v, m = self.series(12)
        with self.assertRaises(TypeError):
            stats.block_bootstrap_t(v, m)                                   # no default block length

    def test_formula(self):
        """p, t and the interval follow the section 2 formulas from the returned se_boot, for k = 4, 5, 17."""
        for M in (12, 13, 51):
            v, m = self.series(M, seed=M, mu=0.01)
            r = stats.block_bootstrap_t(v, m, block=3, n=4000, seed=3)
            k = r["k"]
            scale = r["se_boot"] * math.sqrt(k / (k - 1))
            self.assertAlmostEqual(r["t"], v.mean() / scale, places=12)
            self.assertAlmostEqual(r["p"], stats.t_sf(v.mean() / scale, k - 1), places=12)
            half = stats.t_ppf(0.975, k - 1) * scale
            self.assertAlmostEqual(r["lo"], v.mean() - half, places=12)
            self.assertAlmostEqual(r["hi"], v.mean() + half, places=12)

    def test_same_draws_as_percentile_p(self):
        """The percentile p beside it is exactly block_bootstrap_p's (same seed, same resamples)."""
        for M, block in ((13, 3), (51, 3), (13, 1), (20, 2)):
            v, m = self.series(M, seed=7, mu=0.005)
            r = stats.block_bootstrap_t(v, m, block=block, n=3000, seed=11)
            est, lo, hi, p = stats.block_bootstrap_p(v, m, n=3000, block=block, seed=11)
            self.assertEqual(r["p_percentile"], p)
            self.assertEqual((r["pct_lo"], r["pct_hi"]), (lo, hi))
            self.assertAlmostEqual(r["est"], est, places=12)

    def test_matches_one_sample_t_test(self):
        """Known answer: one value per month with 1-month blocks is the i.i.d. bootstrap, whose se is s/sqrt(M) times
        sqrt((M-1)/M); the k/(k-1) correction undoes that, so t and p match the textbook one-sample t-test (df M-1)
        up to resampling noise."""
        rng = np.random.default_rng(5)
        for M in (8, 13, 30):
            v = rng.normal(0.01, 0.05, M)
            m = months_from(2024, 3, M)
            r = stats.block_bootstrap_t(v, m, block=1, n=40_000, seed=2)
            t_direct = v.mean() / (v.std(ddof=1) / math.sqrt(M))
            self.assertEqual(r["df"], M - 1)
            self.assertAlmostEqual(r["t"] / t_direct, 1.0, delta=0.02, msg=M)
            self.assertAlmostEqual(r["p"], stats.t_sf(t_direct, M - 1), delta=0.006, msg=M)

    def test_side_less(self):
        v, m = self.series(13, seed=4, mu=-0.01)
        g = stats.block_bootstrap_t(v, m, block=3, n=3000, side="greater")
        l = stats.block_bootstrap_t(v, m, block=3, n=3000, side="less")
        self.assertAlmostEqual(g["p"] + l["p"], 1.0, places=12)
        self.assertLess(l["p"], 0.5)

    def test_stricter_than_percentile_with_few_blocks(self):
        """With 5 blocks the corrected p is never smaller than the percentile p on a clear positive mean (the reason
        for the fix)."""
        for seed in range(5):
            v, m = self.series(13, seed=seed, mu=0.02)
            r = stats.block_bootstrap_t(v, m, block=3, n=4000)
            self.assertGreaterEqual(r["p"], r["p_percentile"])


class BlockMeansT(unittest.TestCase):
    def test_equal_blocks_match_t_on_block_means(self):
        ms = months_from(2025, 1, 12)
        rng = np.random.default_rng(9)
        v = rng.normal(0.01, 0.05, 36)
        months = [m for m in ms for _ in range(3)]
        r = stats.block_means_t(v, months, block=3)
        g = v.reshape(4, 9).mean(1)                                          # 4 blocks of 3 months x 3 values
        t = g.mean() / (g.std(ddof=1) / 2.0)
        self.assertEqual((r["blocks"], r["df"]), (4, 3))
        self.assertAlmostEqual(r["t"], t, places=12)
        self.assertAlmostEqual(r["p"], stats.t_sf(t, 3), places=12)

    def test_one_block_refused(self):
        with self.assertRaises(ValueError):
            stats.block_means_t([0.1, 0.2], ["2025-01", "2025-02"], block=3)


if __name__ == "__main__":
    unittest.main()
