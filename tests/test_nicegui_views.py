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
        self.assertEqual(set(html), {"nifty", "nse", "wsvol", "card", "strip", "glance", "cum", "panel", "ohlc", "panel_error"})
        self.assertIn("Synthetic future (ATM)", html["card"])
        self.assertTrue("Intrinsic position" in html["strip"])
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
        self.assertIn(">14</text>", html)         # (26.65-15.95)/(94.40-15.95) = 13.6 % -> 14, in the dot of the vertical bar
        self.assertIn("median 55.18", html)
        self.assertIn("high 94.40", html)
        self.assertIn("low 15.95", html)
        self.assertNotIn("title=", html)
        self.assertIn("out of the money", html)   # PE leg has none

    def test_small_range_and_above_median(self):
        small = views.range_strip(self.calc(10.0), {"ce": {"min": (9.0, "a"), "max": (11.0, "b")}}, {}, self.view)
        self.assertIn("waiting: range so far", small)
        high = views.range_strip(self.calc(90.0), {"ce": {"min": (10.0, "a"), "max": (100.0, "b")}}, {"ce": -2.0}, self.view)
        self.assertIn(">89</text>", high)   # (90-10)/(100-10) = 88.9 -> 89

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
        self.assertIn("/100", out)


class StrikeHistoryTests(unittest.TestCase):
    def setUp(self):
        from Option_chain import synthetic_future_view as view
        self.view = view
        r = lambda lo, hi: {"min": (lo, "a"), "max": (hi, "b")}
        self.ranges = {25900.0: {"ce": r(10.0, 90.0)}, 25950.0: {"ce": r(20.0, 100.0)}, 25850.0: {"ce": r(21.85, 67.2)}}
        self.history = {
            "current": {"strike": 25850.0, "t_in": "12:19:06", "ce_in": 30.0, "pe_in": 0.0, "ce_min": 30.0, "ce_max": 38.0},
            "stints": [{"strike": 25900.0, "t_in": "12:10:40", "t_out": "12:19:06", "to": 25850.0,
                        "ce_in": 50.0, "ce_out": 70.0, "ce_min": 48.0, "ce_max": 74.0, "pe_in": 0.0, "pe_out": 0.0},
                       {"strike": 25950.0, "t_in": "11:40:12", "t_out": "12:10:40", "to": 25900.0,
                        "ce_in": 40.0, "ce_out": 60.0, "ce_min": 36.0, "ce_max": 66.0, "pe_in": 0.0, "pe_out": 0.0}]}

    def test_each_finished_strike_is_a_linked_bar(self):
        calc = {"strike": 25850.0, "ce_intrinsic": 35.0, "pe_intrinsic": 0.0}
        current = dict(self.history["current"], ce_now=35.0, pe_now=0.0)
        html = views.history_html("ce", current, self.history["stints"], self.ranges)
        self.assertIn("25,850 · now", html)
        self.assertIn("25,900 ▼ left", html)
        self.assertIn("25,950 ▼ left", html)
        self.assertIn("12:10:40 → 12:19:06", html)
        self.assertEqual(html.count("▲</div>"), 2)      # newest -> 25,900 and 25,900 -> 25,950 (an arrow into each newer strike)
        self.assertEqual(html.count(" → in "), 2)      # each jump says: left <value> → in <value>
        self.assertEqual(html.count(">in<"), 3)        # three bars, each with an entry ring (the PE leg never had a value: no PE history)

    def test_every_bar_shows_its_own_low_median_high_and_no_empty_pe_rows(self):
        calc = {"strike": 25850.0, "ce_intrinsic": 35.0, "pe_intrinsic": 0.0}
        current = dict(self.history["current"], ce_now=35.0, pe_now=0.0)
        html = views.history_html("ce", current, self.history["stints"], self.ranges)
        self.assertIn("low 48.00", html)
        self.assertIn("median 61.00", html)      # (48 + 74) / 2 for the 25,900 stay
        self.assertIn("high 74.00", html)
        self.assertIn("low 30.00", html)         # the strike now: its own stay, the live 35 is inside it
        self.assertIn("in 50.0 · left 70.0", html)       # values where it entered and left
        self.assertEqual(html.count("> – <"), 0)
        self.assertNotIn("median 0.00", html)

    def test_vertical_bars_show_movement_of_the_last_minutes(self):
        calc = {"strike": 25850.0, "ce_intrinsic": 35.0, "pe_intrinsic": 0.0}
        series = [(i, 25850.0, 30.0 + i * 0.05, 0.0) for i in range(120)]
        html = views.range_strip(calc, self.ranges[25850.0], {}, self.view, series=series)
        self.assertIn("<polyline", html)
        self.assertIn("in 1 min", html)
        self.assertNotIn("earlier strikes", html)

