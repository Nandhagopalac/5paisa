import unittest
from datetime import datetime
from unittest import mock

from NiceGUI_app import engine as eng
from NiceGUI_app import legacy, views


class LegacyTests(unittest.TestCase):
    def test_pieces_taken_from_the_streamlit_script(self):
        self.assertEqual(legacy.TABLE_ONLY, {"BSE", "INDIGO", "MAXHEALTH"})
        self.assertEqual(len(legacy.WEIGHTS), 50)
        css = legacy.page_css()
        self.assertIn("table.tbl", css)
        self.assertNotIn("stMarkdownContainer", css)
        self.assertNotIn("<style>", css)

    def test_nifty_block_has_bar_tables_and_cards(self):
        rows = [{"sym": s, "wt": w, "ltp": 100.0, "pct": p, "imp": w * p / 100 if w else None}
                for s, w, p in (("RELIANCE", 8.9, 1.5), ("HDFCBANK", 5.8, -0.5), ("BSE", None, 0.2))]
        html, top5, net, history = views.nifty_block(rows, [], (True, "Open"), "Live (WebSocket)", 47,
                                                     datetime(2026, 12, 9, 10, 0, 0))
        for text in ("NIFTY 50", "Market", "TOP 5 NOW", "MARKET BREADTH", "RELIANCE", "Live (WebSocket)"):
            self.assertIn(text, html)
        self.assertEqual([r["sym"] for r in top5], ["RELIANCE", "HDFCBANK"])
        self.assertAlmostEqual(net, 8.9 * 1.5 / 100 - 5.8 * 0.5 / 100)
        self.assertEqual(len(history), 1)

    def test_nse_card(self):
        data = ({"Call": 8615567, "Put": 9437633}, {"Call": 10, "Put": 10}, "09-Dec-2026 12:30:58",
                {"marketStatusMessage": "Normal Market is Open"})
        html = views.nse_card(data, None)
        self.assertIn("86,15,567", html)
        self.assertIn("PE leads by 8,22,066 contracts", html)
        self.assertIn("Loading", views.nse_card(None, None))

    def test_demo_engine_builds_every_block_like_the_streamlit_live_tab(self):
        from tests.test_nicegui_engine import demo_engine
        engine = demo_engine()
        with mock.patch.object(eng.Engine, "_signals", return_value={"summary": {}, "rows": [], "last": ("-", "-")}):
            engine._cycle()
        html = engine.snapshot()["html"]
        self.assertEqual(set(html), {"nifty", "nse", "card", "glance", "cum", "panel", "ohlc", "panel_error"})
        self.assertIn("Synthetic future (ATM)", html["card"])
        self.assertTrue("Intrinsic position" in html["card"])
        self.assertIn("Cumulative CALL intrinsic", html["cum"])


if __name__ == "__main__":
    unittest.main()


class RangeStripTests(unittest.TestCase):
    def setUp(self):
        from Option_chain import synthetic_future_view as view
        self.view = view

    def calc(self, ce_intrinsic, pe_intrinsic=0.0):
        return {"strike": 25950.0, "ce_intrinsic": ce_intrinsic, "pe_intrinsic": pe_intrinsic}

    def test_score_median_and_speed(self):
        entry = {"ce": {"min": (15.95, "09:15"), "max": (94.40, "11:00")}}
        html = views.range_strip(self.calc(26.65), entry, {"ce": 3.0}, self.view)
        self.assertIn(">14<", html)               # (26.65-15.95)/(94.40-15.95) = 13.6 % -> 14
        self.assertIn(">73%<", html)   # (55.18-26.65)/(55.18-15.95)
        self.assertNotIn("title=", html)
        self.assertIn("no intrinsic now", html)   # PE leg has none

    def test_small_range_and_above_median(self):
        small = views.range_strip(self.calc(10.0), {"ce": {"min": (9.0, "a"), "max": (11.0, "b")}}, {}, self.view)
        self.assertIn("range too small", small)
        high = views.range_strip(self.calc(90.0), {"ce": {"min": (10.0, "a"), "max": (100.0, "b")}}, {"ce": -2.0}, self.view)
        self.assertIn(">22%<", high)        # (100-89)/(100-55)

    def test_strip_replaces_the_range_table(self):
        card = f"<p>x</p>{views.RANGE_START}...table...{views.RANGE_END} note"
        out = views.with_strip(card, "<STRIP>")
        self.assertIn("<STRIP>", out)
        self.assertNotIn("table", out)


