import tempfile
import unittest
from pathlib import Path

from Option_chain import synthetic_future_cum_intrinsic as ci
from Option_chain import synthetic_future_view as view


def setUpModule():
    """Tests use the default settings, never the values saved in your entry_rules.csv."""
    global _saved_rules, _rules_folder
    _rules_folder = tempfile.TemporaryDirectory()
    _saved_rules = ci.RULES_PATH
    ci.RULES_PATH = Path(_rules_folder.name) / "rules.csv"
    ci.RULES_PATH.write_text("rule,value\n")
    ci.refresh_settings()


def tearDownModule():
    ci.RULES_PATH = _saved_rules
    _rules_folder.cleanup()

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

    def test_median_is_the_middle_of_min_and_max(self):
        entry = {"min": (0.50, "a"), "max": (44.00, "b")}
        self.assertEqual(view.median_status(entry, 30), (22.25, "above median"))
        self.assertEqual(view.median_status(entry, 22.25), (22.25, "at median"))
        self.assertEqual(view.median_status(entry, 8), (22.25, "below median"))
        self.assertEqual(view.median_status(entry, None), (22.25, ""))      # other strikes: no live value
        # a live value outside the saved range moves the middle with it
        self.assertEqual(view.median_status(entry, 50), (25.25, "above median"))
        self.assertEqual(view.median_status(None, 7), (7.0, "at median"))
        self.assertIsNone(view.median_status(None, None))

    def test_range_table_shows_a_median_column(self):
        ranges = {25650.0: {"ce": {"min": (0.5, "09:58:00"), "max": (44.0, "09:36:36")}, "pe": None,
                            "first": "09:23:04", "last": "13:07:15"}}
        page = view._range_html(25650, ranges, 30.0, None)
        self.assertEqual(page.count(">Median<"), 2)
        self.assertIn("22.25", page)
        self.assertIn("above median", page)
        self.assertEqual(page.count("above median") + page.count("below median"), 1)

    def use_rules(self, text):
        self.addCleanup(lambda: (ci.RULES_PATH.write_text("rule,value\n"), ci.refresh_settings()))
        ci.RULES_PATH.write_text("rule,value\n" + text)
        ci.refresh_settings()

    def test_near_min_in_points_and_saved_change(self):
        entry = {"min": (0.5, "a"), "max": (44.0, "b")}
        for now, words in ((0.5, "at minimum"), (5, "near min"), (8, "near min"), (8.5, "near min"),
                           (8.55, "above min"), (40, "near maximum")):
            self.assertEqual(view.range_status(entry, now), words, now)
        small = {"min": (5.0, "a"), "max": (10.0, "b")}                  # whole range inside 8 points
        self.assertEqual(view.range_status(small, 10), "near min")
        self.use_rules("near_min_points,3\n")
        self.assertEqual((view.range_status(entry, 5), view.range_status(entry, 3)), ("above min", "near min"))
        self.assertEqual(view.range_status(small, 10), "near maximum")
        with self.assertRaises(ValueError):
            ci.rules_config.parse("near_min_points,-1")

    def test_zero_turns_near_min_off(self):
        self.use_rules("near_min_points,0\n")
        self.assertEqual(view.range_status({"min": (5.0, "a"), "max": (35.0, "b")}, 5.05), "above min")

    def test_status_words(self):
        self.use_rules("near_min_points,0\n")
        entry = {"min": (5.0, "a"), "max": (35.0, "b")}                  # the top 20% starts at 29
        for now, words in ((5, "at minimum"), (4, "at minimum"), (7.8, "above min"), (28.99, "above min"),
                           (29, "near maximum"), (35, "near maximum"), (40, "near maximum")):
            self.assertEqual(view.range_status(entry, now), words, now)
        self.assertEqual(view.range_status(None, 7), "range just started")
        self.assertEqual(view.range_status({"min": (7.0, "a"), "max": (7.0, "a")}, 7), "range just started")

    def test_saved_percentage_applies_without_restart(self):
        ranges = view.strike_ranges("x", self.path)                     # 25,950: CE 2.5 to 22.0
        self.addCleanup(lambda: (ci.RULES_PATH.write_text("rule,value\n"), ci.refresh_settings()))
        self.assertIn(">near maximum</span>", view._range_html(25950, ranges, 19, 0))     # 85% of the range
        ci.RULES_PATH.write_text("rule,value\nnear_max_pct,90\n")
        self.assertIn(">above min</span>", view._range_html(25950, ranges, 19, 0))
        for bad in ("0", "101"):
            with self.assertRaises(ValueError):
                ci.rules_config.parse(f"near_max_pct,{bad}")

    def test_status_only_on_current_strike(self):
        self.use_rules("near_min_points,0\n")
        ranges = view.strike_ranges("x", self.path)                     # 25,950: CE 2.5 to 22.0
        rows = view._range_html(25950, ranges, 10, 0).split("<tbody>")[1].split("</tr>")
        current = next(r for r in rows if "◀ now" in r)
        other = next(r for r in rows if "<b>25,900</b>" in r)
        self.assertIn(">above min</span>", current)
        self.assertEqual((current.count("<span style=\"display:block"), current.count("<td")), (2, 10))
        self.assertNotIn("display:block", other)
        self.assertIn(">near maximum</span>", view._range_html(25950, ranges, 21, 0))

    def test_card_follows_strike_and_put_future_column_is_gone(self):
        table = view._calc_table(view._calc_rows([{"time": "a", "strike": 25950, "ce": 90, "pe": 100}]))
        self.assertNotIn("Strike − IV", table)
        header_cells = table.split("</thead>")[0].count("<th ")
        self.assertEqual(table.split("<tbody>")[1].count("<td"), 12)
        self.assertEqual(header_cells, 5 + 5 + 4)
        self.assertIn("Now at 25,950", view._range_html(25950, {}, 0, 10))


if __name__ == "__main__":
    unittest.main()
