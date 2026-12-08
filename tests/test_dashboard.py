import json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "dashboard"))
import server
S = server

class D(unittest.TestCase):
    def test_build_btc_moving_averages(self):
        daily = [{"time": 86400 * i, "open": 1, "high": 1 + i, "low": 1, "close": float(i)} for i in range(1, 251)]
        weekly = [(86400 * 7 * i - 86400 * 7 * 230, float(i)) for i in range(0, 260)]
        b = server.build_btc(daily, weekly)
        self.assertEqual(len(b["ma50"]), 201)
        self.assertAlmostEqual(b["ma50"][-1]["value"], sum(range(201, 251)) / 50)
        self.assertEqual(len(b["ma200"]), 51)
        self.assertEqual(b["ath"], 126198.0)          # known Oct 2025 peak is the floor
        self.assertTrue(all(w["time"] >= daily[0]["time"] for w in b["wma200"]))
    def test_alerts(self):
        plan = {"rounds": [{"name": "Round 2", "opens": "2026-12-10", "rule": "after Fed", "done": False, "buys": {}},
                           {"name": "Round 1", "opens": "2026-12-04", "rule": "starter", "done": False, "buys": {}},
                           {"name": "Round 0", "opens": "2026-12-01", "rule": "x", "done": True, "buys": {}}],
                "events": [{"date": "2026-12-09", "text": "Fed"}, {"date": "2026-11-01", "text": "past"}]}
        a = server.build_alerts("2026-12-05", 39000, [{"coin": "UAI"}], plan, [])
        txt = " | ".join(x["text"] for x in a)
        self.assertEqual(a[0]["level"], "danger")                    # delisted holding first
        self.assertIn("BTC is below $45,000", txt)                # the first level in config.example.json
        self.assertIn("Round 1 is open", txt)
        self.assertIn("Round 2 opens 2026-12-10", txt)
        self.assertNotIn("Round 0", txt)
        self.assertNotIn("past", txt)
        self.assertIn("Live-money gate", txt)
    def test_take_profit_rule(self):
        h = server.holding_rules([{"coin": "ZEC", "qty": 1, "price": 100}, {"coin": "XBT", "qty": 1, "price": 100}, {"coin": "ALGO", "qty": 1, "price": 100}],
                                 {"ZEC": 160, "XBT": 200, "ALGO": 90})
        self.assertEqual(h[0]["note"], "Up 50%+: plan rule says sell half.")
        self.assertEqual(h[1]["note"], "")          # BTC is the long-term core, no auto take-profit note
        self.assertEqual(h[2]["pnl_pct"], -10.0)

    def test_parse_yahoo(self):
        j = {"chart": {"result": [{"meta": {"symbol": "IONQ", "shortName": "IonQ, Inc.", "regularMarketPrice": 31.0, "chartPreviousClose": 25.0,
              "fiftyTwoWeekHigh": 73.65, "fiftyTwoWeekLow": 20.28, "regularMarketTime": 1},
              "indicators": {"quote": [{"close": [25.0, None, 30.0, 31.0]}]}}]}}
        q = server.parse_yahoo("IONQ", j)
        self.assertEqual(q["price"], 31.0); self.assertEqual(q["closes"], [25.0, 30.0, 31.0])
        self.assertAlmostEqual(q["change_pct"], round((31 / 30 - 1) * 100, 2))   # vs prior daily close, not month start
    def test_market_open(self):
        import datetime as dt
        utc = dt.timezone.utc
        self.assertTrue(server.market_open(dt.datetime(2026, 12, 7, 15, 0, tzinfo=utc)))    # Mon 10:00 NY (EST)
        self.assertFalse(server.market_open(dt.datetime(2026, 12, 7, 14, 0, tzinfo=utc)))   # Mon 9:00 NY
        self.assertFalse(server.market_open(dt.datetime(2026, 12, 5, 16, 0, tzinfo=utc)))   # Saturday
        self.assertTrue(server.market_open(dt.datetime(2026, 7, 6, 14, 0, tzinfo=utc)))     # Mon 10:00 NY (EDT)
    def test_sizing_alerts(self):
        cfg = {"portfolio": {"pot_usd": 20000, "max_spec_pct": 10, "core": ["XBT", "ETH", "SOL"]}}
        h = [{"coin": "IONQ", "qty": 80, "price": 30, "account": "broker"},              # $2,400 > $2,000
             {"coin": "XBT", "qty": 0.2, "price": 44000},                                # core, no cap
             {"coin": "ZEC", "qty": 1, "price": 800}]
        t = " | ".join(x["text"] for x in server.sizing_alerts(h, cfg))
        self.assertIn("IONQ position $2,400 is over the 10% limit ($2,000)", t)
        self.assertNotIn("BTC", t); self.assertNotIn("ZEC", t)
        big = h + [{"coin": "ETH", "qty": 10, "price": 1300}]
        self.assertIn("more than the $20,000 pot", " ".join(x["text"] for x in server.sizing_alerts(big, cfg)))


