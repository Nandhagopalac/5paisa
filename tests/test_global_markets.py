import unittest
from datetime import datetime, timezone

from NiceGUI_app import global_markets as gm

NOW = datetime(2026, 12, 19, 3, 0, tzinfo=timezone.utc)


def answer(price, previous, stamp):
    return {"chart": {"result": [{"meta": {"regularMarketPrice": price, "chartPreviousClose": previous, "regularMarketTime": stamp}}]}}


class GlobalMarketsTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(gm.parse(answer(6900.5, 6850.0, 1766100000)), (6900.5, 6850.0, 1766100000))
        self.assertIsNone(gm.parse({"chart": {"result": None}}))
        self.assertIsNone(gm.parse({}))

    def test_render_colours_status_and_tone(self):
        stamp = int(NOW.timestamp()) - 60
        quotes = {"^GSPC": (6900.0, 6800.0, stamp), "^DJI": (40000.0, 40100.0, stamp), "GC=F": (4100.0, 4000.0, stamp - 86400),
                  "^N225": (50000.0, 49000.0, stamp), "^KS11": (4000.0, 3900.0, stamp), "^GDAXI": (24000.0, 23500.0, stamp)}
        page = gm.render(quotes, NOW)
        self.assertIn("S&amp;P 500", page)
        self.assertIn("▲ +100.00 (+1.47%)", page)
        self.assertIn("● live", page)
        self.assertIn("closed", page)              # gold's last trade was a day ago
        self.assertIn("4 up", page)
        self.assertIn("1 down", page)
        self.assertIn("positive", page)
        self.assertIn("Crude oil WTI", page)       # a missing quote still has its row

    def test_failed_symbol_keeps_the_old_value(self):
        class Session:
            def get(self, url, headers=None, timeout=None):
                raise OSError("no network")
        old = {"^GSPC": (1.0, 1.0, 1)}
        self.assertEqual(gm.fetch_all(old, Session())["^GSPC"], (1.0, 1.0, 1))


if __name__ == "__main__":
    unittest.main()
