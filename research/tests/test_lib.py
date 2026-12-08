"""research/lib tests (R-01 Part C). Synthetic data and temp folders only; never the real data folder.
Run:  python -m unittest discover -s research/tests"""
import json, os, shutil, subprocess, sys, tempfile, unittest
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
from lib import costs, controls, data, exits, prereg, regime, stats, symbols, universe  # noqa: E402

DAY = 86400
T0 = int(pd.Timestamp("2024-01-01", tz="UTC").timestamp())
AP = {"XBTUSD": ("BTC", "USD"), "XBTAUSD": ("BTC", "AUSD"), "AUSD": ("A", "USD"), "TUSD": ("T", "USD")}


def frame(pairs, days, price=None, dv=None, skip=()):
    """Synthetic daily table: pair -> constant-ish prices with a little noise; dv per day."""
    rows = []
    for k, p in enumerate(pairs):
        rng = np.random.default_rng(k)
        c = 10.0
        for d in range(days):
            if (p, d) in skip:
                continue
            c = (price or {}).get((p, d), c * (1 + rng.normal(0, 0.03)))
            vol = (dv or {}).get((p, d), 2e6) / c
            rows.append({"pair": p, "ts": T0 + d * DAY, "o": c, "h": c * 1.01, "l": c * 0.99, "c": c, "v": vol, "trades": 10})
    df = pd.DataFrame(rows)
    df["dv"] = df["c"] * df["v"]
    return df


class Symbols(unittest.TestCase):
    def test_known_mappings_and_z_coins_survive(self):
        m = symbols.Mapper(["ZECUSD", "ZECEUR", "AI16ZUSD", "AI16ZEUR", "MINAUSD", "MINAEUR", "XBTUSD"], assetpairs=AP)
        self.assertEqual(m.split("XBTUSD")[:2], ("BTC", "USD"))
        self.assertEqual(m.split("XBTAUSD")[:2], ("BTC", "AUSD"))
        self.assertEqual(m.split("AUSD")[:2], ("A", "USD"))
        self.assertEqual(m.split("ZECUSD")[:2], ("ZEC", "USD"))          # a "Z..." coin is a coin
        self.assertEqual(m.split("AI16ZUSD")[:2], ("AI16Z", "USD"))
        self.assertEqual(m.split("MINAUSD")[:2], ("MINA", "USD"))        # not MIN/AUSD
        self.assertEqual(m.split("XDGUSD")[:2], ("DOGE", "USD"))
        self.assertTrue(m.usd_spot("ZECUSD")); self.assertFalse(m.usd_spot("XBTAUSD"))
        self.assertIn("MATIC", symbols.RENAMES)


class Data(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.root, True)

    def test_missing_file_raises(self):
        with self.assertRaises(FileNotFoundError):
            data.load(1440, root=self.root)

    def test_missing_pair_raises_and_incomplete_last_bar_dropped(self):
        os.makedirs(os.path.join(self.root, "kraken", "parquet"))
        df = frame(["AAAUSD"], 5).drop(columns="dv")
        df.to_parquet(data.parquet_path(1440, self.root), index=False)
        with self.assertRaises(KeyError):
            data.load(1440, ["NOPEUSD"], root=self.root)
        now = T0 + 4 * DAY + 3600                      # the 5th day is still in progress
        got = data.load(1440, ["AAAUSD"], root=self.root, complete_at=now)
        self.assertEqual(len(got), 4)
        self.assertEqual(len(data.load(1440, ["AAAUSD"], root=self.root)), 5)


