import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from Option_chain import synthetic_future_cum_intrinsic as ci
from Option_chain.synthetic_future import INDIA_TIME


def at(h, m, s, day=27):
    return datetime(2026, 11, day, h, m, s, tzinfo=INDIA_TIME)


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


class CumTests(unittest.TestCase):
    def setUp(self):
        ci._state.clear()
        self.tmp = tempfile.TemporaryDirectory()
        ci.STATE_DIR = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_adds_each_second_on_top(self):
        ci.add_second(at(9, 15, 0), 23, 0)
        state = ci.add_second(at(9, 15, 1), 2, 0)
        self.assertEqual(state["ce"], 25)
        self.assertEqual(state["count"], 2)

    def test_same_second_counted_once(self):
        ci.add_second(at(9, 15, 0), 23, 0)
        state = ci.add_second(at(9, 15, 0), 23, 0)
        self.assertEqual(state["ce"], 23)

    def test_outside_market_hours_not_added(self):
        self.assertEqual(ci.add_second(at(16, 0, 0), 5, 5)["count"], 0)

    def test_new_day_resets_and_restart_resumes(self):
        ci.add_second(at(9, 15, 0), 10, 4)
        ci._state.clear()                       # simulate restart: file is read back
        self.assertEqual(ci.add_second(at(9, 15, 1), 1, 1)["ce"], 11)
        self.assertEqual(ci.add_second(at(9, 15, 1, day=30), 3, 0)["ce"], 3)


if __name__ == "__main__":
    unittest.main()


class SignalTests(unittest.TestCase):
    def setUp(self):
        ci._state.clear()
        self.tmp = tempfile.TemporaryDirectory()
        ci.STATE_DIR = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_signal_rule(self):
        window = [5.0] * 9 + [10.0]
        self.assertEqual(ci.signal(window, 11), "BUY")
        self.assertEqual(ci.signal(window, 10), "NO BUY")       # equal to the highest: no buy
        self.assertEqual(ci.signal(window[:9], 99), "NO BUY")  # window not full yet
        self.assertEqual(ci.signal(window, None), "NO BUY")

    def test_needs_to_beat_all_last_20_not_just_the_last(self):
        values = [10] * 10 + [3, 8]   # 8 beats the previous entry (3) but not the 10s
        for i, v in enumerate(values):
            s = ci.add_second(at(9, 15, i), v, 0)
        self.assertEqual(s["sig_ce"], "NO BUY")
        s = ci.add_second(at(9, 16, 0), 11, 0)
        self.assertEqual(s["sig_ce"], "BUY")

    def test_window_restored_after_restart(self):
        for i in range(11):
            ci.add_second(at(9, 15, i), 5, 0, extra={})
        ci._state.clear()
        s = ci.add_second(at(9, 16, 0), 6, 0, extra={})
        self.assertEqual(s["sig_ce"], "BUY")


class ZeroSkipTests(unittest.TestCase):
    def setUp(self):
        ci._state.clear()
        self.tmp = tempfile.TemporaryDirectory()
        ci.STATE_DIR = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_zeros_never_signal_and_are_skipped(self):
        self.assertEqual(ci.signal([1.0] * 10, 0), "NO BUY")
        n = 0
        for v in [1, 2, 2, 2, 2, 2, 2, 2, 2, 2]:   # 10 non-zero entries fill the window
            ci.add_second(at(9, 15, n), v, 0)
            n += 1
        for _ in range(15):                          # a long run of zeros changes nothing
            s = ci.add_second(at(9, 15, n), 0, 0)
            n += 1
            self.assertEqual(s["sig_ce"], "NO BUY")
        self.assertEqual(len(s["win_ce"]), 10)
        s = ci.add_second(at(9, 15, n), 3, 0)
        self.assertEqual(s["sig_ce"], "BUY")


