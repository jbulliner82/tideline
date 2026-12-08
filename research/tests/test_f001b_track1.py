"""F-001b Track 1 on synthetic snapshots (no real data): the trailing-window loader, look-ahead safety, the H-012 and
H-013 scores, the weekly decision rule, the hard-stop replay and the never-overwrite rule.
Run:  python -m unittest discover -s research/tests"""
import hashlib, json, math, os, shutil, sys, tempfile, unittest
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(1, os.path.dirname(os.path.dirname(HERE)))                   # autopilot (pure helpers only)
import f001b_track1 as T1  # noqa: E402

DAY = 86400
CUT = "2026-12-07"                                                            # a Monday


def ts(s):
    return int(pd.Timestamp(s, tz="UTC").timestamp())


def make_snapshot(raw, n_coins=20, days=260, seed=0, spike_after=None, name=CUT, fetched="2026-12-07T05:00:00+00:00"):
    """Daily bars for n_coins alts plus XBTUSD, ending with the (incomplete) bar dated the cutoff and the next day,
    as REST returns them. spike_after: multiply every bar dated on/after that date by 10 (look-ahead probe)."""
    rng = np.random.default_rng(seed)
    d = os.path.join(raw, name)
    os.makedirs(d)
    pairs = [f"C{chr(65 + i)}{chr(65 + i)}USD" for i in range(n_coins)] + ["XBTUSD"]
    ap = {"error": [], "result": {p: {"altname": p, "wsname": ("XBT" if p == "XBTUSD" else p[:-3]) + "/USD"} for p in pairs}}
    man = []

    def keep(f, obj):
        body = json.dumps(obj).encode()
        with open(os.path.join(d, f), "wb") as fh:
            fh.write(body)
        man.append({"file": f, "url": "synthetic", "sha256": hashlib.sha256(body).hexdigest(), "fetched_at": fetched})

    keep("AssetPairs.json", ap)
    end = ts(CUT) + DAY                                                       # bars dated up to the day after the cutoff
    for j, p in enumerate(pairs):
        px = 10.0 + j
        bars = []
        for t in range(end - days * DAY, end + DAY, DAY):
            r = rng.normal(0.002 * (j % 7 - 3), 0.04)
            o, c = px, px * math.exp(r)
            h, l = max(o, c) * 1.01, min(o, c) * 0.99
            v = 2e6 / c
            if spike_after and t >= ts(spike_after):
                o, h, l, c = o * 10, h * 10, l * 10, c * 10
            bars.append([t, f"{o:.8f}", f"{h:.8f}", f"{l:.8f}", f"{c:.8f}", f"{c:.8f}", f"{v:.8f}", 100])
            px = c
        keep(f"{p}.json", {"error": [], "result": {p: bars, "last": end}})
    with open(os.path.join(d, "manifest.jsonl"), "w") as f:
        for r in man:
            f.write(json.dumps(r) + "\n")
    return d


class Interpretations(unittest.TestCase):
    """Research Lab additions to the Track 1 interpretations (2026-12-07)."""
    def test_breakout_window_binds(self):
        def frame(counts):
            return pd.DataFrame([{"pair": p, "ts": k} for p, n in counts.items() for k in range(n)])
        daily = frame({"AAA": 80, "BBB": 150, "CCC": 50})
        full = frame({"AAA": 200, "BBB": 400, "CCC": 60})
        self.assertEqual(T1.breakout_window_binds(daily, full, ["AAA", "BBB", "CCC", "DDD"], 90),
                         [{"pair": "AAA", "bars_in_window": 80, "bars_in_snapshot": 200}])

    def test_run_logs_the_binds(self):
        raw, out = tempfile.mkdtemp(), tempfile.mkdtemp()
        try:
            make_snapshot(raw, days=300)
            d = T1.run(CUT, out=out, raw=raw)
            with open(os.path.join(d, "run.json"), encoding="utf-8") as f:
                meta = json.load(f)
            self.assertEqual(meta["breakout_window_binds"]["count"], 0)
            self.assertEqual(meta["breakout_window_binds"]["min_bars"], 90)
        finally:
            shutil.rmtree(raw)
            shutil.rmtree(out)

    def test_h013_has_one_definition(self):
        import inspect
        src = inspect.getsource(T1.signals)
        self.assertIn("h013_parts(", src)
        self.assertNotIn(".rolling(L", src)