class Universe(unittest.TestCase):
    def setUp(self):
        self.pairs = ["AAAUSD", "BBBUSD", "CCCUSD", "DDDUSD", "XBTUSD", "USDCUSD"]
        self.m = symbols.Mapper(self.pairs, assetpairs=dict(AP, USDCUSD=("USDC", "USD")))

    def test_rules(self):
        dv = {("BBBUSD", d): 100_000 for d in range(200)}                 # too thin
        u = universe.Universe(frame(self.pairs, 200, dv=dv), self.m)
        el = u.eligible("2024-06-01")
        self.assertEqual(set(el.index), {"AAAUSD", "CCCUSD", "DDDUSD"})   # no BTC, no stablecoin, no thin coin
        self.assertTrue((el["band"] == "L2").all())
        self.assertTrue(u.eligible("2024-03-15").empty)                    # under 90 days of history

    def test_no_look_ahead(self):
        """Injecting a future price spike and volume surge doesn't change eligible(date)."""
        base = frame(self.pairs, 200, dv={("BBBUSD", d): 100_000 for d in range(200)})
        D = 150
        surge = {("BBBUSD", d): 100_000 for d in range(D)}
        surge.update({("BBBUSD", d): 9e9 for d in range(D, 200)})
        spiked = frame(self.pairs, 200, dv=surge, price={("AAAUSD", d): 1e6 for d in range(D, 200)})
        date = pd.Timestamp(T0 + D * DAY, unit="s", tz="UTC")
        a = universe.Universe(base, self.m).table(date)
        b = universe.Universe(spiked, self.m).table(date)
        pd.testing.assert_frame_equal(a, b)

    def test_missing_bars_count_as_zero_volume(self):
        skip = {("AAAUSD", d) for d in range(100, 150) if d % 2}
        u = universe.Universe(frame(self.pairs, 200, skip=skip), self.m)
        t = u.table(pd.Timestamp(T0 + 150 * DAY, unit="s", tz="UTC"))
        self.assertLess(t.loc["AAAUSD", "bars_90"], 90)


class Regime(unittest.TestCase):
    def test_no_look_ahead(self):
        btc = frame(["XBTUSD"], 400)
        D = 300
        later = btc.copy(); later.loc[later["ts"] >= T0 + D * DAY, "c"] *= 100
        date = pd.Timestamp(T0 + D * DAY, unit="s").strftime("%Y-%m-%d")
        th = regime.Regime(btc).thresholds("2024-01-01", "2024-10-01")
        self.assertEqual(regime.Regime(btc).label(date, th), regime.Regime(later).label(date, th))
        self.assertIsNotNone(regime.Regime(btc).label(date, th)["above_200"])


class Costs(unittest.TestCase):
    def test_round_trip_table(self):
        self.assertAlmostEqual(costs.round_trip("L1", "base"), 1 - (0.993 * 0.992) / (1.007 * 1.008), places=12)
        self.assertAlmostEqual(costs.round_trip("BTC/ETH", "low"), 1 - (0.99975 * 0.992) / (1.0 * 1.004), places=12)
        self.assertAlmostEqual(costs.round_trip("L2", "high"), 1 - (0.993 * 0.992) / (1.007 * 1.008), places=12)
        t = costs.table()
        self.assertLess(t[("L3", "base")], t[("L2", "base")]); self.assertLess(t[("L2", "base")], t[("L1", "base")])
        self.assertEqual(costs.cost_class("ETH", "L1"), "BTC/ETH")


class Controls(unittest.TestCase):
    def test_pool_is_eligible_same_band_and_seeded(self):
        pairs = ["AAAUSD", "BBBUSD", "CCCUSD", "DDDUSD", "EEEUSD"]
        dv = {("EEEUSD", d): 100_000 for d in range(200)}
        dv.update({("DDDUSD", d): 20e6 for d in range(200)})                  # L3, not the event's band
        u = universe.Universe(frame(pairs, 200, dv=dv), symbols.Mapper(pairs, assetpairs={}))
        date = "2024-06-01"
        r = controls.draw(u, "AAAUSD", date, seeds=range(50), signalling={"CCCUSD"})
        el = u.eligible(date)
        self.assertEqual(r["pool"], ["BBBUSD"])
        for p in r["pool"]:
            self.assertIn(p, el.index)
        self.assertTrue(r["thin_control"])
        self.assertEqual(r, controls.draw(u, "AAAUSD", date, seeds=range(50), signalling={"CCCUSD"}))


