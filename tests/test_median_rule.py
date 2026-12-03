import tempfile
import unittest
from pathlib import Path

from Option_chain import intrinsic_ranges as ir
from Rulebased_trading import config, rules
from Rulebased_trading.trader import SIGNAL_COLUMNS, SIGNAL_LOG
from Rulebased_trading import trader

HEADER = ",".join(SIGNAL_COLUMNS)
# time, spot, strike, ce, pe, ce_intrinsic, pe_intrinsic, ce_signal, pe_signal, cum_ce, cum_pe
LINES = [
    "09:15:00,25650,25650,10,0,40.0,0,BUY,NO BUY,1,0",
    "09:15:01,25650,25650,10,0,10.0,0,NO BUY,NO BUY,1,0",
    "09:15:02,25650,25650,10,0,30.0,0,BUY,NO BUY,1,0",     # CE: min 10, max 40, median 25
    "09:15:03,25700,25700,10,0,5.0,3.0,NO BUY,NO BUY,1,0",
]


def row(strike, ce=0.0, pe=0.0, second=3):
    return {"time": f"09:15:{second:02d}", "spot": "25650", "strike": str(strike), "ce_intrinsic": str(ce),
            "pe_intrinsic": str(pe), "ce_signal": "BUY", "pe_signal": "BUY"}


class MedianRuleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "log.csv"
        self.path.write_text(HEADER + "\n" + "\n".join(LINES) + "\n", encoding="utf-8")

    def test_median_check_above_below_and_zero(self):
        ranges = ir.strike_ranges(self.path)
        above = rules.median_check("CE", [row(25650, ce=30.0)], ranges)
        self.assertTrue(above.ok, above.detail)
        self.assertIn("median 25.00", above.detail)
        self.assertFalse(rules.median_check("CE", [row(25650, ce=20.0)], ranges).ok)        # below
        self.assertFalse(rules.median_check("CE", [row(25650, ce=25.0)], ranges).ok)        # exactly at: not above
        self.assertFalse(rules.median_check("PE", [row(25650, ce=30.0, pe=0.0)], ranges).ok)  # zero leg
        self.assertFalse(rules.median_check("CE", [row(25650, ce=30.0)], None).ok)          # no data
        self.assertFalse(rules.median_check("CE", [], ranges).ok)
        self.assertFalse(rules.median_check("CE", [{"strike": "x"}], ranges).ok)

    def test_a_new_high_counts_as_above(self):
        ranges = ir.strike_ranges(self.path)
        self.assertTrue(rules.median_check("CE", [row(25650, ce=50.0)], ranges).ok)         # beyond the old MAX

    def test_first_reading_of_a_strike_is_not_above(self):
        ranges = {}                                                                         # nothing recorded yet
        self.assertFalse(rules.median_check("CE", [row(25800, ce=12.0)], ranges).ok)         # MIN = MAX = now

    def test_incremental_reader_matches_the_full_read(self):
        keeper = ir.DayRanges(self.path)
        self.assertEqual(keeper.update(), ir.strike_ranges(self.path))
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write("09:15:04,25650,25650,10,0,60.0,0,BUY,NO BUY,1,0\n09:15:05,25650,25650,10,0,2")  # half a line
        self.assertEqual(keeper.update()[25650.0]["ce"]["max"], (60.0, "09:15:04"))
        with open(self.path, "a", encoding="utf-8") as handle:
            handle.write("0.0,0,NO BUY,NO BUY,1,0\n")                                        # the line is finished
        self.assertEqual(keeper.update(), ir.strike_ranges(self.path))
        self.path.write_text(HEADER + "\n" + LINES[0] + "\n", encoding="utf-8")             # file replaced
        self.assertEqual(keeper.update(), ir.strike_ranges(self.path))
        self.assertEqual(ir.DayRanges(self.path.with_name("missing.csv")).update(), {})

    def test_rule_is_off_by_default_and_switches_with_the_setting(self):
        rows_ = [dict(row(25650, ce=20.0, second=s)) for s in range(3)]
        ranges = ir.strike_ranges(self.path)
        off = rules.evaluate("CE", rows_, None, 33303, config.Settings(use_top_stocks=False, use_impact=False,
                                                                       use_breadth=False), ranges)
        self.assertFalse(any("median" in c.name for c in off))
        on = rules.evaluate("CE", rows_, None, 33303, config.Settings(use_median=True, use_top_stocks=False,
                                                                      use_impact=False, use_breadth=False), ranges)
        median = [c for c in on if "median" in c.name]
        self.assertEqual(len(median), 1)
        self.assertFalse(median[0].ok)                                                      # 20 is below 25

    def test_pe_is_not_judged_by_the_median(self):
        rows_ = [dict(row(25650, ce=20.0, pe=20.0, second=s)) for s in range(3)]
        ranges = ir.strike_ranges(self.path)
        cfg = config.Settings(use_median=True, use_top_stocks=False, use_impact=False, use_breadth=False)
        pe = rules.evaluate("PE", rows_, None, 33303, cfg, ranges)
        self.assertTrue(all(c.ok for c in pe))
        self.assertFalse(all(c.ok for c in rules.evaluate("CE", rows_, None, 33303, cfg, ranges)))

    def test_setting_is_read_from_the_rules_file(self):
        self.assertFalse(config.parse("").use_median)
        self.assertTrue(config.parse("use_median,yes,x\n").use_median)

    def test_trader_helper_follows_the_day(self):
        folder = self.path.parent
        (folder / SIGNAL_LOG.format(day="2026-12-03")).write_text(HEADER + "\n" + LINES[0] + "\n", encoding="utf-8")
        found = trader.day_ranges("2026-12-03", folder)
        self.assertEqual(found[25650.0]["ce"]["max"][0], 40.0)
        self.assertEqual(trader.day_ranges("2026-12-04", folder), {})                       # a new day starts empty


if __name__ == "__main__":
    unittest.main()
