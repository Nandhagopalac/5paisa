import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from NiceGUI_app import engine as eng



def demo_engine():
    """An engine on the made-up demo prices (what --feed demo starts), without starting its threads."""
    from NiceGUI_app.demo import FakeClient
    engine = eng.Engine(feed="demo", record=False)
    engine.contracts = eng.sf.load_contracts()
    engine.client = FakeClient(engine.contracts)
    engine.expiries = eng.sf.upcoming_expiries(engine.contracts)
    engine.expiry = engine.expiries[0]
    return engine


class EngineTests(unittest.TestCase):
    def test_weights_are_read_from_the_dashboard_source(self):
        weights = eng.load_weights()
        self.assertGreater(weights.get("RELIANCE", 0), 5)

    def test_other_recorder_detection(self):
        folder = Path(tempfile.mkdtemp())
        log = folder / "log.csv"
        with mock.patch.object(eng.ci, "log_path", return_value=log):
            self.assertFalse(eng.other_recorder_running("d"))          # no file
            log.write_text("x")
            self.assertTrue(eng.other_recorder_running("d"))           # written just now
            os.utime(log, (time.time() - 60, time.time() - 60))
            self.assertFalse(eng.other_recorder_running("d"))          # old

    def test_demo_feed_fills_the_snapshot(self):
        engine = demo_engine()
        with mock.patch.object(eng.Engine, "_signals", return_value={"summary": {}, "rows": [], "last": ("-", "-")}):
            engine._cycle()
        snap = engine.snapshot()
        self.assertEqual(snap["rows"][0]["mode"], "ATM")
        self.assertEqual(snap["version"], 1)
        self.assertIn("ce_iv", snap["rows"][0])
        self.assertTrue(snap["stocks"])


if __name__ == "__main__":
    unittest.main()


class DecisionTests(unittest.TestCase):
    def test_all_top_stocks_positive_points_to_ce_with_checks(self):
        from datetime import datetime
        engine = eng.Engine(feed="demo", record=False)
        stocks = [{"sym": s, "wt": w, "ltp": 100.0, "pct": p, "imp": w * p / 100}
                  for s, w, p in (("A", 9, 1.0), ("B", 6, 0.5), ("C", 5, 0.2), ("D", 4, -0.1), ("E", 3, 0.3))]
        settings = eng.rules_config.Settings(use_median=False, top_stocks=3, breadth_up_min=2)
        with mock.patch.object(eng.Engine, "_rule_settings", return_value=settings):
            d = engine._decision(datetime(2026, 12, 9, 10, 0, tzinfo=eng.sf.INDIA_TIME), stocks, {"latest": []})
        self.assertEqual(d["side"], "CE")
        self.assertTrue(d["ready"])
        self.assertTrue(all(ok for _, ok, _ in d["checks"]["CE"]))
        self.assertFalse(all(ok for _, ok, _ in d["checks"]["PE"]))

    def test_mixed_top_stocks_wait(self):
        from datetime import datetime
        engine = eng.Engine(feed="demo", record=False)
        stocks = [{"sym": s, "wt": 5, "ltp": 1.0, "pct": p, "imp": p} for s, p in (("A", 1), ("B", -1), ("C", 1))]
        with mock.patch.object(eng.Engine, "_rule_settings", return_value=eng.rules_config.Settings()):
            d = engine._decision(datetime(2026, 12, 9, 10, 0, tzinfo=eng.sf.INDIA_TIME), stocks, {})
        self.assertIsNone(d["side"])
        self.assertFalse(d["ready"])


class CloseFeedTests(unittest.TestCase):
    def test_stop_unsubscribes_and_closes_the_websocket(self):
        sent, closed = [], []

        class Ws:
            def send(self, text):
                sent.append(text)

            def close(self):
                closed.append(1)

        class Client:
            ws = Ws()

            def Request_Feed(self, method, operation, items):
                return {"Operation": operation, "MarketFeedData": items}

        engine = eng.Engine(feed="websocket", record=False)
        engine.client = Client()
        engine.stocks = [(1, "A"), (2, "B")]
        engine.stop()
        self.assertEqual(closed, [1])
        self.assertIn('"u"', sent[0])
        self.assertIn('"ScripCode": 1', sent[0])