class Stats(unittest.TestCase):
    def test_known_answers(self):
        self.assertEqual(stats.sign_test([1] * 10), (10, 10, 2 / 1024))
        self.assertEqual(stats.sign_test([1, -1])[2], 1.0)
        est, lo, hi = stats.block_bootstrap([0.05] * 12, [f"2024-{m:02d}" for m in range(1, 13)], n=200)
        self.assertAlmostEqual(est, 0.05); self.assertAlmostEqual(lo, 0.05); self.assertAlmostEqual(hi, 0.05)
        obs, p = stats.permutation_test([1, 2, 3], [1, 2, 3], n=500)
        self.assertEqual(obs, 0.0); self.assertGreater(p, 0.9)
        obs, p = stats.permutation_test([10] * 20, [0] * 20, n=500)
        self.assertLess(p, 0.01)
        self.assertAlmostEqual(stats.without_best([1, 2, 3, 100, 200]), 2.0)

    def test_bootstrap_ci_widens_with_month_clustering(self):
        vals = [0.3] * 10 + [-0.01] * 30
        months = ["2024-01"] * 10 + [f"2024-{m:02d}" for m in range(2, 12) for _ in range(3)]
        est, lo, hi = stats.block_bootstrap(vals, months, n=2000, seed=1)
        self.assertLess(lo, est); self.assertGreater(hi, est)