class ReferenceRowsTests(unittest.TestCase):
    def setUp(self):
        ci._state.clear()
        self.tmp = tempfile.TemporaryDirectory()
        ci.STATE_DIR = Path(self.tmp.name)
        self.saved = ci.REFERENCE_ROWS

    def tearDown(self):
        ci.REFERENCE_ROWS = self.saved
        self.tmp.cleanup()

    def test_buy_only_skips_no_buy_and_keeps_the_previous_buy(self):
        ci.REFERENCE_ROWS = "BUY"
        window = ci.build_window([1.0] * 10 + [4.10])
        self.assertEqual(ci.next_window(window, 4.10), window)     # repeated 4.10 is skipped
        self.assertEqual(ci.next_window(window, 3.55), window)
        for _ in range(30):                                        # lower values never push the BUY out
            window = ci.next_window(window, 3.0)
        self.assertEqual(ci.signal(window, 4.10), "NO BUY")
        self.assertEqual(ci.signal(window, 4.15), "BUY")

    def test_all_keeps_the_old_rule(self):
        ci.REFERENCE_ROWS = "ALL"
        window = ci.build_window([1.0] * 10 + [4.10] + [3.0] * 10)
        self.assertEqual(ci.signal(window, 3.5), "BUY")

    def test_restart_rebuilds_an_old_buy_from_the_log(self):
        ci.REFERENCE_ROWS = "BUY"
        for i, value in enumerate([1] * 10 + [9] + [2] * 700):
            ci.add_second(at(9, 15 + i // 60, i % 60), value, 0, extra={})
        ci._state.clear()
        self.assertEqual(ci.add_second(at(10, 0, 0), 5, 0, extra={})["sig_ce"], "NO BUY")


class LiveSettingsTests(unittest.TestCase):
    def setUp(self):
        ci._state.clear()
        self.tmp = tempfile.TemporaryDirectory()
        ci.STATE_DIR = Path(self.tmp.name)
        self.saved = ci.RULES_PATH
        ci.RULES_PATH = Path(self.tmp.name) / "rules.csv"

    def tearDown(self):
        ci.RULES_PATH.write_text("rule,value\n")        # back to the defaults for other tests
        ci.refresh_settings()
        ci.RULES_PATH = self.saved
        self.tmp.cleanup()

    def test_saved_change_applies_without_restart(self):
        ci.RULES_PATH.write_text("rule,value\n")
        for i, value in enumerate([1] * 10 + [9] + [2] * 5):
            ci.add_second(at(9, 15, i), value, 0, extra={})
        self.assertEqual(ci.add_second(at(9, 15, 20), 5, 0, extra={})["sig_ce"], "NO BUY")
        ci.RULES_PATH.write_text("rule,value\nsignal_lookback,3\nsignal_buy_only,no\nsignal_show_no_buy,yes\n")
        state = ci.add_second(at(9, 15, 21), 6, 0, extra={})   # last 3 values are now 2, 2, 5
        self.assertEqual((state["sig_ce"], ci.LOOKBACK, ci.SHOW_NO_BUY), ("BUY", 3, True))
        self.assertEqual(state["win_ce"], [2, 5, 6])

    def test_bad_file_keeps_last_good_values(self):
        ci.RULES_PATH.write_text("rule,value\nsignal_lookback,5\n")
        ci.refresh_settings()
        ci.RULES_PATH.write_text("rule,value\nsignal_lookback,zero\n")
        ci.refresh_settings()
        self.assertEqual(ci.LOOKBACK, 5)


class StrikeTrendTests(unittest.TestCase):
    def setUp(self):
        ci._state.clear()
        self.tmp = tempfile.TemporaryDirectory()
        ci.STATE_DIR = Path(self.tmp.name)
        self.second = 0

    def tearDown(self):
        self.tmp.cleanup()

    def tick(self, strike, ce=0, pe=0):
        self.second += 1
        return ci.add_second(at(9, 15 + self.second // 60, self.second % 60), ce, pe, extra={"strike": strike})

    def test_ce_needs_rising_and_pe_needs_falling_strike(self):
        for _ in range(10):
            self.tick(25900, 1, 1)                                   # warm-up, no strike step yet
        self.assertEqual(self.tick(25900, 2, 2)["sig_ce"], "BUY")    # both allowed before the first step
        s = self.tick(25850, 8, 8)                                   # stepped down
        self.assertEqual((s["sig_ce"], s["sig_pe"]), ("NO BUY", "BUY"))
        self.assertEqual(self.tick(25850, 9, 0)["sig_ce"], "NO BUY")  # flat after a fall: still blocked
        self.assertEqual(max(self.tick(25850)["win_ce"]), 2)          # blocked values are not kept as BUY
        s = self.tick(25900, 3, 20)                                  # stepped up
        self.assertEqual((s["sig_ce"], s["sig_pe"]), ("BUY", "NO BUY"))
        self.assertEqual(self.tick(25900, 4, 0)["sig_ce"], "BUY")     # flat after a rise

    def test_direction_is_restored_after_restart(self):
        for _ in range(10):
            self.tick(25900, 1, 1)
        self.tick(25850)
        ci._state.clear()
        self.assertEqual(self.tick(25850, 50, 0)["sig_ce"], "NO BUY")
