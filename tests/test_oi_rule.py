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
