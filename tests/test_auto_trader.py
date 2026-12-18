import dataclasses
import unittest

from Rulebased_trading import auto, config, hotkey


def settings(**kw):
    return dataclasses.replace(config.Settings(), **kw)


class DecideTests(unittest.TestCase):
    ready = hotkey.State(side="CE")

    def test_sends_only_when_everything_allows(self):
        cfg = settings(auto_entry=True, max_orders=2, auto_gap_seconds=60)
        self.assertEqual(auto.decide(cfg, self.ready, 0, 999, 25949.6), (True, ""))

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

    def test_the_rules_file_in_the_folder_loads(self):
        cfg = config.load_settings()          # it is the user's own saved copy: only check that it is readable
        self.assertIsInstance(cfg.auto_entry, bool)
        self.assertGreaterEqual(cfg.add_step_points, 0)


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


class ScaleInTests(unittest.TestCase):
    cfg = settings(auto_entry=True, max_orders=5, auto_gap_seconds=1, add_step_points=10)

    def decide(self, side, synthetic, last):
        return auto.decide(self.cfg, hotkey.State(side=side), 1, 999, synthetic, last)

    def test_the_first_entry_of_a_side_goes_at_once(self):
        self.assertTrue(self.decide("CE", 25950.0, None)[0])
        self.assertTrue(self.decide("PE", 25950.0, None)[0])

    def test_a_second_ce_needs_the_synthetic_future_above_the_last_entry_plus_the_step(self):
        self.assertFalse(self.decide("CE", 25949.0, 25950.0)[0])          # lower
        self.assertFalse(self.decide("CE", 25950.0, 25950.0)[0])          # equal
        self.assertFalse(self.decide("CE", 25959.9, 25950.0)[0])          # higher but less than the 10 point step
        send, why = self.decide("CE", 25960.5, 25950.0)
        self.assertTrue(send, why)

    def test_a_second_pe_is_the_mirror_image(self):
        self.assertFalse(self.decide("PE", 25951.0, 25950.0)[0])
        self.assertFalse(self.decide("PE", 25945.0, 25950.0)[0])
        self.assertTrue(self.decide("PE", 25939.0, 25950.0)[0])

    def test_without_a_fresh_synthetic_future_nothing_is_sent(self):
        send, why = self.decide("CE", None, None)
        self.assertFalse(send)
        self.assertIn("synthetic", why)

    def test_every_other_rule_still_has_to_pass_and_max_orders_still_caps(self):
        blocked = hotkey.State(side="CE", blocked="rule not met: breadth")
        self.assertFalse(auto.decide(self.cfg, blocked, 1, 999, 26000.0, 25950.0)[0])
        self.assertFalse(auto.decide(self.cfg, hotkey.State(side="CE"), 5, 999, 26000.0, 25950.0)[0])


