import unittest
from datetime import date

import pandas as pd

from NiceGUI_app import closes


class FakeCandles:
    def __init__(self, table):
        self.table = table

    def historical_data(self, exch, kind, code, interval, start, end):
        rows = self.table.get(code)
        if rows is None:
            raise RuntimeError("no candles")
        return pd.DataFrame({"Datetime": [d + "T00:00:00" for d, _ in rows], "Close": [c for _, c in rows]})


class ClosesTests(unittest.TestCase):
    def test_last_candle_is_the_close_and_the_one_before_is_the_previous_close(self):
        client = FakeCandles({1: [("2026-12-09", 850.0), ("2026-12-10", 854.0), ("2026-12-11", 867.65)]})
        self.assertEqual(closes.last_two_closes(client, 1, date(2026, 12, 12)), ("2026-12-11", 867.65, 854.0))

    def test_fetch_collects_every_stock_and_skips_failures(self):
        client = FakeCandles({1: [("2026-12-10", 854.0), ("2026-12-11", 867.65)], 2: [("2026-12-10", 10.0), ("2026-12-11", 11.0)]})
        quotes, newest = closes.fetch_closes(client, [1, 2, 3], date(2026, 12, 12), pause=0)
        self.assertEqual(quotes, {1: {"LastRate": 867.65, "PClose": 854.0}, 2: {"LastRate": 11.0, "PClose": 10.0}})
        self.assertEqual(newest, "2026-12-11")

    def test_one_candle_is_not_enough(self):
        self.assertIsNone(closes.last_two_closes(FakeCandles({1: [("2026-12-11", 5.0)]}), 1, date(2026, 12, 12)))