class Window(unittest.TestCase):
    def setUp(self):
        self.raw = tempfile.mkdtemp()

    def tearDown(self):
        shutil.rmtree(self.raw)

    def test_only_closed_bars_inside_the_window(self):
        make_snapshot(self.raw)
        snap, man = T1.snapshot_for(ts(CUT), self.raw)
        df = T1.load_window(ts(CUT), snap, man)
        self.assertEqual(int(df["ts"].max()), ts(CUT) - DAY)                  # the Sunday bar, nothing later
        self.assertEqual(int(df["ts"].min()), ts(CUT) - T1.READ_DAYS * DAY)
        self.assertTrue((df["available_at"] <= ts(CUT)).all())

    def test_snapshot_must_be_fetched_after_the_cutoff(self):
        make_snapshot(self.raw, fetched="2026-12-06T23:00:00+00:00")
        with self.assertRaises(FileNotFoundError):
            T1.snapshot_for(ts(CUT), self.raw)

    def test_tampered_file_refused(self):
        d = make_snapshot(self.raw)
        with open(os.path.join(d, "CAAUSD.json"), "ab") as fh:
            fh.write(b" ")
        snap, man = T1.snapshot_for(ts(CUT), self.raw)
        with self.assertRaises(ValueError):
            T1.load_window(ts(CUT), snap, man)


class Signals(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = tempfile.mkdtemp()
        make_snapshot(cls.raw)
        snap, man = T1.snapshot_for(ts(CUT), cls.raw)
        cls.daily = T1.load_window(ts(CUT), snap, man)
        from lib import symbols
        cls.ap = symbols.load_assetpairs(os.path.join(snap, "AssetPairs.json"))
        cls.table, cls.regime = T1.signals(cls.daily, ts(CUT), cls.ap)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.raw)

    def test_eligible_and_btc_excluded(self):
        self.assertEqual(int(self.table["eligible"].sum()), 20)
        self.assertNotIn("XBTUSD", self.table.index)

    def test_h012_is_the_21_day_return(self):
        g = self.daily[self.daily["pair"] == "CAAUSD"].set_index("ts")["c"]
        want = g[ts(CUT) - DAY] / g[ts(CUT) - 22 * DAY] - 1
        self.assertAlmostEqual(self.table.loc["CAAUSD", "h012_score"], want, places=12)

    def test_h013_scaled_ranks(self):
        s = self.table["h013_score"].dropna()
        self.assertEqual(len(s), 20)
        self.assertTrue(((s >= -0.5) & (s <= 0.5)).all())
        # recompute one coin by hand
        c = self.daily.pivot(index="ts", columns="pair", values="c")
        c = c[[p for p in c.columns if p != "XBTUSD"]]
        parts = []
        for L in T1.H013_L:
            x = (c.iloc[-1] / c.iloc[-L:].mean())
            parts.append((x.rank() - 1) / (len(x) - 1) - 0.5)
        want = pd.concat(parts, axis=1).mean(1)
        self.assertAlmostEqual(self.table.loc["CDDUSD", "h013_score"], want["CDDUSD"], places=12)
        self.assertEqual(sorted(self.table["h013_rank"].dropna().astype(int)), list(range(1, 21)))

    def test_regime(self):
        g = self.daily[self.daily["pair"] == "XBTUSD"].set_index("ts")["c"]
        self.assertAlmostEqual(self.regime["btc_close"], g[ts(CUT) - DAY])
        self.assertAlmostEqual(self.regime["btc_sma200"], g.iloc[-200:].mean(), places=8)

    def test_no_look_ahead(self):
        """Every bar dated on or after the cutoff multiplied by 10: the signals don't move."""
        raw = tempfile.mkdtemp()
        try:
            make_snapshot(raw, spike_after=CUT)
            snap, man = T1.snapshot_for(ts(CUT), raw)
            t2, r2 = T1.signals(T1.load_window(ts(CUT), snap, man), ts(CUT), self.ap)
            pd.testing.assert_frame_equal(self.table, t2)
            self.assertEqual(self.regime, r2)
        finally:
            shutil.rmtree(raw)

    def test_a_late_spike_inside_the_window_does_move_it(self):
        """The probe can see: a spike on the signal day itself changes the scores."""
        raw = tempfile.mkdtemp()
        try:
            make_snapshot(raw, spike_after="2026-12-06")
            snap, man = T1.snapshot_for(ts(CUT), raw)
            t2, _ = T1.signals(T1.load_window(ts(CUT), snap, man), ts(CUT), self.ap)
            self.assertFalse(np.allclose(self.table["h012_score"], t2["h012_score"]))
        finally:
            shutil.rmtree(raw)