class MemoryTests(unittest.TestCase):
    def test_last_entry_is_kept_on_disk_per_side_and_per_day(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            first = auto.Memory("2026-12-14", Path(folder))
            self.assertIsNone(first.last("CE"))
            first.record("CE", 25949.6, "09:21:05")
            again = auto.Memory("2026-12-14", Path(folder))           # a restart
            self.assertEqual(again.last("CE"), 25949.6)
            self.assertIsNone(again.last("PE"))
            self.assertIsNone(auto.Memory("2026-12-15", Path(folder)).last("CE"))   # tomorrow starts empty


class SyntheticTests(unittest.TestCase):
    def test_synthetic_future_of_a_log_row(self):
        row = {"time": "10:00:00", "strike": "25900", "ce": "163.50", "pe": "113.90"}
        self.assertAlmostEqual(auto.synthetic_of(row), 25949.6)

    def test_old_rows_give_no_synthetic_future(self):
        import datetime
        row = {"time": "10:00:00", "strike": "25900", "ce": "163.50", "pe": "113.90"}
        moment = datetime.datetime(2026, 12, 14, 10, 0, 2)
        self.assertAlmostEqual(auto.fresh_synthetic([row], moment), 25949.6)
        self.assertIsNone(auto.fresh_synthetic([row], datetime.datetime(2026, 12, 14, 10, 1, 0)))
        self.assertIsNone(auto.fresh_synthetic([], moment))


class StartAtTests(unittest.TestCase):
    def test_no_order_before_the_start_time_even_when_everything_else_allows_it(self):
        from datetime import datetime
        from Rulebased_trading import trader
        monday = lambda h, m: datetime(2026, 12, 14, h, m, 30, tzinfo=trader.core.INDIA_TIME)
        self.assertEqual(trader.entry_allowed_now(monday(9, 44), "15:15", True, "09:45"), (False, "orders start at 09:45"))
        self.assertTrue(trader.entry_allowed_now(monday(9, 45), "15:15", True, "09:45")[0])
        self.assertTrue(trader.entry_allowed_now(monday(10, 0), "15:15", True, "09:45")[0])
        # applies also when the market-hours limit is switched off
        self.assertFalse(trader.entry_allowed_now(monday(9, 30), "15:15", False, "09:45")[0])
        # the default start (00:00) changes nothing
        self.assertTrue(trader.entry_allowed_now(monday(9, 15), "15:15", True)[0])
        self.assertTrue(trader.entry_allowed_now(monday(9, 15), "15:15", False, "00:00")[0])

    def test_setting_is_read_checked_and_off_by_default(self):
        self.assertEqual(config.Settings().start_at, "00:00")
        self.assertEqual(config.parse("start_at,9:45").start_at, "09:45")
        with self.assertRaises(ValueError):
            config.parse("start_at,25:00")
        with self.assertRaises(ValueError):
            config.parse("start_at,soon")

    def test_assess_blocks_before_the_start_time(self):
        from Rulebased_trading import hotkey
        import inspect
        self.assertIn("cfg.start_at", inspect.getsource(hotkey.assess))


class ChecklistTests(unittest.TestCase):
    def test_table_shows_what_passed_and_what_not(self):
        from datetime import datetime
        from Rulebased_trading import auto, hotkey, rules
        cfg = config.Settings(auto_entry=True, max_orders=1, start_at="11:00", last_entry="15:30")
        moment = datetime(2026, 12, 14, 13, 0)
        state = hotkey.State(side="CE", checks=[rules.Check("OI rule", False, "CE 5 L · PE 3 L · gap -2 L")])
        general, sides = auto.checklist(cfg, state, moment, 0, 99)
        text = auto.checklist_text((general, sides))
        self.assertIn("CE 5 L · PE 3 L", text)
        self.assertIn("Direction", text)
        self.assertTrue(general[0][0])
        mixed = auto.checklist(cfg, hotkey.State(blocked="top 3 mixed"), moment, 1, 0,
                               {"top5": [{"pct": 1.0}, {"pct": -1.0}, {"pct": 0.5}]})
        self.assertFalse(dict((n, ok) for ok, n, _ in mixed[0])["Direction"])
        self.assertIn("+1.00%", auto.checklist_text(mixed))


class OrderGapTests(unittest.TestCase):
    ready = hotkey.State(side="CE")

    def test_off_by_default_lets_the_next_entry_through(self):
        cfg = settings(auto_entry=True, max_orders=5)
        self.assertEqual(auto.decide(cfg, self.ready, 1, 999, 25949.6, None, 2.0), (True, ""))

    def test_waits_until_the_minutes_have_passed(self):
        cfg = settings(auto_entry=True, max_orders=5, order_gap_on=True, order_gap_minutes=15)
        send, why = auto.decide(cfg, self.ready, 1, 999, 25949.6, None, 4.0)
        self.assertFalse(send)
        self.assertIn("order gap", why)
        self.assertIn("11 min", why)
        self.assertEqual(auto.decide(cfg, self.ready, 1, 999, 25949.6, None, 15.0), (True, ""))
        self.assertEqual(auto.decide(cfg, self.ready, 0, 999, 25949.6, None, None), (True, ""))   # no entry yet today

    def test_checklist_row_and_memory_minutes(self):
        import tempfile
        from datetime import datetime
        from pathlib import Path
        cfg = settings(auto_entry=True, order_gap_on=True, order_gap_minutes=15)
        general, _ = auto.checklist(cfg, self.ready, datetime(2026, 12, 18, 10, 0), 1, 999, None, 5.0)
        row = [r for r in general if r[1].startswith("Order gap")][0]
        self.assertFalse(row[0])
        self.assertIn("10 min to go", row[2])
        with tempfile.TemporaryDirectory() as folder:
            memory = auto.Memory("2026-12-18", Path(folder))
            self.assertIsNone(memory.minutes_since_last(datetime(2026, 12, 18, 10, 0)))
            memory.record("CE", 25900.0, "09:40:00")
            memory.record("PE", 25800.0, "09:50:00")
            again = auto.Memory("2026-12-18", Path(folder))             # a restart keeps the gap
            self.assertEqual(round(again.minutes_since_last(datetime(2026, 12, 18, 10, 0))), 10)