class Prereg(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(); self.addCleanup(shutil.rmtree, self.root, True)
        g = lambda *a: subprocess.run(["git", "-C", self.root] + list(a), check=True, capture_output=True)
        g("init", "-q"); g("config", "user.email", "t@example.invalid"); g("config", "user.name", "t")
        os.makedirs(os.path.join(self.root, "research", "hypotheses"))
        self.h = os.path.join(self.root, "research", "hypotheses", "H-X.md")
        with open(self.h, "w", newline="\n") as f:
            f.write("hypothesis\n")
        sha = prereg._sha(self.h)
        with open(os.path.join(self.root, "research", "hypotheses", "README.md"), "w") as f:
            f.write(f"| File | sha256 | Registered |\n|---|---|---|\n| H-X.md | {sha} | 2026-12-06 |\n")
        g("add", "-A"); g("commit", "-q", "-m", "register", "--date", "2026-01-01T00:00:00")
        self.g = g

    def test_registered_and_committed_passes(self):
        r = prereg.check(self.h, root=self.root)
        self.assertEqual(len(r["commit"]), 40)

    def test_changed_hypothesis_refused(self):
        with open(self.h, "a") as f:
            f.write("edited\n")
        with self.assertRaises(prereg.PreregError):
            prereg.check(self.h, root=self.root)

    def test_uncommitted_hypothesis_refused(self):
        h2 = os.path.join(self.root, "research", "hypotheses", "H-Y.md")
        with open(h2, "w") as f:
            f.write("x\n")
        with open(os.path.join(self.root, "research", "hypotheses", "README.md"), "a") as f:
            f.write(f"| H-Y.md | {prereg._sha(h2)} | 2026-12-06 |\n")
        with self.assertRaises(prereg.PreregError):
            prereg.check(h2, root=self.root)

    def test_holdout_locked_without_committed_in_sample_result(self):
        res = os.path.join(self.root, "research", "insample.md")
        with self.assertRaises(prereg.PreregError):
            prereg.unlock_holdout(res, root=self.root)          # doesn't exist
        with open(res, "w") as f:
            f.write("in-sample\n")
        with self.assertRaises(prereg.PreregError):
            prereg.unlock_holdout(res, root=self.root)          # not committed
        self.g("add", "-A"); self.g("commit", "-q", "-m", "in-sample", "--date", "2026-01-02T00:00:00")
        self.assertEqual(prereg.unlock_holdout(res, root=self.root)["sha256"], prereg._sha(res))


def bars_flat(n=30, px=100.0):
    """Quiet history: 2% daily range -> room = 10% (the floor), hard stop 16% under cost, +50% at 150."""
    return [{"ts": T0 + d * DAY, "o": px, "h": px * 1.01, "l": px * 0.99, "c": px, "v": 1.0, "dv": px} for d in range(n)]


def bar(d, o, h, l, c):
    return {"ts": T0 + d * DAY, "o": o, "h": h, "l": l, "c": c, "v": 1.0, "dv": c}


class Exits(unittest.TestCase):
    def test_gap_through_the_hard_stop_fills_at_the_open(self):
        b = bars_flat() + [bar(30, 100, 101, 99, 100), bar(31, 70, 72, 65, 66)]
        r = exits.simulate(b, 30, 100.0, "L2")
        self.assertEqual(r["legs"][-1]["px"], 70)
        self.assertIn("gap", r["reason"])
        self.assertAlmostEqual(r["ret"], 70 * (1 - 0.008) / costs.buy_price(100, "L2", "base") - 1)

    def test_intraday_stop_fills_at_the_stop_minus_slippage(self):
        b = bars_flat() + [bar(30, 100, 101, 99, 100), bar(31, 95, 96, 80, 90)]
        r = exits.simulate(b, 30, 100.0, "L2")
        self.assertAlmostEqual(r["legs"][-1]["px"], 84.0)
        self.assertAlmostEqual(r["legs"][-1]["proceeds"], 84 * (1 - 0.0035) * (1 - 0.008))

    def test_soft_stop_sells_at_the_next_open(self):
        b = bars_flat() + [bar(30, 100, 101, 88, 89), bar(31, 87, 88, 86, 87)]
        r = exits.simulate(b, 30, 100.0, "L2")
        self.assertEqual(r["legs"][-1]["px"], 87); self.assertIn("soft", r["reason"])

    def test_same_bar_stop_and_target_uses_hourly(self):
        b = bars_flat() + [bar(30, 100, 101, 99, 100), bar(31, 100, 160, 80, 120)]
        day = T0 + 31 * DAY
        tp_first = [{"ts": day + h * 3600, "o": 100, "h": 155 if h == 2 else 101, "l": 99 if h != 5 else 80, "c": 100} for h in range(24)]
        stop_first = [{"ts": day + h * 3600, "o": 100, "h": 155 if h == 5 else 101, "l": 80 if h == 2 else 99, "c": 100} for h in range(24)]
        a = exits.simulate(b, 30, 100.0, "L2", hourly=tp_first)
        self.assertEqual([l["why"] for l in a["legs"]], ["+50% third", "hard stop"])
        z = exits.simulate(b, 30, 100.0, "L2", hourly=stop_first)
        self.assertEqual([l["why"] for l in z["legs"]], ["hard stop"])
        n = exits.simulate(b, 30, 100.0, "L2", hourly=None)
        self.assertEqual([l["why"] for l in n["legs"]], ["hard stop"])          # no hourly: stop first
        self.assertTrue(any("no hourly" in f for f in n["flags"]))

    def test_delisting_and_censoring(self):
        b = bars_flat() + [bar(30, 100, 101, 99, 100), bar(31, 101, 102, 100, 101)]
        d = exits.simulate(b, 30, 100.0, "L2", delisted=True)
        self.assertTrue(d["delisted"])
        self.assertAlmostEqual(d["ret"], 101 * (1 - 0.0035 - 0.02) * (1 - 0.008) / costs.buy_price(100, "L2", "base") - 1)
        self.assertAlmostEqual(d["ret_stress"], 101 * 0.5 / costs.buy_price(100, "L2", "base") - 1)
        c = exits.simulate(b, 30, 100.0, "L2")
        self.assertTrue(c["censored"]); self.assertFalse(c["delisted"])

    def test_trailing_stop_never_moves_down_and_breakeven(self):
        up = [bar(30 + k, 100 + 10 * k, 101 + 10 * k, 99 + 10 * k, 100 + 10 * k) for k in range(5)]
        b = bars_flat() + up + [bar(35, 130, 131, 110, 112), bar(36, 104, 105, 103, 104)]   # close under the trailed soft stop, low above the hard stop
        r = exits.simulate(b, 30, 100.0, "L2")
        self.assertIn("soft", r["reason"]); self.assertEqual(r["legs"][-1]["px"], 104)   # next open, a gain

    def test_core_coin_has_only_the_disaster_stop(self):
        b = bars_flat() + [bar(30, 100, 101, 99, 100), bar(31, 100, 160, 60, 70), bar(32, 70, 71, 54, 60)]
        r = exits.simulate(b, 30, 100.0, "BTC/ETH", core=True)
        self.assertEqual([l["why"] for l in r["legs"]], ["hard stop"])
        self.assertAlmostEqual(r["legs"][0]["px"], 55.0)


if __name__ == "__main__":
    unittest.main()