class TrailTests(unittest.TestCase):
    def test_up_adds_and_back_down_removes(self):
        trail = []
        for strike, expected in ((25700.0, [25700.0]), (25750.0, [25700.0, 25750.0]), (25800.0, [25700.0, 25750.0, 25800.0]),
                                 (25750.0, [25700.0, 25750.0]), (25700.0, [25700.0]), (25650.0, [25700.0, 25650.0])):
            trail = views.update_trail(trail, strike)
            self.assertEqual(trail, expected)

    def test_panel_shows_one_card_per_strike_and_marks_now(self):
        item = lambda k: {"strike": k, "ce": 30.0, "pe": 0.0, "range": {"ce": {"min": (10.0, "a"), "max": (50.0, "b")}}}
        html = views.trail_panel([item(25700.0), item(25750.0), item(25800.0)])
        self.assertEqual(html.count("<svg"), 3)
        self.assertIn("25,800 · now", html)
        self.assertEqual(views.trail_panel([item(25700.0)]), "")


class DirectionTests(unittest.TestCase):
    def test_penny_moves_and_flat_keeps_the_last_move(self):
        self.assertEqual(views.direction([10.00, 10.01]), "up")
        self.assertEqual(views.direction([10.01, 10.00]), "down")
        self.assertEqual(views.direction([10.0, 10.5, 10.5, 10.5]), "up")
        self.assertEqual(views.direction([10.5, 10.0, 10.0]), "down")
        self.assertEqual(views.direction([10.0, 10.0]), "")
        self.assertEqual(views.direction([]), "")

    def test_bar_shows_buy_when_rising_and_no_buy_when_falling(self):
        from Option_chain import synthetic_future_view as view
        calc = {"strike": 25750.0, "ce_intrinsic": 22.60, "pe_intrinsic": 0.0}
        entry = {"ce": {"min": (0.05, "a"), "max": (53.75, "b")}, "pe": {"min": (0, "a"), "max": (0, "b")}}
        up = views.range_strip(calc, entry, {}, view, series=[(0, 25750.0, 22.5, 0), (1, 25750.0, 22.6, 0)])
        down = views.range_strip(calc, entry, {}, view, series=[(0, 25750.0, 22.7, 0), (1, 25750.0, 22.6, 0)])
        self.assertIn("BUY ▲", up)
        self.assertNotIn("NO BUY", up)
        self.assertIn("NO BUY ▼", down)
        flat = views.range_strip(calc, entry, {}, view, series=[(0, 25750.0, 22.6, 0), (1, 25750.0, 22.6, 0)])
        self.assertIn("WAIT", flat)


class EveryModuleImportsTests(unittest.TestCase):
    def test_every_nicegui_module_can_be_imported(self):
        """A typo in any page module stops the whole app at start-up, so import them all."""
        import importlib
        try:
            import nicegui  # noqa: F401
        except ImportError:
            self.skipTest("nicegui is not installed here")
        for name in ("app", "global_tab", "global_markets", "gift_nifty", "history_tab", "journal_tab", "live_tab", "rules_tab",
                     "race_log", "race_study", "profile", "views", "engine"):
            importlib.import_module(f"NiceGUI_app.{name}")