class Decide(unittest.TestCase):
    def table(self, n, held_ineligible=()):
        t = pd.DataFrame({"eligible": True, "h012_score": np.linspace(1, 0, n)}, index=[f"P{i:02d}" for i in range(n)])
        t["h012_rank"] = range(1, n + 1)
        for p in held_ineligible:
            t.loc[p, "eligible"] = False
        return t

    def test_cash_below_15(self):
        d = T1.decide(self.table(14), "h012_score", ["P00"])
        self.assertTrue(d["cash_week"])
        self.assertEqual((d["K"], d["buys"], d["sells"]), (0, [], ["P00"]))

    def test_k_keep_and_buys(self):
        t = self.table(30)                                                    # K = 6; keep band rank <= 12
        d = T1.decide(t, "h012_score", ["P05", "P11", "P12"])                # ranks 6, 12, 13
        self.assertEqual(d["K"], 6)
        self.assertEqual(d["keep"], ["P05", "P11"])
        self.assertEqual(d["sells"], ["P12"])
        self.assertEqual(d["buys"], ["P00", "P01", "P02", "P03"])
        self.assertEqual(len(d["top_quintile"]), 6)

    def test_ineligible_held_coin_sold(self):
        t = self.table(30, held_ineligible=("P01",))
        d = T1.decide(t, "h012_score", ["P01"])
        self.assertEqual(d["sells"], ["P01"])


class Stops(unittest.TestCase):
    def bars(self, lows_from=None, gap_on=None):
        out = []
        t0 = ts("2026-11-10")
        for k in range(40):
            o = 10.0
            b = {"ts": t0 + k * DAY, "o": o, "h": 10.2, "l": 9.8, "c": 10.0}
            if lows_from is not None and k >= lows_from:
                b["l"] = 1.0
            if gap_on is not None and k == gap_on:
                b["o"] = 2.0
            out.append(b)
        return out

    def test_stop_level_and_fill(self):
        bars = self.bars(lows_from=30)
        hard, kk, fill, gap = T1.hard_stop(bars, 27)                          # bought at day 27's open
        self.assertLess(hard, 10.0)
        self.assertEqual((kk, fill, gap), (30, hard, False))

    def test_gap_fills_at_open(self):
        hard, kk, fill, gap = T1.hard_stop(self.bars(gap_on=31), 27)
        self.assertEqual((kk, fill, gap), (31, 2.0, True))

    def test_held_before_drops_stopped_coins(self):
        m1 = ts("2026-12-07")
        b_ok = [{"ts": m1 - 25 * DAY + k * DAY, "o": 10.0, "h": 10.1, "l": 9.9, "c": 10.0} for k in range(40)]
        b_stop = [dict(b) for b in b_ok]
        for b in b_stop:
            if b["ts"] == m1 + 3 * DAY:
                b["l"] = 1.0
        decs = {"H-012": {m1: {"sells": [], "buys": ["AAA", "BBB", "CCC"], "held_before": []}}}
        bars = {"AAA": b_ok, "BBB": b_stop}                                   # CCC: no bar at the open -> missed fill
        held = T1.held_before(m1 + 7 * DAY, decs, bars)
        self.assertEqual(held["H-012"], ["AAA"])


class RunRules(unittest.TestCase):
    def setUp(self):
        self.raw, self.out = tempfile.mkdtemp(), tempfile.mkdtemp()
        make_snapshot(self.raw)

    def tearDown(self):
        shutil.rmtree(self.raw)
        shutil.rmtree(self.out)

    def test_before_first_cutoff_refused(self):
        with self.assertRaises(ValueError):
            T1.run("2026-12-06", out=self.out, raw=self.raw)

    def test_run_writes_once(self):
        d = T1.run(CUT, out=self.out, raw=self.raw)
        with open(os.path.join(d, "run.json")) as fh:
            meta = json.load(fh)
        self.assertEqual(sorted(meta["files"]), ["decisions.json", "regime.json", "signals.csv"])
        with open(os.path.join(d, "decisions.json")) as fh:
            dec = json.load(fh)
        self.assertEqual(dec["books"]["H-012"]["K"], 4)                       # N = 20 -> K = 4
        self.assertEqual(len(dec["books"]["H-013"]["buys"]), 4)
        with self.assertRaises(FileExistsError):
            T1.run(CUT, out=self.out, raw=self.raw)


if __name__ == "__main__":
    unittest.main()
