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
        engine = eng.Engine(feed="demo", record=False)
        from datetime import date
        engine.expiry = date.today()
        with mock.patch.object(eng.Engine, "_signals", return_value={"summary": {}, "rows": [], "last": ("-", "-")}):
            engine._cycle()
        html = engine.snapshot()["html"]
        self.assertEqual(set(html), {"nifty", "nse", "card", "glance", "cum"})
        self.assertIn("Synthetic future (ATM)", html["card"])
        self.assertIn("Intrinsic range today", html["card"])
        self.assertIn("Cumulative CALL intrinsic", html["cum"])


if __name__ == "__main__":
    unittest.main()