class RangeStripClosedTests(unittest.TestCase):
    def test_closed_market_shows_only_a_note(self):
        from Option_chain import synthetic_future_view as view
        out = views.range_strip({"strike": 25950.0, "ce_intrinsic": 26.0, "pe_intrinsic": 0.0}, None, {}, view, live=False)
        self.assertIn("market hours", out)
        self.assertNotIn("low ", out)


class RangeStripStaleTests(unittest.TestCase):
    def test_names_the_day_when_ranges_are_from_an_earlier_day(self):
        from Option_chain import synthetic_future_view as view
        entry = {"ce": {"min": (10.0, "a"), "max": (90.0, "b")}}
        out = views.range_strip({"strike": 25950.0, "ce_intrinsic": 30.0, "pe_intrinsic": 0.0}, entry, {}, view, stale="2026-12-09")
        self.assertIn("2026-12-09", out)
        self.assertIn("%<", out)


class StrikeTrailTests(unittest.TestCase):
    def setUp(self):
        from Option_chain import synthetic_future_view as view
        self.view = view
        self.ranges = {25900.0: {"ce": {"min": (10.0, "a"), "max": (90.0, "b")}, "pe": None}}

    def test_no_move_without_a_change(self):
        last = {"strike": 25900, "ce": 70.0, "pe": 0.0}
        self.assertIsNone(views.strike_moved(last, {"strike": 25900}, self.ranges, "11:00:00"))
        self.assertIsNone(views.strike_moved(None, {"strike": 25900}, self.ranges, "11:00:00"))

    def test_move_keeps_where_the_old_strike_stood(self):
        last = {"strike": 25900, "ce": 70.0, "pe": 0.0}
        move = views.strike_moved(last, {"strike": 25950}, self.ranges, "11:12:03")
        self.assertEqual((move["from"], move["to"]), (25900.0, 25950.0))
        self.assertAlmostEqual(move["ce"], 75.0)    # (70-10)/(90-10)
        self.assertIsNone(move["pe"])

    def test_trail_and_ghost_are_drawn(self):
        move = {"time": "11:12:03", "from": 25900.0, "to": 25950.0, "ce": 75.0, "pe": None}
        calc = {"strike": 25950.0, "ce_intrinsic": 30.0, "pe_intrinsic": 0.0}
        entry = {"ce": {"min": (10.0, "a"), "max": (90.0, "b")}}
        html = views.range_strip(calc, entry, {}, self.view, moves=[move])
        self.assertIn("25,900 → 25,950", html)
        self.assertIn("CE 75", html)
        self.assertIn("left:75.0%", html)           # the grey ring sits at the old position
        self.assertNotIn("Strike moves", views.range_strip(calc, entry, {}, self.view))


class StrikeMapTests(unittest.TestCase):
    def calc(self, strike, ce, pe=0.0):
        return {"strike": float(strike), "ce_intrinsic": ce, "pe_intrinsic": pe}

    def test_lists_only_strikes_with_a_range_plus_atm(self):
        ranges = {25900.0: {"ce": {"min": (10.0, "a"), "max": (90.0, "b")}}, 25800.0: {"ce": {"min": (1.0, "a"), "max": (50.0, "b")}}}
        calcs = [self.calc(25950, 30.0), self.calc(25900, 70.0), self.calc(25850, 40.0), self.calc(25800, 20.0)]
        html = views.strike_map(calcs, ranges, 25950.0)
        for strike in ("25,950", "25,900", "25,800"):
            self.assertIn(strike, html)
        self.assertNotIn("25,850", html)          # never ATM today: no range of its own
        self.assertIn("◀ now", html)
        self.assertIn(">75<", html)               # (70-10)/(90-10)

    def test_empty_when_nothing_to_show(self):
        self.assertEqual(views.strike_map([], {}, 25950.0), "")
