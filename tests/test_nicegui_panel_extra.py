import unittest

from NiceGUI_app import panel_extra as pe


def row(*cells):
    return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"


class HighColumnTests(unittest.TestCase):
    def test_high_added_on_both_sides(self):
        banner = '<tr><td colspan="3">CALL</td><td></td><td colspan="3">PUT</td></tr>'
        html = ('<div><table style="border-collapse:collapse;width:100%;table-layout:fixed;margin:0">' + banner
                + row("CE Prev", "CE Chg %", "CE Ltp", "Strike", "PE Ltp", "PE Chg %", "PE Prev")
                + row(1, 2, 3, 100, 4, 5, 6) + "</table></div>")
        chain = [{"strike": 100, "ce": {"high": 9.5}, "pe": {"high": None}}]
        out = pe.add_high_columns(html, chain, 100)
        self.assertIn("CE High", out)
        self.assertIn("PE High", out)
        self.assertIn(">9.5<", out)
        self.assertEqual(out.count('colspan="4"'), 2)

    def test_unknown_layout_is_left_alone(self):
        self.assertEqual(pe.add_high_columns("<table><tr></tr></table>", [{}], 1), "<table><tr></tr></table>")


if __name__ == "__main__":
    unittest.main()


class TraderBannerTests(unittest.TestCase):
    def test_describe_lines_lists_each_setting(self):
        from datetime import date
        from Rulebased_trading import config, trader
        cfg = config.Settings(lots=1, lot_size=65, itm_points=400, max_orders=2, confirm_order=False, market_hours_only=False)
        lines = trader.describe_lines(cfg, date(2026, 12, 15))
        self.assertEqual(lines[0], "Expiry: 15 Dec 2026")
        self.assertIn("Quantity: 1 lot = 65 qty", lines)
        self.assertIn("Strike: 400 pts ITM", lines)
        self.assertIn("Limit: max 2 orders/day", lines)
        self.assertTrue(lines[-1].startswith("Time limit: none"))


class RulesHiddenRowsTests(unittest.TestCase):
    def test_range_table_labels_are_hidden_here_but_still_in_the_streamlit_layout(self):
        try:
            from NiceGUI_app import rules_tab
        except ImportError:
            self.skipTest("nicegui is not installed")
        from Rulebased_trading import rules_tab as core
        self.assertEqual(rules_tab.HIDDEN_ROWS, {"near_min_points", "near_max_pct"})
        self.assertTrue(any("near_min_points" in rows for column in core.LAYOUT for _t, rows in column))


class BrowserTabTests(unittest.TestCase):
    def test_no_new_tab_when_an_old_one_reconnects_but_one_is_opened_when_nobody_comes(self):
        import asyncio
        try:
            from NiceGUI_app import app as dashboard
        except ImportError:
            self.skipTest("nicegui not installed")
        opened = []
        back = asyncio.run(dashboard.open_browser_if_needed("http://x", lambda: True, opened.append, wait=1))
        self.assertEqual((back, opened), (False, []))
        nobody = asyncio.run(dashboard.open_browser_if_needed("http://x", lambda: False, opened.append, wait=0.6))
        self.assertEqual((nobody, opened), (True, ["http://x"]))
