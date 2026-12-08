"""H-009 episode rules on synthetic BTC closes. No real data."""
import os, sys, unittest
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import h009_crash_recovery as H  # noqa: E402


def closes(*segments):
    return np.concatenate([np.full(n, float(px)) for n, px in segments])


class Episodes(unittest.TestCase):
    def test_trigger_rearm_and_sample_start(self):
        c = closes((100, 100), (20, 65), (40, 90), (20, 60), (60, 100))
        D, hi = H.drawdown(c)
        eps = H.episodes(D, hi, 0, lo=0, hi_day=len(c) - 1)
        self.assertEqual([e["t0"] for e in eps], [100, 160])          # re-armed at 90 (> -15%), >= 30 days later
        self.assertEqual(eps[0]["H0"], 100)
        # a crash already under way at the sample start is not a new trigger
        self.assertEqual([e["t0"] for e in H.episodes(D, hi, 0, lo=105, hi_day=len(c) - 1)], [160])

    def test_no_rearm_without_recovery_or_before_30_days(self):
        c = closes((100, 100), (10, 65), (5, 90), (10, 60), (100, 80))
        D, hi = H.drawdown(c)
        self.assertEqual([e["t0"] for e in H.episodes(D, hi, 0, lo=0, hi_day=len(c) - 1)], [100])

    def test_wilson(self):
        lo, hi = H.wilson(8, 8)
        self.assertEqual(hi, 1.0); self.assertGreater(lo, 0.6)
        self.assertEqual(H.wilson(0, 0), (None, None))


if __name__ == "__main__":
    unittest.main()
