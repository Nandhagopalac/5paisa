import time
import unittest

from Rulebased_trading import config, rules


def snap(ce, pe, **kw):
    base = {"net_impact": 0.2, "gainers": 20, "losers": 30, "top5": [{"sym": "A", "pct": 0.5, "imp": 0}] * 5}
    return dict(base, oi={"ce": ce, "pe": pe}, **kw)


ROWS = [{"time": "10:00:00", "spot": "25600", "strike": "25600", "ce": "100", "pe": "100",
         "ce_signal": "", "pe_signal": ""}]


class OiRuleTests(unittest.TestCase):
    def test_seller_view_put_oi_higher_allows_ce_call_oi_higher_allows_pe(self):
        put_heavy, call_heavy = 3.59e7, 3.32e7
        self.assertTrue(rules.oi_check("CE", {"ce": call_heavy, "pe": put_heavy}).ok)       # PE OI higher -> buy call
        self.assertFalse(rules.oi_check("PE", {"ce": call_heavy, "pe": put_heavy}).ok)
        self.assertTrue(rules.oi_check("PE", {"ce": put_heavy, "pe": call_heavy}).ok)       # CE OI higher -> buy put
        self.assertFalse(rules.oi_check("CE", {"ce": put_heavy, "pe": call_heavy}).ok)
        self.assertFalse(rules.oi_check("CE", {"ce": 5e6, "pe": 5e6}).ok)                     # equal: no bias, no entry
        self.assertIn("gap +27.00 L", rules.oi_check("CE", {"ce": 3.32e7, "pe": 3.59e7}).detail)

    def test_minimum_gap_in_lakh(self):
        oi = {"ce": 3.32e7, "pe": 3.59e7}       # gap = 27 L
        self.assertTrue(rules.oi_check("CE", oi, 26).ok)
        self.assertFalse(rules.oi_check("CE", oi, 27).ok)   # must be MORE than the minimum
        self.assertIn("needs more than 30 L", rules.oi_check("CE", oi, 30).detail)

    def test_missing_oi_blocks_and_says_why(self):
        for oi in (None, {}, {"ce": "x", "pe": 1}):
            check = rules.oi_check("CE", oi)
            self.assertFalse(check.ok)
            self.assertIn("no OI data", check.detail)

    def test_rule_is_off_by_default_and_changes_nothing(self):
        cfg = config.Settings()
        self.assertFalse(cfg.use_oi)
        names = [c.name for c in rules.evaluate("CE", ROWS, snap(1e7, 9e7), 36001, cfg)]
        self.assertFalse(any(n.startswith("OI") for n in names))
        no_oi = {k: v for k, v in snap(0, 0).items() if k != "oi"}
        self.assertTrue(all(c.ok for c in rules.evaluate("CE", ROWS, no_oi, 36001, cfg)))

    def test_rule_added_to_every_entry_check_when_on(self):
        cfg = config.Settings(use_oi=True, top_stocks=3)
        ce = rules.evaluate("CE", ROWS, snap(1e7, 9e7), 36001, cfg)
        self.assertEqual(ce[-1].name, "OI: PE OI above CE OI (put writers dominate)")
        self.assertTrue(all(c.ok for c in ce))
        against = rules.evaluate("CE", ROWS, snap(9e7, 1e7), 36001, cfg)
        self.assertEqual([c.name for c in against if not c.ok], ["OI: PE OI above CE OI (put writers dominate)"])
        gone = rules.evaluate("CE", ROWS, {k: v for k, v in snap(1, 2).items() if k != "oi"}, 36001, cfg)
        self.assertFalse(gone[-1].ok)
        # with only the OI rule on and no snapshot at all, the missing data must block (never pass)
        only = config.Settings(use_oi=True, use_top_stocks=False, use_impact=False, use_breadth=False)
        self.assertFalse(all(c.ok for c in rules.evaluate("CE", ROWS, None, 36001, only)))

    def test_settings_file(self):
        cfg = config.parse("use_oi,yes\noi_min_diff_lakh,5")
        self.assertEqual((cfg.use_oi, cfg.oi_min_diff_lakh), (True, 5))
        with self.assertRaises(ValueError):
            config.parse("oi_min_diff_lakh,-1")
        with self.assertRaises(ValueError):
            config.parse("use_oi,maybe")


