import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from streamlit.testing.v1 import AppTest

from Rulebased_trading import config, rules_tab

TEXT = ('rule,value,what it does\nallow_ce,yes,"calls, allowed"\nlots,1,number of lots\n'
        'confirm_order,yes,ask first\n')
LOCAL = {"Host": "localhost:8501"}


def app(path):
    from Rulebased_trading import rules_tab as tab
    tab.editing_allowed = lambda headers: (True, "")
    tab.BACKUP_DIR = __import__("pathlib").Path(path).parent / "bak"
    tab.save.__defaults__ = (tab.save.__defaults__[0], tab.BACKUP_DIR)
    tab.render_rules_tab(path)


class FileTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "rules.csv"
        self.path.write_text(TEXT, encoding="utf-8")
        self.backups = Path(self.folder.name) / "bak"

    def test_every_rule_is_on_the_screen(self):
        automatic_trader_only = {"auto_entry", "auto_gap_seconds", "add_step_points", "start_at", "use_oi", "oi_min_diff_lakh", "use_top20", "use_sf_open", "use_sectors", "sectors_min", "use_ws_volume", "use_bse", "use_top5_move", "use_strike_dir", "order_gap_on", "order_gap_minutes", "sl_enabled", "sl_points", "sl_gap", "sl_target", "sl_trail"}   # drawn by the NiceGUI page only
        self.assertEqual(set(rules_tab.LABELS), set(asdict(config.Settings())) - automatic_trader_only)

    def test_layout_shows_each_rule_once_and_flags_safety(self):
        shown = [n for column in rules_tab.LAYOUT for _, rows in column for row in rows
                 for n in (row if isinstance(row, tuple) else (row,))]
        self.assertEqual(sorted(shown), sorted(rules_tab.LABELS))
        strip = rules_tab.summary_html(asdict(config.Settings(confirm_order=False, market_hours_only=True, lots=2)))
        self.assertIn('rules-chip off">Y-key confirm', strip)
        self.assertIn('rules-chip on">Market-hours limit', strip)
        self.assertIn("2 × 65 = 130", strip)

    def test_save_changes_only_that_value_and_keeps_a_backup(self):
        backup = rules_tab.save({"lots": 2}, TEXT, self.path, self.backups)
        self.assertEqual(self.path.read_text(), TEXT.replace("lots,1,", "lots,2,"))
        self.assertEqual(backup.read_text(), TEXT)
        self.assertEqual(list(Path(self.folder.name).glob("*.tmp")), [])

    def test_save_still_works_when_the_file_cannot_be_replaced(self):
        """A file shared into a Docker container can only be written in place, not swapped for a new one."""
        from unittest import mock
        with mock.patch.object(rules_tab.os, "replace", side_effect=OSError("device or resource busy")):
            rules_tab.save({"lots": 2}, TEXT, self.path, self.backups)
        self.assertEqual(self.path.read_text(), TEXT.replace("lots,1,", "lots,2,"))
        self.assertEqual(list(Path(self.folder.name).glob("*.tmp")), [])

    def test_missing_rule_is_added(self):
        rules_tab.save({"max_orders": 2}, TEXT, self.path, self.backups)
        self.assertEqual(config.load_settings(self.path).max_orders, 2)

    def test_bad_value_or_outside_edit_leaves_file_alone(self):
        for changes in ({"lots": 0}, {"last_entry": "25:99"}):
            with self.assertRaises(ValueError):
                rules_tab.save(changes, TEXT, self.path, self.backups)
        self.assertEqual(self.path.read_text(), TEXT)
        with self.assertRaises(ValueError):
            rules_tab.save({"lots": 2}, "older text", self.path, self.backups)
        self.assertEqual(self.path.read_text(), TEXT)

    def test_editing_lock(self):
        on = {}
        self.assertTrue(rules_tab.editing_allowed(LOCAL, on)[0])           # editable by default
        self.assertFalse(rules_tab.editing_allowed(LOCAL, {"RULES_EDIT": "0"})[0])
        self.assertFalse(rules_tab.editing_allowed({"Host": "x.hostingerpreview.com"}, on)[0])
        self.assertFalse(rules_tab.editing_allowed({**LOCAL, "X-Forwarded-For": "1.2.3.4"}, on)[0])
        self.assertFalse(rules_tab.editing_allowed(None, on)[0])

    def test_screen_saves_only_after_confirmation(self):
        original = rules_tab.editing_allowed, rules_tab.BACKUP_DIR, rules_tab.save.__defaults__
        try:
            at = AppTest.from_function(app, args=(str(self.path),)).run(timeout=30)
            at.number_input[[n.label for n in at.number_input].index("Number of lots")].set_value(3).run()
            self.assertEqual(self.path.read_text(), TEXT)            # typing saves nothing
            self.assertTrue(at.button(key="rules_save").disabled)
            at.checkbox[0].check().run()
            self.assertEqual(self.path.read_text(), TEXT)            # ticking saves nothing
            at.button(key="rules_save").click().run()
            self.assertEqual(config.load_settings(self.path).lots, 3)
            self.assertEqual(list(at.exception), [])
        finally:
            rules_tab.editing_allowed, rules_tab.BACKUP_DIR, rules_tab.save.__defaults__ = original


