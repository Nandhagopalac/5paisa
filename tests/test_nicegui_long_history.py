import tempfile
import unittest
from datetime import date
from pathlib import Path

import pandas as pd

from NiceGUI_app import long_history as lh


class FakeClient:
    """Daily candles for the years in `have`; other years answer with an empty table, years in `broken` raise."""
    def __init__(self, have, broken=()):
        self.have, self.broken, self.calls = set(have), set(broken), []

    def historical_data(self, exch, kind, code, interval, start, end):
        year = int(start[:4])
        self.calls.append(year)
        if year in self.broken:
            raise ConnectionError("network down")
        if year not in self.have:
            return pd.DataFrame()
        days = pd.date_range(f"{year}-01-01", f"{year}-12-31", freq="B")
        return pd.DataFrame({"Datetime": [str(d) for d in days], "Open": 100.0, "High": 110.0, "Low": 90.0,
                             "Close": [100.0 + i * 0.1 for i in range(len(days))]})


class BackfillTests(unittest.TestCase):
    def run_backfill(self, client, folder, **kw):
        folder = Path(folder)
        return lh.backfill(client, date(2026, 12, 12), folder / "old.csv", folder / "done.json", pause=0, **kw)

    def test_wanted_years_start_the_year_before_the_first_one_shown(self):
        years = lh.wanted_years(date(2026, 12, 12))
        self.assertEqual((years[0], years[-1]), (2006, 2018))

    def test_every_month_of_every_year_is_saved_and_not_asked_for_twice(self):
        with tempfile.TemporaryDirectory() as folder:
            client = FakeClient(range(2000, 2019))
            closes, empty, error = self.run_backfill(client, folder)
            self.assertEqual((empty, error), ([], ""))
            self.assertIn((2010, 12), closes)
            self.assertEqual(len([k for k in closes if k[0] == 2010]), 12)
            again = FakeClient(range(2000, 2019))
            self.run_backfill(again, folder)
            self.assertEqual(again.calls, [])               # all years were done

    def test_years_without_candles_are_reported_and_a_network_error_keeps_what_was_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            closes, empty, error = self.run_backfill(FakeClient([2008, 2009], broken=[2012]), folder)
            self.assertEqual(empty, [2006, 2007, 2010, 2011])
            self.assertIn("network down", error)
            self.assertIn((2009, 6), closes)
            done = lh.load(Path(folder) / "old.csv", Path(folder) / "done.json")[1]
            self.assertNotIn(2012, done)                     # asked again next time
            self.assertIn(2011, done)