class StrikeTrackingTests(unittest.TestCase):
    def calc(self, strike, ce):
        return {"strike": float(strike), "ce_intrinsic": ce, "pe_intrinsic": 0.0}

    def test_a_move_is_recorded_only_after_the_new_strike_holds(self):
        from datetime import datetime
        engine = eng.Engine(feed="demo", record=False)
        now = datetime(2026, 12, 10, 12, 0, 0)
        with mock.patch.object(eng.time, "monotonic") as clock:
            clock.return_value = 0.0
            history = engine._track_strike(self.calc(25900, 70.0), now, "d")
            self.assertEqual(history["stints"], [])
            clock.return_value = 5.0          # flicker to 25,850 and back: no move
            engine._track_strike(self.calc(25850, 30.0), now, "d")
            clock.return_value = 6.0
            engine._track_strike(self.calc(25900, 72.0), now, "d")
            self.assertEqual(engine._track_strike(self.calc(25900, 72.0), now, "d")["stints"], [])
            clock.return_value = 20.0         # now it really moves and holds
            engine._track_strike(self.calc(25850, 31.0), now, "d")
            clock.return_value = 31.0
            history = engine._track_strike(self.calc(25850, 33.0), now, "d")
        done = history["stints"][0]
        self.assertEqual((done["strike"], done["to"]), (25900.0, 25850.0))
        self.assertEqual((done["ce_in"], done["ce_out"]), (70.0, 72.0))     # entered at 70, last seen at 72
        self.assertEqual(history["current"]["strike"], 25850.0)
        self.assertEqual(history["current"]["ce_in"], 31.0)                 # the value when the new strike first appeared


class ScripLimitTests(unittest.TestCase):
    def setUp(self):
        from Option_chain import live_prices
        self.live = live_prices
        live_prices.new_connection()
        live_prices._ticks.clear()
        self.addCleanup(live_prices._ticks.clear)
        self.addCleanup(live_prices.new_connection)

    def ws(self):
        closed = []
        return type("W", (), {"close": lambda self: closed.append(1)})(), closed

    def test_limit_with_no_ticks_closes_and_retries_with_the_index_only(self):
        engine = demo_engine()
        ws, closed = self.ws()
        engine._on_message(ws, "Scrip Limit Exceeded.")
        self.assertTrue(engine._limit_hit)
        self.assertTrue(engine._ws_minimal)
        self.assertIn("scrip limit", engine.ws_status)
        self.assertEqual(closed, [1])

    def test_limit_while_ticks_flow_keeps_the_connection_and_stops_asking_for_more(self):
        engine = demo_engine()
        ws, closed = self.ws()
        self.live.store_message('[{"ExchType":"C","Token":999920000,"LastRate":25800.0}]')
        engine._on_message(ws, "Scrip Limit Exceeded.")
        self.assertEqual(closed, [])
        self.assertFalse(engine._limit_hit)
        self.assertTrue(self.live.is_full())
        self.assertTrue(engine.ws_status.startswith("connected"))
        self.assertEqual(self.live.subscribe(object(), [{"Exch": "N", "ExchType": "D", "ScripCode": 1}]), 0)

    def test_ticks_and_other_text_are_ignored(self):
        engine = demo_engine()
        ws, closed = self.ws()
        engine._on_message(ws, '[{"ExchType":"C","Token":1,"LastRate":5}]')
        engine._on_message(ws, "hello")
        self.assertFalse(engine._limit_hit)
        self.assertEqual(closed, [])


class StrikeReplayTests(unittest.TestCase):
    def test_history_is_rebuilt_from_the_saved_log_after_a_restart(self):
        import tempfile
        engine = demo_engine()
        rows = [("10:00:00", 25900, 50), ("10:00:20", 25900, 60), ("10:00:30", 25850, 40), ("10:00:50", 25850, 45),
                ("10:01:00", 25800, 20), ("10:01:20", 25800, 22)]
        with tempfile.TemporaryDirectory() as folder:
            path = eng.Path(folder) / "log.csv"
            path.write_text("time,spot,strike,ce,pe,ce_intrinsic,pe_intrinsic\n" +
                            "".join(f"{t},0,{k},0,0,{c},0\n" for t, k, c in rows))
            with mock.patch.object(eng.ci, "log_path", return_value=path):
                history = engine._track_strike({"strike": 25800, "ce_intrinsic": 23, "pe_intrinsic": 0},
                                               eng.datetime(2026, 12, 10, 10, 1, 30), "2026-12-10")
        self.assertEqual([s["strike"] for s in history["stints"]], [25850.0, 25900.0])
        self.assertEqual(history["current"]["strike"], 25800.0)
        self.assertEqual(history["stints"][1]["t_in"], "10:00:00")
        self.assertEqual(history["stints"][1]["t_out"], "10:00:30")
        self.assertEqual((history["stints"][1]["ce_min"], history["stints"][1]["ce_max"]), (50.0, 60.0))   # its own low / high
        self.assertEqual((history["current"]["ce_min"], history["current"]["ce_max"]), (20.0, 23.0))