class EngineOiTests(unittest.TestCase):
    def test_engine_gives_the_rule_a_fresh_cumulative_oi_only(self):
        try:
            from NiceGUI_app.engine import Engine
        except ImportError:
            self.skipTest("nicegui not installed")
        engine = Engine.__new__(Engine)
        oi = {"available": True, "ce": 3.32e7, "pe": 3.59e7, "strikes": [25750, 25800, 26050]}
        engine._panel = {"data": {"oi": oi}, "at": time.time()}
        self.assertEqual(engine._oi_for_rules(), {"ce": 3.32e7, "pe": 3.59e7, "strikes": [25750, 26050]})
        engine._panel = {"data": {"oi": oi}, "at": time.time() - 30}       # old: not used
        self.assertIsNone(engine._oi_for_rules())
        engine._panel = {"data": {"oi": dict(oi, available=False)}, "at": time.time()}
        self.assertIsNone(engine._oi_for_rules())
        engine._panel = {"data": None}
        self.assertIsNone(engine._oi_for_rules())


if __name__ == "__main__":
    unittest.main()


class Top20AndSyntheticOpenTests(unittest.TestCase):
    def test_top20(self):
        self.assertTrue(rules.top20_check("CE", {"ce": 10, "pe": 5}).ok)
        self.assertFalse(rules.top20_check("PE", {"ce": 10, "pe": 5}).ok)
        self.assertTrue(rules.top20_check("PE", {"ce": 5, "pe": 10}).ok)
        self.assertFalse(rules.top20_check("CE", {"ce": 5, "pe": 5}).ok)
        self.assertFalse(rules.top20_check("CE", None).ok)

    def test_synthetic_future_against_open(self):
        self.assertTrue(rules.sf_open_check("CE", 25707, 25600).ok)
        self.assertFalse(rules.sf_open_check("PE", 25707, 25600).ok)
        self.assertTrue(rules.sf_open_check("PE", 25500, 25600).ok)
        self.assertFalse(rules.sf_open_check("CE", 25600, 25600).ok)
        self.assertFalse(rules.sf_open_check("CE", 25700, None).ok)

    def test_off_by_default_and_on_in_evaluate(self):
        snap = {"top5": [{"sym": "A", "pct": 1}] * 5, "net_impact": 1, "gainers": 30, "losers": 20,
                "top20": {"ce": 1, "pe": 2}, "sf": 25700.0, "day_open": 25600.0}
        names = lambda cfg: [c.name for c in rules.evaluate("CE", [], snap, 0, cfg)]
        self.assertFalse(any("Top-20" in n or "Synthetic" in n for n in names(config.Settings())))
        cfg = config.Settings(use_top20=True, use_sf_open=True)
        got = {c.name: c.ok for c in rules.evaluate("CE", [], snap, 0, cfg)}
        self.assertFalse(got["Top-20 contracts: CE volume above PE"])
        self.assertTrue(got["Synthetic future above its day-open value"])
        self.assertEqual(config.parse("use_top20,yes\nuse_sf_open,yes").use_sf_open, True)

    def test_late_start_is_said(self):
        c = rules.sf_open_check("CE", 25700, 25600, "11:02:00")
        self.assertTrue(c.ok)
        self.assertIn("started late", c.detail)
        self.assertNotIn("late", rules.sf_open_check("CE", 25700, 25600, "09:15:03").detail)


class TinkTests(unittest.TestCase):
    def test_tink_never_raises(self):
        from Rulebased_trading import trader
        trader.tink()
        time.sleep(0.3)


