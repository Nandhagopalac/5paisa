import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from Option_chain import synthetic_future_cum_intrinsic as ci
from Option_chain import synthetic_future_signal_history as sh
from Option_chain.synthetic_future import INDIA_TIME


def at(s):
    return datetime(2026, 11, 27, 9, 15, s, tzinfo=INDIA_TIME)


def setUpModule():
    """Tests use the default signal settings, never the values saved in your entry_rules.csv."""
    global _saved_rules, _rules_folder
    _rules_folder = tempfile.TemporaryDirectory()
    _saved_rules = ci.RULES_PATH
    ci.RULES_PATH = Path(_rules_folder.name) / "rules.csv"
    ci.RULES_PATH.write_text("rule,value\n")
    ci.refresh_settings()


def tearDownModule():
    ci.RULES_PATH = _saved_rules
    _rules_folder.cleanup()


class SignalHistoryTests(unittest.TestCase):
    def setUp(self):
        ci._state.clear()
        self.tmp = tempfile.TemporaryDirectory()
        ci.STATE_DIR = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_log_and_counts(self):
        extra = {"spot": 25700.5, "strike": 25700, "ce": 150, "pe": 160}
        values = [(1, 1)] * 10 + [(5, 0), (3, 3), (9, 4)]
        for sec, (ce, pe) in enumerate(values):
            ci.add_second(datetime(2026, 11, 27, 9, 15, sec, tzinfo=INDIA_TIME), ce, pe, extra=extra)
        frame = sh.load_log("2026-11-27")
        self.assertEqual(len(frame), 13)
        summary = sh.summarize(frame)
        self.assertEqual((summary["ce_buys"], summary["pe_buys"], summary["both"]), (2, 2, 1))
        self.assertEqual(float(frame["cum_ce"].iloc[-1]), 27.0)
        self.assertEqual(sh.available_days(), ["2026-11-27"])
        self.assertIn("BUY", sh._table(frame))

    def test_no_buy_rows_are_hidden_but_logged(self):
        for sec, (ce, pe) in enumerate([(1, 1)] * 10 + [(5, 0), (3, 0)]):
            ci.add_second(at(sec), ce, pe, extra={})
        frame = sh.load_log("2026-11-27")
        self.assertEqual((len(frame), len(sh.shown_rows(frame))), (12, 1))
        self.assertNotIn("NO BUY", sh._table(sh.shown_rows(frame)))

    def test_rows_saved_under_the_old_rule_are_recalculated(self):
        # PE values from the 30-Nov screenshot, saved as BUY on every row; zeros in between are skipped
        values = [1.0] * 10 + [4.0, 5.2, 6.2, 0, 3.0, 3.5, 3.4, 4.5, 5.95] + [0] * 15 + [7.05, 7.5, 8.0, 8.05, 1.35]
        saved = sh.pd.DataFrame({"time": "11:56:00", "ce_intrinsic": 0.0, "pe_intrinsic": values,
                                 "ce_signal": "BUY", "pe_signal": "BUY"})
        shown = sh.shown_rows(sh.apply_rule(saved))
        self.assertEqual(list(shown["pe_intrinsic"]), [4.0, 5.2, 6.2, 7.05, 7.5, 8.0, 8.05])
        self.assertEqual(set(shown["ce_signal"]), {"NO BUY"})
        self.assertEqual(set(saved["pe_signal"]), {"BUY"})          # the recorded data is not modified
        self.assertTrue(sh.apply_rule(sh.load_log("2026-01-01")).empty)

    def test_table_follows_strike_direction(self):
        saved = sh.pd.DataFrame({"time": "10:00:00", "strike": [25900] * 10 + [25850, 25850, 25900],
                                 "ce_intrinsic": [1.0] * 10 + [5, 6, 7], "pe_intrinsic": 0.0,
                                 "ce_signal": "BUY", "pe_signal": "NO BUY"})
        self.assertEqual(list(sh.shown_rows(sh.apply_rule(saved))["ce_intrinsic"]), [7])

    def test_empty(self):
        self.assertEqual(sh.summarize(sh.load_log("2026-01-01"))["seconds"], 0)


if __name__ == "__main__":
    unittest.main()
