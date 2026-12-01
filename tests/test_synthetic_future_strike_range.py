import tempfile
import unittest
from pathlib import Path

from Option_chain import synthetic_future_view as view

LOG = """time,spot,strike,ce,pe,ce_intrinsic,pe_intrinsic,ce_signal,pe_signal,cum_ce,cum_pe
10:00:00,1,25950,1,1,13.6,0.0,NO BUY,NO BUY,0,0
10:00:01,1,25900,1,1,90.0,0.0,NO BUY,NO BUY,0,0
10:00:02,1,25950,1,1,0.0,7.5,NO BUY,NO BUY,0,0
10:00:03,1,25950.0,1,1,22.0,0.0,NO BUY,NO BUY,0,0
10:00:04,1,25950,1,1,22.0,0.0,NO BUY,NO BUY,0,0
10:00:05,1,25950,1,1,2.5,0.0,NO BUY,NO BUY,0,0
10:00:06,1,259
"""


class StrikeRangeTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "log.csv"
        self.path.write_text(LOG)

    def test_every_strike_zeros_left_out(self):
        found = view.strike_ranges("x", self.path)
        self.assertEqual(sorted(found), [25900.0, 25950.0])            # the half-written last line is ignored
        self.assertEqual(found[25950]["ce"], {"min": (2.5, "10:00:05"), "max": (22.0, "10:00:03")})
        self.assertEqual(found[25950]["pe"], {"min": (7.5, "10:00:02"), "max": (7.5, "10:00:02")})
        self.assertEqual((found[25950]["first"], found[25950]["last"]), ("10:00:00", "10:00:05"))
        self.assertEqual(found[25900]["pe"], None)

    def test_no_log_yet(self):
        self.assertEqual(view.strike_ranges("x", self.path.with_name("none.csv")), {})

    def test_table_lists_all_strikes_highest_first_and_marks_current(self):
        text = view._range_html(25900, view.strike_ranges("x", self.path), 90, 0)
        self.assertLess(text.index("<b>25,950</b>"), text.index("<b>25,900</b>"))
        self.assertIn('<b>25,900</b> <span style="font-size:10px;color:#b45309">◀ now', text)
        self.assertEqual(text.count("◀ now"), 1)
        self.assertIn("<b>26,000</b>", view._range_html(26000, {}, 0, 0))    # current strike with no log yet

    def test_now_above_min_only_on_current_strike(self):
        ranges = view.strike_ranges("x", self.path)                     # 25,950: CE min 2.5, PE min 7.5
        rows = view._range_html(25950, ranges, 32.9, 0).split("<tbody>")[1].split("</tr>")
        current = next(r for r in rows if "◀ now" in r)
        other = next(r for r in rows if "<b>25,900</b>" in r)
        self.assertIn("+30.40", current)
        self.assertEqual(current.count("<td"), 8)
        self.assertNotIn("+", other)
        self.assertNotIn("at MIN", other)
        for now in (2.5, 1.0):                                            # equal to, or below, the saved MIN
            self.assertIn("at MIN", view._range_html(25950, ranges, now, 0))
        self.assertIn("at MIN", view._range_html(26000, {}, 0, 5))       # first reading at a new strike
        self.assertIn("+1.50", view._range_html(25950, ranges, 0, 9))    # PE side

    def test_card_follows_strike_and_put_future_column_is_gone(self):
        table = view._calc_table(view._calc_rows([{"time": "a", "strike": 25950, "ce": 90, "pe": 100}]))
        self.assertNotIn("Strike − IV", table)
        header_cells = table.split("</thead>")[0].count("<th ")
        self.assertEqual(table.split("<tbody>")[1].count("<td"), 12)
        self.assertEqual(header_cells, 5 + 5 + 4)
        self.assertIn("Now at 25,950", view._range_html(25950, {}, 0, 10))


if __name__ == "__main__":
    unittest.main()