class StrikeDirectionTests(unittest.TestCase):
    def test_ce_blocked_after_a_step_down_and_pe_after_a_step_up(self):
        self.assertTrue(rules.strike_dir_check("CE", 1).ok)
        self.assertFalse(rules.strike_dir_check("CE", -1).ok)
        self.assertTrue(rules.strike_dir_check("PE", -1).ok)
        self.assertFalse(rules.strike_dir_check("PE", 1).ok)

    def test_before_the_first_step_both_sides_are_allowed(self):
        self.assertTrue(rules.strike_dir_check("CE", 0).ok)
        self.assertTrue(rules.strike_dir_check("PE", 0).ok)

    def test_missing_data_fails_closed(self):
        self.assertFalse(rules.strike_dir_check("CE", None).ok)

    def test_rule_is_off_by_default_and_judged_when_on(self):
        self.assertFalse(config.Settings().use_strike_dir)
        self.assertTrue(config.parse("use_strike_dir,yes").use_strike_dir)
        cfg = config.Settings(use_strike_dir=True, use_top_stocks=False, use_impact=False, use_breadth=False)
        names = lambda d: {c.name: c.ok for c in rules.evaluate("CE", [], {"strike_dir": d}, 0, cfg)}
        self.assertFalse(names(-1)["Strike direction: last step up (CE)"])
        self.assertTrue(names(1)["Strike direction: last step up (CE)"])
        off = rules.evaluate("CE", [], {"strike_dir": -1}, 0, config.Settings(use_top_stocks=False, use_impact=False, use_breadth=False))
        self.assertFalse(any("Strike direction" in c.name for c in off))


class Top5MoveTests(unittest.TestCase):
    TOP5 = [{"sym": "SBIN", "pct": 2.70}, {"sym": "BHARTIARTL", "pct": -1.75}, {"sym": "RELIANCE", "pct": 0.16}]

    def test_one_big_mover_is_enough_for_each_side(self):
        self.assertTrue(rules.top5_move_check("CE", self.TOP5).ok)
        self.assertTrue(rules.top5_move_check("PE", self.TOP5).ok)
        quiet = [{"sym": "A", "pct": 0.9}, {"sym": "B", "pct": -0.9}]
        self.assertFalse(rules.top5_move_check("CE", quiet).ok)
        self.assertFalse(rules.top5_move_check("PE", quiet).ok)

    def test_exactly_one_percent_does_not_count_and_the_sides_are_separate(self):
        edge = [{"sym": "A", "pct": 1.0}, {"sym": "B", "pct": -1.0}]
        self.assertFalse(rules.top5_move_check("CE", edge).ok)
        self.assertFalse(rules.top5_move_check("PE", edge).ok)
        only_up = [{"sym": "A", "pct": 1.2}]
        self.assertTrue(rules.top5_move_check("CE", only_up).ok)
        self.assertFalse(rules.top5_move_check("PE", only_up).ok)

    def test_missing_data_fails_closed(self):
        self.assertFalse(rules.top5_move_check("CE", None).ok)
        self.assertFalse(rules.top5_move_check("CE", [{"x": 1}]).ok)

    def test_off_by_default_and_judged_when_on(self):
        self.assertFalse(config.Settings().use_top5_move)
        self.assertTrue(config.parse("use_top5_move,yes").use_top5_move)
        cfg = config.Settings(use_top5_move=True, use_top_stocks=False, use_impact=False, use_breadth=False)
        checks = rules.evaluate("PE", [], {"top5": self.TOP5}, 0, cfg)
        self.assertTrue(next(c for c in checks if "top-5 stock" in c.name).ok)
        off = rules.evaluate("PE", [], {"top5": self.TOP5}, 0, config.Settings(use_top_stocks=False, use_impact=False, use_breadth=False))
        self.assertFalse(any("top-5 stock" in c.name for c in off))


class SectorsRuleTests(unittest.TestCase):
    MIXED = {"up": 9, "down": 5, "total": 15}

    def test_ce_needs_enough_sectors_up_and_pe_enough_down(self):
        self.assertTrue(rules.sectors_check("CE", self.MIXED, 8).ok)
        self.assertFalse(rules.sectors_check("PE", self.MIXED, 8).ok)
        self.assertTrue(rules.sectors_check("PE", {"up": 3, "down": 12, "total": 15}, 8).ok)
        self.assertTrue(rules.sectors_check("CE", self.MIXED, 9).ok)          # exactly the minimum counts
        self.assertFalse(rules.sectors_check("CE", self.MIXED, 10).ok)
        self.assertIn("9 up · 5 down of 15 sectors", rules.sectors_check("CE", self.MIXED, 8).detail)

    def test_missing_data_fails_closed(self):
        self.assertFalse(rules.sectors_check("CE", None, 8).ok)
        self.assertFalse(rules.sectors_check("PE", {"up": 1}, 8).ok)

    def test_off_by_default_and_judged_when_on(self):
        self.assertFalse(config.Settings().use_sectors)
        self.assertEqual(config.Settings().sectors_min, 8)
        cfg = config.parse("use_sectors,yes\nsectors_min,10")
        self.assertTrue(cfg.use_sectors)
        self.assertEqual(cfg.sectors_min, 10)
        on = config.Settings(use_sectors=True, sectors_min=8, use_top_stocks=False, use_impact=False, use_breadth=False)
        checks = rules.evaluate("CE", [], {"sectors": self.MIXED}, 0, on)
        self.assertTrue(next(c for c in checks if c.name.startswith("Sectors")).ok)
        off = rules.evaluate("CE", [], {"sectors": self.MIXED}, 0, config.Settings(use_top_stocks=False, use_impact=False, use_breadth=False))
        self.assertFalse(any(c.name.startswith("Sectors") for c in off))