class BseTabTests(unittest.TestCase):
    def setUp(self):
        try:
            from NiceGUI_app import bse_tab
        except ImportError:
            self.skipTest("nicegui is not installed")
        self.bse = bse_tab

    def test_weights_file_is_30_stocks_adding_to_100_and_all_in_the_dashboard_feed(self):
        import pandas as pd
        from Option_chain import nifty_sectors
        weights, note = self.bse.load_weights()
        self.assertEqual(len(weights), 30)
        self.assertAlmostEqual(sum(weights.values()), 100.0, places=1)
        self.assertIn("2026-12-23", note)
        feed = set(pd.read_csv(self.bse.WEIGHTS_PATH.parent / "nifty50_trading_data.csv")["tradingsymbol"].str.strip())
        self.assertEqual(sorted(set(weights) - feed), [])      # prices come from the NIFTY 50 feed
        sector_map = nifty_sectors.load_sectors()
        self.assertEqual(sorted(s for s in weights if s not in sector_map), [])

    def test_rows_are_reweighted_and_grouped_by_sector(self):
        weights = {"HDFCBANK": 8.0, "SBIN": 6.0, "TCS": 5.0}
        stocks = [{"sym": "SBIN", "wt": 2.0, "ltp": 800.0, "pct": 1.0, "imp": 0.02},
                  {"sym": "TCS", "wt": 4.0, "ltp": 3000.0, "pct": -1.0, "imp": -0.04},
                  {"sym": "HDFCBANK", "wt": 10.0, "ltp": 900.0, "pct": 2.0, "imp": 0.2},
                  {"sym": "WIPRO", "wt": 1.0, "ltp": 200.0, "pct": 5.0, "imp": 0.05}]   # not in the Sensex
        rows = self.bse.sensex_rows(stocks, weights)
        self.assertEqual([r["sym"] for r in rows], ["HDFCBANK", "SBIN", "TCS"])
        self.assertAlmostEqual(rows[0]["imp"], 0.16)
        html = self.bse.page_html(rows, (True, "Open"), "Live", "as_of: test")
        self.assertIn("BSE SENSEX 30", html)
        self.assertIn("Financial Services", html)
        self.assertIn("Information Technology", html)
        self.assertIn("+0.170 pp", html)          # 0.16 + 0.06 - 0.05
        self.assertNotIn("WIPRO", html)
        self.assertNotIn("ABOUT THE WEIGHTS", html)      # moved to the History tab
        from NiceGUI_app import sensex_view as sv
        cards = sv.weights_cards(rows, "as_of: test")
        self.assertIn("SECTORS", cards)
        self.assertIn("ABOUT THE WEIGHTS", cards)


class SensexSideCardsTests(unittest.TestCase):
    def test_top5_card_breadth_and_a_chart_that_grows_with_samples(self):
        from NiceGUI_app import sensex_view as sv
        sv._history.clear()
        weights = {"HDFCBANK": 8.0, "SBIN": 6.0, "TCS": 5.0, "INFY": 3.0, "ITC": 2.0, "LT": 1.0}
        pct = {"HDFCBANK": 1.0, "SBIN": -2.0, "TCS": 0.0, "INFY": 0.5, "ITC": -0.5, "LT": 0.2}
        for second in range(0, 10):
            stocks = [{"sym": s, "wt": 1.0, "ltp": 100.0, "pct": pct[s] + second * 0.01, "imp": 0.0} for s in weights]
            sv.sample(stocks, now=float(second))
        self.assertEqual(len(sv._history), 10)
        sv.sample(stocks, now=9.5)                        # less than a second later: not kept again
        self.assertEqual(len(sv._history), 10)
        rows = sv.sensex_rows(stocks, weights)
        html = sv.side_cards(rows, now=10.0)
        self.assertIn("TOP 5 BY WEIGHT", html)
        self.assertIn("<svg", html)                      # the chart exists once there is history
        self.assertIn("HDFCBANK", html)
        self.assertNotIn(">LT<", html)                   # 6th by weight is not in the top 5
        self.assertIn("▲ 4", html)                       # HDFC, INFY, LT, TCS (+0.09) up; SBIN, ITC down
        self.assertIn("▼ 2", html)
        empty = sv.side_cards(rows, now=10_000.0)        # all history older than 5 minutes
        self.assertIn("fills in", empty)
        sv._history.clear()


class BseBarTests(unittest.TestCase):
    def setUp(self):
        try:
            import nicegui  # noqa: F401
        except ImportError:
            self.skipTest("nicegui is not installed")

    def test_banners_name_their_side_and_the_bse_one_is_blue(self):
        from NiceGUI_app import rules_tab
        self.assertIn("TRADING ON · NIFTY", rules_tab.master_html(True))
        self.assertIn("TRADING OFF · NIFTY", rules_tab.master_html(False))
        self.assertIn("bse-on", rules_tab.bse_master_html(True))
        self.assertIn("TRADING ON · BSE", rules_tab.bse_master_html(True))
        self.assertIn("TRADING OFF · BSE", rules_tab.bse_master_html(False))

    def test_the_bse_switch_is_saved_like_any_other_rule(self):
        import tempfile
        from pathlib import Path
        from Rulebased_trading import config, rules_tab as core
        folder = Path(tempfile.mkdtemp())
        path = folder / "entry_rules.csv"
        original = Path(config.RULES_PATH).read_text(encoding="utf-8")
        path.write_text(original, encoding="utf-8")
        core.save({"use_bse": True}, original, path=path, backup_dir=folder / "b")
        self.assertTrue(config.parse(path.read_text(encoding="utf-8")).use_bse)