class ButtonSecurity(unittest.TestCase):
    """Only the dashboard's own page can press buttons (approve, stop, test order...)."""
    @classmethod
    def setUpClass(cls):
        import http.client, threading
        from http.server import ThreadingHTTPServer
        cls.http = http.client
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), S.H)
        cls.port = cls.srv.server_address[1]
        cls.saved_hosts = S.ALLOWED_HOSTS
        S.ALLOWED_HOSTS = {f"localhost:{cls.port}", f"127.0.0.1:{cls.port}"}
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close(); S.ALLOWED_HOSTS = cls.saved_hosts

    def req(self, method, path, headers=None):
        c = self.http.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body="{}" if method == "POST" else None, headers=headers or {})
        r = c.getresponse(); body = r.read(); c.close()
        return r.status, body

    def test_buttons_without_the_page_token_are_refused(self):
        self.assertEqual(self.req("POST", "/api/live/approve")[0], 403)
        self.assertEqual(self.req("POST", "/api/holdings")[0], 403)

    def test_other_websites_are_refused_even_with_a_token(self):
        h = {"X-Tideline-Token": S.TOKEN, "Origin": "http://evil.example"}
        self.assertEqual(self.req("POST", "/api/live/approve", h)[0], 403)

    def test_the_dashboard_page_itself_is_allowed(self):
        h = {"X-Tideline-Token": S.TOKEN, "Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"}
        self.assertEqual(self.req("POST", "/api/live/no-such-button", h)[0], 404)   # got past the guard

    def test_the_page_carries_its_token(self):
        status, body = self.req("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(S.TOKEN.encode(), body); self.assertNotIn(b"__TIDELINE_TOKEN__", body)

    def test_live_status_can_be_read(self):
        status, body = self.req("GET", "/api/live")
        self.assertEqual(status, 200); self.assertIn("started", json.loads(body))

    def test_auto_mode_needs_the_token_and_the_typed_word(self):
        import tempfile
        from unittest import mock
        import challenge as C
        d = tempfile.mkdtemp(); p = os.path.join(d, "live.json")
        L = S.live.new_live(); L["started_ts"] = 1; C.save(L, p)
        good = {"X-Tideline-Token": S.TOKEN, "Origin": f"http://127.0.0.1:{self.port}", "Content-Type": "application/json"}
        with mock.patch.object(S.live, "LIVE_PATH", p):
            self.assertEqual(self.req("POST", "/api/live/mode")[0], 403)
            c = self.http.HTTPConnection("127.0.0.1", self.port, timeout=10)
            c.request("POST", "/api/live/mode", body=json.dumps({"mode": "auto", "typed": "auto"}), headers=good)
            r = c.getresponse(); r.read(); c.close()
            self.assertEqual(r.status, 400)
            self.assertEqual(C.load(p)["mode"], "approve")
            c = self.http.HTTPConnection("127.0.0.1", self.port, timeout=10)
            c.request("POST", "/api/live/mode", body=json.dumps({"mode": "auto", "typed": "AUTO"}), headers=good)
            r = c.getresponse(); r.read(); c.close()
            self.assertEqual(r.status, 200)
            self.assertEqual(C.load(p)["mode"], "auto")


class Jobs(unittest.TestCase):
    def setUp(self):
        self.saved = dict(S._jobs)
        S._jobs.update(news=0.0, crowd=0.0, scan_day=None, scan_running=False)

    def tearDown(self):
        S._jobs.clear(); S._jobs.update(self.saved)

    def ts(self, h, m):
        import datetime as dt
        return dt.datetime(2026, 12, 6, h, m, tzinfo=dt.timezone.utc).timestamp()

    def test_the_daily_scan_waits_for_the_daily_close(self):
        from unittest import mock
        with mock.patch.object(S.live.A, "load_scan", lambda path=None: {"day": "2026-12-05"}):
            self.assertNotIn("scan", S.jobs_due(self.ts(0, 4)))
            self.assertIn("scan", S.jobs_due(self.ts(0, 6)))
            S._jobs["scan_day"] = "2026-12-06"
            self.assertNotIn("scan", S.jobs_due(self.ts(9, 0)))

    def test_news_every_15_minutes_and_crowd_every_hour(self):
        t = self.ts(12, 0)
        self.assertEqual(sorted(x for x in S.jobs_due(t) if x not in ("scan", "backup")), ["crowd", "news"])
        S._jobs.update(news=t, crowd=t)
        self.assertEqual([x for x in S.jobs_due(t + 600) if x not in ("scan", "backup")], [])
        self.assertEqual([x for x in S.jobs_due(t + 1000) if x not in ("scan", "backup")], ["news"])

    def test_daily_backup_keeps_30_days(self):
        import tempfile, shutil
        from unittest import mock
        d = tempfile.mkdtemp()
        with open(os.path.join(d, "live.json"), "w") as f:
            f.write("{}")
        for i in range(35):
            os.makedirs(os.path.join(d, "backups", f"2026-10-{i + 1:02d}" if i < 31 else f"2026-11-{i - 30:02d}"))
        with mock.patch.object(S, "DATA", d):
            dest = S.backup(now=self.ts(12, 0))
        self.assertTrue(os.path.exists(os.path.join(dest, "live.json")))
        self.assertEqual(len(os.listdir(os.path.join(d, "backups"))), 30)
        shutil.rmtree(d)


class Crowd(unittest.TestCase):
    def test_reads_trending_and_crowded_bets(self):
        import crowd
        trending = {"coins": [{"item": {"id": "starknet", "name": "Starknet", "symbol": "strk", "market_cap_rank": 90,
                                        "data": {"price": 0.064, "price_change_percentage_24h": {"usd": 98.3}}}}]}
        fut = {"tickers": [{"symbol": "PF_XBTUSD", "tag": "perpetual", "markPrice": "43000", "fundingRate": "0.43",
                            "openInterest": "1000", "vol24h": "5000"},
                           {"symbol": "PF_STRKUSD", "tag": "perpetual", "markPrice": "0.064", "fundingRate": "0.0000016",
                            "openInterest": "90000000", "vol24h": "1"},
                           {"symbol": "FI_XBTUSD_261225", "tag": "month", "markPrice": "43100", "openInterest": "5"}]}
        snap = crowd.snapshot(lambda url: trending if "coingecko" in url else fut, now=1796500000)
        self.assertEqual(snap["trending"][0]["sym"], "STRK")
        self.assertEqual(sorted(snap["futures"]), ["BTC", "STRK"])
        self.assertAlmostEqual(snap["futures"]["BTC"]["funding_annual_pct"], 0.43 / 43000 * 24 * 365 * 100, places=2)
        summ = crowd.summary(snap)
        self.assertEqual([x["sym"] for x in summ["crowded_longs"]], ["STRK"])

if __name__ == "__main__":
    unittest.main()