class SectorCountTests(unittest.TestCase):
    def test_engine_counts_the_sector_headings(self):
        try:
            from NiceGUI_app.engine import Engine
        except ImportError:
            self.skipTest("nicegui is not installed here")
        engine = Engine.__new__(Engine)
        engine._sector_map = {"A": "Banks", "B": "Banks", "C": "IT", "D": "Auto", "E": "Metals"}
        rows = [{"sym": "A", "wt": 5.0, "pct": 1.0, "imp": 0.05}, {"sym": "B", "wt": 5.0, "pct": 3.0, "imp": 0.15},
                {"sym": "C", "wt": 4.0, "pct": -2.0, "imp": -0.08}, {"sym": "D", "wt": 3.0, "pct": 0.0, "imp": 0.0},
                {"sym": "E", "wt": 2.0, "pct": -1.0, "imp": -0.02}, {"sym": "Z", "wt": 1.0, "pct": 9.0, "imp": 0.09}]
        self.assertEqual(engine._sector_counts(rows), {"up": 1, "down": 2, "total": 4})   # Banks up; IT, Metals down; Auto flat; "Other" left out


class WsVolumeRuleTests(unittest.TestCase):
    def test_each_side_needs_its_own_volume_ahead(self):
        data = {"ce": 1_000_000.0, "pe": 1_800_000.0}
        self.assertFalse(rules.ws_volume_check("CE", data).ok)
        self.assertTrue(rules.ws_volume_check("PE", data).ok)
        self.assertTrue(rules.ws_volume_check("CE", {"ce": 5.0, "pe": 4.0}).ok)
        tie = {"ce": 7.0, "pe": 7.0}
        self.assertFalse(rules.ws_volume_check("CE", tie).ok)
        self.assertFalse(rules.ws_volume_check("PE", tie).ok)

    def test_missing_data_fails_closed(self):
        for bad in (None, {}, {"ce": "x", "pe": 1}):
            self.assertFalse(rules.ws_volume_check("CE", bad).ok)
            self.assertFalse(rules.ws_volume_check("PE", bad).ok)

    def test_off_by_default_and_judged_when_on(self):
        self.assertFalse(config.Settings().use_ws_volume)
        self.assertTrue(config.parse("use_ws_volume,yes").use_ws_volume)
        cfg = config.Settings(use_ws_volume=True, use_top_stocks=False, use_impact=False, use_breadth=False)
        snap = {"ws_volume": {"ce": 1.0, "pe": 3.0}}
        self.assertTrue(next(c for c in rules.evaluate("PE", [], snap, 0, cfg) if "WebSocket volume" in c.name).ok)
        self.assertFalse(next(c for c in rules.evaluate("CE", [], snap, 0, cfg) if "WebSocket volume" in c.name).ok)
        self.assertFalse(rules.evaluate("PE", [], None, 0, cfg)[-1].ok)    # no dashboard data at all: nothing passes
        off = rules.evaluate("PE", [], snap, 0, config.Settings(use_top_stocks=False, use_impact=False, use_breadth=False))
        self.assertFalse(any("WebSocket volume" in c.name for c in off))

    def test_latest_is_the_chart_point_and_goes_stale(self):
        from NiceGUI_app import ws_volume
        ws_volume._rolling.clear()
        self.assertIsNone(ws_volume.latest(now=100.0))
        ws_volume._rolling.append((100.0, 5.0, 9.0))
        self.assertEqual(ws_volume.latest(now=105.0), {"ce": 5.0, "pe": 9.0})
        self.assertIsNone(ws_volume.latest(now=120.0))
        ws_volume._rolling.clear()