if __name__ == "__main__":
    unittest.main()


class PageHelpersTests(unittest.TestCase):
    def setUp(self):
        try:
            from NiceGUI_app import rules_tab as page
        except ImportError:
            self.skipTest("nicegui not installed")
        self.page = page
        self.values = dict(asdict(config.Settings()), auto_entry=True, lots=2, max_orders=5, itm_points=200,
                           start_at="10:00", last_entry="15:30", add_step_points=10, confirm_order=False)

    def test_summary_sentence_says_the_most_it_can_buy(self):
        text = self.page.plain_summary(self.values)
        self.assertIn("2 lots = 130 qty per order", text)
        self.assertIn("up to 5 orders", text)
        self.assertIn("at most 650 qty a day", text)
        self.assertIn("10:00 to 15:30", text)
        self.assertIn("200 pts ITM", text)
        self.assertIn("automatic trader BUYS", text)
        self.assertIn("10 pt move", text)
        off = self.page.plain_summary(dict(self.values, auto_entry=False, allow_ce=False, allow_pe=False))
        self.assertTrue(off.startswith("No orders"))

    def test_warnings(self):
        self.assertEqual(self.page.warnings(self.values), [])
        bad = dict(self.values, start_at="15:30", auto_entry=True, confirm_order=True, market_hours_only=True,
                   use_top_stocks=False, use_impact=False, use_breadth=False, add_step_points=0)
        text = " ".join(self.page.warnings(bad))
        for part in ("not before Stop at", "All market checks", "no minimum move", "never asks for a key"):
            self.assertIn(part, text)
        self.assertIn("market-hours limit is OFF", " ".join(self.page.warnings(dict(self.values, market_hours_only=False))))
        self.assertIn("Both CE and PE", " ".join(self.page.warnings(dict(self.values, allow_ce=False, allow_pe=False))))

    def test_live_status_shows_rules_and_gates(self):
        from datetime import datetime
        from Rulebased_trading import trader
        decision = {"side": "CE", "checks": {"CE": [("Top 3 positive", True, "x"), ("Breadth", False, "12 up")], "PE": []},
                    "market_open": True, "top": [], "top_stocks": 3}
        monday = datetime(2026, 12, 14, 9, 40, tzinfo=trader.core.INDIA_TIME)
        html = self.page.live_status_html(decision, self.values, monday, 2)
        self.assertIn("Breadth", html)
        self.assertIn("orders start at 10:00", html)       # before Start at
        self.assertIn("2 of 5 used", html)
        later = datetime(2026, 12, 14, 11, 0, tzinfo=trader.core.INDIA_TIME)
        self.assertIn("10:00 to 15:30", self.page.live_status_html(decision, self.values, later, 5))
        self.assertIn("5 of 5 used", self.page.live_status_html(decision, self.values, later, 5))
        self.assertIn("waiting for data", self.page.live_status_html(None, self.values, later, 0))

    def test_presets_only_touch_known_rules(self):
        for values in self.page.PRESETS.values():
            self.assertTrue(set(values) <= set(self.values))


class RulesLogTests(unittest.TestCase):
    def test_changes_are_logged_in_india_time_and_listed_newest_first(self):
        from datetime import datetime
        from Rulebased_trading import rules_log
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(rules_log.recent(5, d), [])
            rules_log.log({"lots": (1, 2), "start_at": ("00:00", "10:00")}, d, datetime(2026, 12, 12, 21, 30, 5))
            rules_log.log({"max_orders": (3, 5)}, d, datetime(2026, 12, 12, 22, 0, 0))
            rows = rules_log.recent(5, d)
            self.assertEqual([r["rule"] for r in rows], ["max_orders", "start_at", "lots"])
            self.assertEqual((rows[0]["time"], rows[0]["old"], rows[0]["new"]), ("2026-12-12 22:00:00", "3", "5"))
            self.assertEqual(rules_log.log({"x": (1, 2)}, "/proc/nope/x"), 0)   # cannot write: no error, nothing blocked


class RulesTableTests(unittest.TestCase):
    def test_only_enabled_rules_and_unsaved_star(self):
        try:
            from NiceGUI_app import rules_tab
        except ImportError:
            self.skipTest("nicegui is not installed")
        from Rulebased_trading import config
        saved = config.Settings().__dict__ | {}
        on = dict(saved, use_top20=True, use_oi=False)
        html = rules_tab.rules_table(on, saved)
        self.assertIn("Top-20 contracts volume", html)
        self.assertIn("not saved yet", html)
        self.assertNotIn("OI (sellers)", html)
        self.assertIn("Switched off", html)
        self.assertNotIn("not saved yet", rules_tab.rules_table(saved, saved))