class SavedStocksTests(unittest.TestCase):
    def test_last_saved_prices_are_used_when_nothing_live_is_available(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            with mock.patch.object(eng.ci, "STATE_DIR", eng.Path(folder)):
                engine = demo_engine()
                code, symbol = engine.stocks[0]
                engine._stocks_cache_path().write_text(
                    '{"saved_at": "10-Dec 15:30", "quotes": {"%d": {"LastRate": 100.0, "PClose": 99.0}}}' % code)
                engine._saved_stocks = engine._load_saved_stocks()
                engine.client = type("C", (), {"fetch_market_feed_scrip": lambda self, r: {"Data": []}})()
                engine.feed = "websocket"
                rows = engine._stock_rows()
        self.assertEqual(rows[0]["ltp"], 100.0)
        self.assertEqual(engine.stocks_asof, "10-Dec 15:30")


class ShareWithTraderTests(unittest.TestCase):
    rows = [{"sym": "A", "wt": 10.0, "ltp": 1, "pct": 1.0, "imp": 0.1}, {"sym": "B", "wt": 5.0, "ltp": 1, "pct": -1.0, "imp": -0.05}]

    def share(self, feed="websocket", asof="", open_now=True):
        import tempfile, json
        from Rulebased_trading import snapshot
        engine = demo_engine()
        engine.feed, engine.stocks_asof = feed, asof
        with tempfile.TemporaryDirectory() as folder:
            path = eng.Path(folder) / "live_rules.json"
            real = snapshot.write_snapshot
            with mock.patch.object(snapshot, "write_snapshot", lambda payload, p=path: real(payload, p)), \
                    mock.patch.object(eng.Engine, "_market", return_value=(open_now, "")):
                engine._share_with_trader(eng.datetime(2026, 12, 11, 10, 0), self.rows, 25800.0)
            return json.loads(path.read_text()) if path.exists() else None

    def test_live_prices_are_written_in_the_streamlit_format(self):
        data = self.share()
        self.assertEqual((data["gainers"], data["losers"], data["spot"]), (1, 1, 25800.0))
        self.assertEqual(data["top5"][0]["sym"], "A")
        self.assertTrue(data["market_open"])

    def test_nothing_is_written_for_demo_saved_or_closed_market(self):
        self.assertIsNone(self.share(feed="demo"))
        self.assertIsNone(self.share(asof="10-Dec 15:30"))
        self.assertIsNone(self.share(open_now=False))


class StockTimeTests(unittest.TestCase):
    def test_the_time_the_newest_stock_price_was_traded_is_reported(self):
        engine = demo_engine()
        ticks = {code: {"LastRate": 10.0, "PClose": 9.0, "TickDt": f"/Date({1765000000000 + i * 60000})/"}
                 for i, (code, _s) in enumerate(engine.stocks)}
        engine._tick = ticks.get
        engine._stock_rows()
        self.assertRegex(engine.stocks_time, r"^\d\d-[A-Z][a-z]{2} \d\d:\d\d$")
        engine._tick = lambda code: None
        engine._stock_rows()
        self.assertEqual(engine.stocks_time, "")


class ClosedMarketPricesTests(unittest.TestCase):
    def test_closed_market_uses_the_candle_closes_not_the_quote(self):
        engine = demo_engine()
        code, _symbol = engine.stocks[0]
        engine.feed = "websocket"
        engine._closes = {"saved_at": "close 11-Dec", "quotes": {code: {"LastRate": 867.65, "PClose": 854.0}}}
        engine._rest_stocks = {code: {"LastRate": 851.45, "PClose": 854.0}}
        with mock.patch.object(eng.ci, "in_market_hours", return_value=False):
            tick = engine._tick(code)
        self.assertEqual(tick["LastRate"], 867.65)
        self.assertEqual(engine.stocks_asof, "close 11-Dec")
