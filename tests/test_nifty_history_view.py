import unittest
from datetime import date, datetime

import pandas as pd

from Option_chain import nifty_history_view as h

# 20-30 Nov: values from NSE's NIFTY 50 table. The October row is a made-up sample.
ROWS = [("2026-10-01", 25000, 25100, 24900, 25050),
        ("2026-11-20", 25368, 25808.8, 25345.2, 25800.60),
        ("2026-11-23", 25929.15, 25992.6, 25343.85, 25349.65),
        ("2026-11-25", 25658.35, 25951.65, 25619, 25819.25),
        ("2026-11-26", 25873.2, 25974.95, 25733.5, 25884.50),
        ("2026-11-27", 25839.25, 25909.15, 25565.9, 25607.20),
        ("2026-11-30", 25785.7, 26150.55, 25729.65, 26150.55)]


def candles(rows=ROWS):
    frame = pd.DataFrame(rows, columns=["Datetime", "Open", "High", "Low", "Close"])
    frame["Datetime"] += "T00:00:00"
    return frame


class NiftyHistoryTests(unittest.TestCase):
    def setUp(self):
        self.daily = h.clean_daily(candles())

    def test_levels_use_only_earlier_days(self):
        found = {n: (v, d) for n, v, d in h.levels(self.daily, date(2026, 11, 30))}
        self.assertEqual(found["Yesterday close"], (25607.20, date(2026, 11, 27)))
        self.assertEqual(found["Yesterday high"], (25909.15, date(2026, 11, 27)))
        self.assertEqual(found["Last week high"], (25992.6, date(2026, 11, 23)))
        self.assertEqual(found["This week high (before today)"], (None, None))       # a Monday
        self.assertEqual(found["Last month high"], (25100.0, date(2026, 10, 1)))
        self.assertEqual(found["This month high (before today)"], (25992.6, date(2026, 11, 23)))

    def test_partial_previous_month_is_not_reported(self):
        daily = h.clean_daily(candles([("2026-10-20", 1, 2, 1, 2), ("2026-11-02", 1, 2, 1, 2)]))
        self.assertIsNone(dict((n, v) for n, v, _ in h.levels(daily, date(2026, 11, 3)))["Last month high"])

    def test_current_price_rules(self):
        monday = h.reference_point(self.daily, 26000, datetime(2026, 11, 30, 11, 0))
        self.assertEqual(monday[:2], (date(2026, 11, 30), 26000.0))
        before_open = h.reference_point(self.daily, 99999, datetime(2026, 12, 1, 8, 0))
        self.assertEqual(before_open[:2], (date(2026, 11, 30), 26150.55))     # checked against 27 Nov and earlier
        self.assertIsNone(h.reference_point(self.daily, None, datetime(2026, 11, 30, 11, 0)))

    def test_yes_means_strictly_above(self):
        text = h.checks_html(25909.15, h.levels(self.daily, date(2026, 11, 30)), "x")
        self.assertEqual((text.count("✔ YES"), text.count("✘ NO")), (2, 3))   # equal to yesterday high counts as NO

    def test_records_newest_first_with_flags(self):
        top = h.records(self.daily).iloc[0]
        self.assertEqual((top["Date"], top["Change"]), ("30-Nov-2026", 543.35))
        self.assertEqual([top[c] for c in ("Close > prev close", "Close > prev high", "Close > last week high",
                                           "Close > last month high")], ["YES"] * 4)

    def test_bad_response(self):
        for bad in (None, "Invalid", pd.DataFrame()):
            with self.assertRaises(ValueError):
                h.clean_daily(bad)


if __name__ == "__main__":
    unittest.main()
