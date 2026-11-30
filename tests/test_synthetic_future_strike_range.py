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

    def test_only_this_strike_zeros_left_out(self):
        found = view.strike_range(25950, "x", self.path)
        self.assertEqual(found["ce"], {"min": (2.5, "10:00:05"), "max": (22.0, "10:00:03")})
        self.assertEqual(found["pe"], {"min": (7.5, "10:00:02"), "max": (7.5, "10:00:02")})
        self.assertEqual(view.strike_range(25900, "x", self.path)["pe"], None)

    def test_no_log_yet(self):
        self.assertEqual(view.strike_range(25950, "x", self.path.with_name("none.csv")), {"ce": None, "pe": None})

    def test_card_follows_strike_and_put_future_column_is_gone(self):
        table = view._calc_table(view._calc_rows([{"time": "a", "strike": 25950, "ce": 90, "pe": 100}]))
        self.assertNotIn("Strike − IV", table)
        header_cells = table.split("</thead>")[0].count("<th ")
        self.assertEqual(table.split("<tbody>")[1].count("<td"), 12)
        self.assertEqual(header_cells, 5 + 5 + 4)
        self.assertIn("Strike 25,950", view._range_html(25950, {"ce": None, "pe": None}, 0, 10))


if __name__ == "__main__":
    unittest.main()
