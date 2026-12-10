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
