import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from NiceGUI_app import engine as eng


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
        engine = eng.Engine(feed="demo", record=False)
        engine.expiry = engine.expiries and engine.expiries[0]
        from datetime import date
        engine.expiry = date.today()
        with mock.patch.object(eng.Engine, "_signals", return_value={"summary": {}, "rows": [], "last": ("-", "-")}):
            engine._cycle()
        snap = engine.snapshot()
        self.assertEqual(snap["rows"][0]["mode"], "ATM")
        self.assertEqual(snap["version"], 1)
        self.assertIn("ce_iv", snap["rows"][0])
        self.assertTrue(snap["stocks"])


if __name__ == "__main__":
    unittest.main()
