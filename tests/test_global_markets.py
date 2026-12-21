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


class StatusTests(unittest.TestCase):
    NOW = 1_800_000_000
    SESSION = (NOW - 3600, NOW + 3600)

    def test_fresh_quote_is_live(self):
        self.assertIn("live", gm.status_html(30, self.NOW - 30, self.SESSION, self.NOW))

    def test_open_market_with_an_old_quote_is_delayed_not_closed(self):
        shown = gm.status_html(15 * 60, self.NOW - 15 * 60, self.SESSION, self.NOW)
        self.assertIn("delayed 15 min", shown)
        self.assertNotIn("closed", shown)

    def test_outside_the_session_it_is_closed(self):
        self.assertIn("closed", gm.status_html(6 * 3600, self.NOW - 6 * 3600, (self.NOW + 7200, self.NOW + 9000), self.NOW))

    def test_without_session_data_the_old_rule_applies(self):
        self.assertIn("live", gm.status_html(600, self.NOW - 600, None, self.NOW))
        self.assertIn("closed", gm.status_html(3600, self.NOW - 3600, None, self.NOW))

    def test_session_is_read_from_the_answer(self):
        payload = {"chart": {"result": [{"meta": {"currentTradingPeriod": {"regular": {"start": 10, "end": 20}}}}]}}
        self.assertEqual(gm.parse_session(payload), (10, 20))
        self.assertIsNone(gm.parse_session({}))
