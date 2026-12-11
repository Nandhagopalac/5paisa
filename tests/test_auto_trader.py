import dataclasses
import unittest

from Rulebased_trading import auto, config, hotkey


def settings(**kw):
    return dataclasses.replace(config.Settings(), **kw)


class DecideTests(unittest.TestCase):
    ready = hotkey.State(side="CE")

    def test_sends_only_when_everything_allows(self):
        cfg = settings(auto_entry=True, max_orders=2, auto_gap_seconds=60)
        self.assertEqual(auto.decide(cfg, self.ready, 0, 999), (True, ""))

    def test_off_by_default(self):
        send, why = auto.decide(settings(), self.ready, 0, 999)
        self.assertFalse(send)
        self.assertIn("OFF", why)

    def test_a_failing_rule_or_max_orders_or_the_gap_blocks(self):
        cfg = settings(auto_entry=True, max_orders=2, auto_gap_seconds=60)
        blocked = hotkey.State(side="CE", blocked="rule not met: breadth")
        self.assertEqual(auto.decide(cfg, blocked, 0, 999), (False, "rule not met: breadth"))
        self.assertFalse(auto.decide(cfg, self.ready, 2, 999)[0])
        self.assertFalse(auto.decide(cfg, self.ready, 1, 10)[0])     # 10 s after the last order: too soon

    def test_market_hours_limit_is_forced_on(self):
        load = auto.forced_settings(lambda _e: (settings(market_hours_only=False), ""))
        self.assertTrue(load("")[0].market_hours_only)
        self.assertEqual(auto.forced_settings(lambda e: (None, "broken"))("")[0], None)


class SettingsTests(unittest.TestCase):
    def test_new_rules_parse_and_default_to_off(self):
        self.assertFalse(config.parse("").auto_entry)
        cfg = config.parse("auto_entry,yes\nauto_gap_seconds,30")
        self.assertTrue(cfg.auto_entry)
        self.assertEqual(cfg.auto_gap_seconds, 30)
        self.assertEqual(config.Settings().auto_gap_seconds, 1)       # one second unless you say otherwise
        self.assertEqual(config.parse("auto_gap_seconds,1").auto_gap_seconds, 1)
        with self.assertRaises(ValueError):
            config.parse("auto_gap_seconds,0")

    def test_the_shipped_rules_file_still_loads_with_auto_off(self):
        cfg = config.load_settings()
        self.assertFalse(cfg.auto_entry)


class ShowSettingsTests(unittest.TestCase):
    def test_settings_block_names_the_automatic_entry_state(self):
        import contextlib, io, datetime
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            auto.show_settings(settings(auto_entry=True), datetime.date(2026, 12, 15), "Rules changed - now")
        text = out.getvalue()
        self.assertIn("Rules changed - now", text)
        self.assertIn("Automatic entry: ON", text)
        self.assertNotIn("Confirmation", text)
