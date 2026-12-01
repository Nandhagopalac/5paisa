import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

from Option_chain import nifty_monthly_returns as m


def daily(rows):
    return pd.DataFrame({"date": [date.fromisoformat(d) for d, _ in rows], "close": [c for _, c in rows]})


# 2025 year-end and Nov 2026 closes give the sheet's 0.08% for 2026. The others are test values.
BASE = [("2025-12-31", 26129.60), ("2026-10-30", 23052.14), ("2026-11-27", 25607.20), ("2026-11-30", 26150.55)]


class MonthlyReturnTests(unittest.TestCase):
    def setUp(self):
        self.reference = m.load_reference()

    def table(self, rows, today, price=None, saved=None):
        fresh, _ = m.month_closes(daily(rows), today)
        point = None if price is None else (today, price)
        return m.build(self.reference, (saved or {}) | fresh, today, point)

    def test_sheet_months_compound_to_the_sheet_year_totals(self):
        monthly, annual = self.reference
        for year, total in annual.items():
            product = 1.0
            for month in range(1, 13):
                product *= 1 + monthly[year, month] / 100
            self.assertAlmostEqual((product - 1) * 100, total, delta=0.03, msg=str(year))

    def test_running_month_and_year_follow_the_current_price(self):
        for price in (26000.0, 26500.0):
            cells, annual, live, mismatches = self.table(BASE, date(2026, 12, 1), price)
            self.assertEqual(cells[2026, 12], m.change(price, 26150.55))
            self.assertEqual(annual[2026], m.change(price, 26129.60))
            self.assertEqual(live, {(2026, 12), 2026})
            self.assertEqual(mismatches, [])

    def test_before_the_first_session_the_new_month_is_blank(self):
        cells, annual, live, _ = self.table(BASE, date(2026, 12, 1))
        self.assertNotIn((2026, 12), cells)
        self.assertEqual(annual[2026], 0.08)
        self.assertEqual(live, set())

    def test_finished_month_is_fixed_and_a_new_year_starts(self):
        rows = BASE + [("2026-12-31", 26500.0), ("2027-01-01", 26600.0)]
        cells, annual, live, _ = self.table(rows, date(2027, 1, 1), 26600.0)
        self.assertEqual(cells[2026, 12], m.change(26500.0, 26150.55))
        self.assertEqual(annual[2026], m.change(26500.0, 26129.60))
        self.assertEqual(cells[2027, 1], m.change(26600.0, 26500.0))
        self.assertEqual(annual[2027], m.change(26600.0, 26500.0))
        self.assertEqual(live, {(2027, 1), 2027})
        self.assertEqual(annual[2025], 10.51)
        page = m.table_html(cells, annual, live, date(2027, 1, 1))
        self.assertLess(page.index(">2027<"), page.index(">2026<"))

    def test_running_or_cut_off_month_is_not_treated_as_finished(self):
        closes, proven = m.month_closes(daily(BASE + [("2026-12-01", 26200.0)]), date(2026, 12, 1))
        self.assertNotIn((2026, 12), closes)
        self.assertIn((2026, 11), proven)
        # data stops mid-month: that month is not used, even after it is over
        closes, _ = m.month_closes(daily(BASE + [("2026-12-10", 26200.0)]), date(2027, 1, 5))
        self.assertNotIn((2026, 12), closes)
        # data reaches the month end but no later candle yet: shown, not saved
        closes, proven = m.month_closes(daily(BASE + [("2026-12-31", 26500.0)]), date(2027, 1, 1))
        self.assertIn((2026, 12), closes)
        self.assertNotIn((2026, 12), proven)

    def test_candles_downloaded_before_month_end_are_not_used_for_it(self):
        closes, _ = m.month_closes(daily(BASE + [("2026-12-31", 26400.0)]), date(2026, 12, 31))
        self.assertNotIn((2026, 12), closes)

    def test_saved_closes_keep_the_table_going(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "closes.csv"
            closes, proven = m.month_closes(daily(BASE + [("2026-12-31", 26500.0), ("2027-01-01", 26600.0)]),
                                            date(2027, 1, 1))
            m.save_closes({k: closes[k] for k in proven}, path)
            saved = m.load_saved(path)
        # much later: the downloaded candles no longer contain 2026
        later = [("2028-03-01", 30000.0)]
        cells, annual, _, _ = self.table(later, date(2028, 3, 1), 30000.0, saved)
        self.assertEqual(cells[2026, 12], m.change(26500.0, 26150.55))
        self.assertEqual(annual[2026], m.change(26500.0, 26129.60))

    def test_no_value_is_invented_when_the_previous_month_is_missing(self):
        cells, annual, live, _ = self.table([("2027-03-01", 27000.0)], date(2027, 3, 1), 27000.0)
        self.assertNotIn((2027, 3), cells)
        self.assertNotIn(2027, annual)
        self.assertEqual(live, set())

    def test_difference_from_the_sheet_is_reported_and_sheet_is_kept(self):
        rows = [("2026-10-30", 23052.14), ("2026-11-30", 26000.0), ("2026-12-01", 26000.0)]
        cells, _, _, mismatches = self.table(rows, date(2026, 12, 1))
        self.assertEqual(cells[2026, 11], 13.44)
        self.assertEqual([k for k, _, _ in mismatches], [(2026, 11)])


if __name__ == "__main__":
    unittest.main()
