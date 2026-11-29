import unittest
from datetime import date

import pandas as pd

from Option_chain import nifty_ohlc_panel as ohlc

DAY = date(2026, 11, 30)


class CandleClient:
    def __init__(self):
        self.calls = 0

    def historical_data(self, *args):
        self.calls += 1
        return pd.DataFrame({"Datetime": ["2026-11-30T09:15:00", "2026-11-30T09:16:00"],
                             "Open": [25700, 25850], "High": [25900, 26000],
                             "Low": [25700, 25750], "Close": [25850, 25800], "Volume": [0, 0]})


class OhlcTests(unittest.TestCase):
    def test_calculations(self):
        d = ohlc.calculate(25700, 26000, 25700, 25800)
        self.assertEqual((d["move"], d["range"], d["used_pct"], d["extra"]), (100, 300, 150, 100))
        self.assertEqual(ohlc.direction(-100)[0], "▼ 100.00 points DOWN")
        self.assertIsNone(ohlc.calculate(1, 1, 1, 1)["position"])

    def test_uses_quote_without_extra_calls(self):
        client = CandleClient()
        quote = {"OpenRate": 25700, "High": 26000, "Low": 25700, "LastRate": 25800}
        self.assertEqual(ohlc.day_ohlc(client, quote, {}, DAY, 0),
                         (25700, 26000, 25700, 25800, "5paisa quote"))
        self.assertEqual(client.calls, 0)

    def test_candle_fallback_is_throttled_and_keeps_new_high(self):
        client, cache = CandleClient(), {}
        self.assertEqual(ohlc.day_ohlc(client, {"LastRate": 26050}, cache, DAY, 0)[:4],
                         (25700, 26050, 25700, 26050))
        self.assertEqual(ohlc.day_ohlc(client, {"LastRate": 25800}, cache, DAY, 10)[:4],
                         (25700, 26050, 25700, 25800))
        self.assertEqual(client.calls, 1)

    def test_no_data(self):
        class Empty:
            def historical_data(self, *args):
                return None
        self.assertIsNone(ohlc.day_ohlc(Empty(), {"LastRate": 25800}, {}, DAY, 0))
        self.assertIsNone(ohlc.day_ohlc(Empty(), None, {}, DAY, 0))


if __name__ == "__main__":
    unittest.main()
