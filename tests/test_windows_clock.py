"""W1 (Dec 5 2026). The owner's PC runs Python 3.12 on Windows, where time.time() ticks every 15.6 ms, and Kraken
stamps fills to 0.1 ms, so two fills found in one reconcile can carry the same time. v7 then fell back to ledger
order, which booked a dip buy before the stop that sold the old position: the reviewer's V2 and R6 tests failed on
the PC and passed on Linux, and the installer put the old version back. These re-run both scenarios on a
Windows-like clock and on a frozen clock (every fill the same moment), and check the sort key directly."""
import math, os, sys, time, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT); sys.path.insert(0, HERE)
import live
import test_review_v7 as rv

_REAL = time.time


def windows_clock(test):
    """time.time() as Python 3.12 gives it on Windows: 64 ticks a second."""
    time.time = lambda: math.floor(_REAL() * 64) / 64.0
    test.addCleanup(setattr, time, "time", _REAL)


def frozen_clock(test):
    """Every fill, every look at the clock, the same moment."""
    t = float(math.floor(_REAL()))
    time.time = lambda: t
    test.addCleanup(setattr, time, "time", _REAL)


class W1_FillOrderKey(unittest.TestCase):
    def test_a_sale_stamped_the_same_moment_is_booked_first(self):
        same = {"closetm": 1765000000.1234}
        self.assertLess(live._fill_order(same, {"side": "sell"}), live._fill_order(same, {"side": "buy"}))

    def test_an_earlier_close_still_goes_first_whatever_the_side(self):
        self.assertLess(live._fill_order({"closetm": 100.0}, {"side": "buy"}),
                        live._fill_order({"closetm": 100.0001}, {"side": "sell"}))

    def test_an_order_still_open_goes_after_every_closed_one(self):
        for still_open in ({}, {"closetm": None}, {"closetm": 0}, {"closetm": ""}):
            self.assertLess(live._fill_order({"closetm": 4e9}, {"side": "buy"}), live._fill_order(still_open, {"side": "buy"}))
        self.assertLess(live._fill_order({}, {"side": "sell"}), live._fill_order({}, {"side": "buy"}))


class W1_V2_OnAWindowsClock(rv.V2_SameMinuteStopAndDipStillMerge):
    def setUp(self):
        windows_clock(self); super().setUp()


class W1_V2_AllFillsOneMoment(rv.V2_SameMinuteStopAndDipStillMerge):
    def setUp(self):
        frozen_clock(self); super().setUp()


class W1_R6_OnAWindowsClock(rv.R6_FillOrderMixesTwoClocks):
    def setUp(self):
        windows_clock(self); super().setUp()


class W1_R6_AllFillsOneMoment(rv.R6_FillOrderMixesTwoClocks):
    def setUp(self):
        frozen_clock(self); super().setUp()


if __name__ == "__main__":
    unittest.main()
