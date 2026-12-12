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
        automatic_trader_only = {"auto_entry", "auto_gap_seconds", "add_step_points", "start_at"}   # drawn by the NiceGUI page only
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
