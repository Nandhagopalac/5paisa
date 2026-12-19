import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from Option_chain import oi_changes
from Option_chain.synthetic_future import INDIA_TIME


def summary(ce, pe, first=25600.0, last=25900.0):
    return {"available": True, "ce": ce, "pe": pe, "strikes": [first, 25700.0, last]}


class OiChangesTests(unittest.TestCase):
    def test_a_row_only_when_the_total_changes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "oi.csv"
            at = lambda h, m, s: datetime(2026, 12, 18, h, m, s, tzinfo=INDIA_TIME)
            self.assertTrue(oi_changes.record_change(summary(3.45e7, 3.68e7), "2026-12-22", 25750, at(10, 0, 0), path))
            self.assertFalse(oi_changes.record_change(summary(3.45e7, 3.68e7), "2026-12-22", 25750, at(10, 0, 5), path))   # same
            self.assertTrue(oi_changes.record_change(summary(3.46e7, 3.68e7), "2026-12-22", 25750, at(10, 1, 10), path))
            self.assertTrue(oi_changes.record_change(summary(3.50e7, 3.70e7, 25650.0, 25950.0), "2026-12-22", 25800, at(10, 2, 0), path))
            frame = oi_changes.load(path)
            self.assertEqual(len(frame), 3)
            self.assertEqual(int(frame["ce_change"].iloc[1]), 100000)           # same strikes: the change is shown
            self.assertTrue(frame["ce_change"].isna().iloc[2])                   # ATM moved: strikes differ, no fake change
            self.assertEqual(int(frame["pe_minus_ce"].iloc[0]), 2300000)

    def test_nothing_outside_market_hours_or_without_data(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "oi.csv"
            night = datetime(2026, 12, 18, 23, 0, 0, tzinfo=INDIA_TIME)
            self.assertFalse(oi_changes.record_change(summary(1, 2), "x", 25750, night, path))
            self.assertFalse(oi_changes.record_change({"available": False}, "x", 25750, night, path))
            self.assertTrue(oi_changes.load(path).empty)


if __name__ == "__main__":
    unittest.main()
