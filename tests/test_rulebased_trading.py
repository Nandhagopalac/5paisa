import tempfile
import time
import unittest
from datetime import date, datetime
from pathlib import Path

from Option_chain.synthetic_future import INDIA_TIME
from Rulebased_trading import config, rules, snapshot, trader


def rows(*pairs, start=36000):
    """Signal rows one second apart ending at start+len-1 (pairs = (ce, pe))."""
    out = []
    for i, (ce, pe) in enumerate(pairs):
        t = start + i
        out.append({"time": f"{t // 3600:02d}:{t % 3600 // 60:02d}:{t % 60:02d}", "spot": "25607.2",
                    "ce_signal": ce, "pe_signal": pe})
    return out


def snap(net=0.2, up=20, pcts=(0.5, 0.3, 0.1, -0.2, -0.4)):
    return {"net_impact": net, "gainers": up, "losers": 50 - up,
            "top5": [{"sym": f"S{i}", "pct": p, "imp": 0.0} for i, p in enumerate(pcts)]}


class StreakTests(unittest.TestCase):
    def test_three_in_a_row(self):
        r = rows(("NO BUY", "NO BUY"), ("BUY", "NO BUY"), ("BUY", "NO BUY"), ("BUY", "NO BUY"))
        now = 36003
        self.assertEqual(rules.streak(r, "CE", now), 3)
        self.assertEqual(rules.streak(r, "PE", now), 0)
        self.assertEqual(rules.candidate_side(r, now), "CE")

    def test_two_is_not_enough_and_a_break_resets(self):
        r = rows(("BUY", "NO BUY"), ("BUY", "NO BUY"), ("NO BUY", "NO BUY"), ("BUY", "NO BUY"), ("BUY", "NO BUY"))
        self.assertLess(rules.streak(r, "CE", 36004), 3)

    def test_stale_or_gapped_rows_do_not_count(self):
        r = rows(("BUY", "NO BUY"), ("BUY", "NO BUY"), ("BUY", "NO BUY"))
        self.assertEqual(rules.streak(r, "CE", 36002 + 30), 0)           # dashboard stopped
        r[1]["time"] = "10:00:10"                                          # gap in the seconds
        self.assertLess(rules.streak(r, "CE", 36002), 3)

    def test_both_legs_is_ambiguous(self):
        r = rows(("BUY", "BUY"), ("BUY", "BUY"), ("BUY", "BUY"))
        self.assertIsNone(rules.candidate_side(r, 36002))


class StrikeTests(unittest.TestCase):
    def test_points_in_the_money(self):
        self.assertEqual(rules.itm_strike(25607.2, "CE", points=200), 25400)
        self.assertEqual(rules.itm_strike(25607.2, "PE", points=200), 25800)
        self.assertEqual(rules.itm_strike(25607.2, "CE", points=100), 25500)
        self.assertEqual(rules.itm_strike(25624.9, "PE", points=200), 25800)    # 25824.9 -> nearest 25800
        self.assertEqual(rules.itm_strike(25625.1, "PE", points=200), 25850)    # 25825.1 -> nearest 25850

    def test_itm_is_first_strike_inside(self):
        self.assertEqual(rules.itm_strike(25607.2, "CE"), 25600)
        self.assertEqual(rules.itm_strike(25607.2, "PE"), 25650)
        self.assertEqual(rules.itm_strike(25600, "CE"), 25550)    # exactly on a strike: one step inside
        self.assertEqual(rules.itm_strike(25600, "PE"), 25650)
        self.assertEqual(rules.itm_strike(25607.2, "CE", steps=2), 25550)


class RuleTests(unittest.TestCase):
    def ok(self, checks):
        return all(c.ok for c in checks)

    def test_ce_needs_everything(self):
        r = rows(("BUY", "NO BUY"), ("BUY", "NO BUY"), ("BUY", "NO BUY"))
        self.assertTrue(self.ok(rules.evaluate("CE", r, snap(), 36002)))
        self.assertFalse(self.ok(rules.evaluate("CE", r, snap(net=-0.1), 36002)))              # impact negative
        self.assertFalse(self.ok(rules.evaluate("CE", r, snap(up=15), 36002)))                 # needs MORE than 15
        self.assertFalse(self.ok(rules.evaluate("CE", r, snap(pcts=(0.5, -0.3, 0.1, 0, 0)), 36002)))  # top3 not all +
        self.assertFalse(self.ok(rules.evaluate("CE", r, None, 36002)))                        # no live data

    def test_pe_mirror(self):
        r = rows(("NO BUY", "BUY"), ("NO BUY", "BUY"), ("NO BUY", "BUY"))
        bearish = snap(net=-0.3, up=10, pcts=(-0.5, -0.3, -0.1, 0.2, 0.4))
        self.assertTrue(self.ok(rules.evaluate("PE", r, bearish, 36002)))
        self.assertFalse(self.ok(rules.evaluate("PE", r, snap(net=-0.3, up=16, pcts=(-1, -1, -1, 0, 0)), 36002)))


class ConfigTests(unittest.TestCase):
    def test_shipped_file_is_valid(self):
        # the file is yours to edit, so only check that it parses into valid settings
        self.assertIsInstance(config.load_settings(), config.Settings)

    def test_ticks_and_numbers(self):
        cfg = config.parse("rule,value,what\nuse_breadth,no,x\nallow_pe,YES,y\nallow_ce,no,z\nbuy_streak,5,\nlast_entry,14:45,")
        self.assertFalse(cfg.use_breadth)
        self.assertFalse(cfg.allow_ce)
        self.assertEqual((cfg.buy_streak, cfg.last_entry), (5, "14:45"))

    def test_excel_style_file(self):
        cfg = config.parse("\ufeffrule,value,what it does\r\nlots,2,\"two, lots\"\r\n\r\nbuy_streak,0,\r\n")
        self.assertEqual((cfg.lots, cfg.buy_streak), (2, 0))

    def test_bad_lines_fail_loudly(self):
        for bad in ("use_typo,yes", "buy_streak,three", "lots,0", "last_entry,25:99", "nonsense,1", "use_itm,maybe"):
            with self.assertRaises(ValueError, msg=bad):
                config.parse(bad)

    def test_unticked_rule_is_skipped_and_flow_continues(self):
        r = rows(("BUY", "NO BUY"), ("BUY", "NO BUY"), ("BUY", "NO BUY"))
        wrong = snap(net=-0.5, up=3, pcts=(-1, -1, -1, 0, 0))        # fails all three market rules for CE
        self.assertFalse(all(c.ok for c in rules.evaluate("CE", r, wrong, 36002)))
        off = config.Settings(use_top_stocks=False, use_impact=False, use_breadth=False)
        checks = rules.evaluate("CE", r, wrong, 36002, off)
        self.assertTrue(all(c.ok for c in checks))
        self.assertTrue(all("skipped" in c.detail for c in checks[2:]))
        self.assertTrue(all(c.ok for c in rules.evaluate("CE", r, None, 36002, off)))   # no snapshot needed

    def test_side_switched_off_and_streak_length(self):
        r = rows(("BUY", "NO BUY"), ("BUY", "NO BUY"), ("BUY", "NO BUY"))
        self.assertFalse(all(c.ok for c in rules.evaluate("CE", r, snap(), 36002, config.Settings(allow_ce=False))))
        self.assertFalse(all(c.ok for c in rules.evaluate("CE", r, snap(), 36002, config.Settings(buy_streak=4))))
        self.assertEqual(rules.candidate_side(r, 36002, need=4), None)

    def test_atm_when_itm_unticked(self):
        from tests.test_synthetic_future import make_contracts
        contracts = make_contracts()
        expiry = sorted(contracts["Expiry"].unique())[0]
        steps = config.Settings(itm_points=0)
        self.assertEqual(trader.pick_contract(contracts, expiry, "CE", 25367.5, steps)[0], 25350)   # ITM
        self.assertEqual(trader.pick_contract(contracts, expiry, "CE", 25367.5,
                                              config.Settings(use_itm=False))[0], 25350)
        self.assertEqual(trader.pick_contract(contracts, expiry, "PE", 25367.5, steps)[0], 25400)    # ITM above spot
        self.assertEqual(trader.pick_contract(contracts, expiry, "PE", 25367.5,
                                              config.Settings(use_itm=False))[0], 25350)      # ATM


class NoSignalModeTests(unittest.TestCase):
    def test_zero_streak_skips_the_signal(self):
        cfg = config.parse("buy_streak,0")
        self.assertEqual(cfg.buy_streak, 0)
        checks = rules.evaluate("CE", [], snap(), 36000, cfg)          # no signal rows at all
        self.assertTrue(all(c.ok for c in checks))
        self.assertIn("skipped", checks[1].detail)

    def test_confirm_order_switch(self):
        self.assertTrue(config.parse("buy_streak,1").confirm_order)
        self.assertFalse(config.parse("confirm_order,no").confirm_order)

    def test_market_side(self):
        self.assertEqual(rules.market_side(snap(net=0.1)), "CE")
        self.assertEqual(rules.market_side(snap(net=-0.1)), "PE")
        self.assertEqual(rules.market_side(snap(net=0, up=20)), "CE")
        self.assertEqual(rules.market_side(snap(net=0, up=10)), "PE")
        self.assertIsNone(rules.market_side(None))

    def test_trader_places_one_paper_entry_with_zero_streak(self):
        import types
        calls = []
        saved = (trader.execute, trader.press_key, trader.log_trade, trader.load_current_settings,
                 trader.read_snapshot, trader.read_signal_rows, trader.time.sleep,
                 trader.latest_logged_spot, trader.core.load_contracts)
        try:
            trader.execute = lambda cmd, env, cwd: (calls.append(cmd), (0, ""))[1]
            trader.press_key = lambda prompt: True
            trader.log_trade = lambda *a, **k: None
            cfg = config.parse("buy_streak,0")
            trader.load_current_settings = lambda e: (cfg, "")
            trader.read_signal_rows = lambda day, **k: []
            trader.read_snapshot = lambda *a, **k: (dict(snap(net=-0.2, up=10, pcts=(-1, -1, -1, 0, 0)), spot=25607.0), 0)
            trader.latest_logged_spot = lambda *a, **k: None          # spot must come from the snapshot
            trader.time.sleep = lambda s: None
            args = types.SimpleNamespace(live=False, expiry=None)
            trader.core.load_contracts = lambda: __import__("tests.test_synthetic_future", fromlist=["x"]).make_contracts()
            trader.run(args)
        finally:
            (trader.execute, trader.press_key, trader.log_trade, trader.load_current_settings,
             trader.read_snapshot, trader.read_signal_rows, trader.time.sleep,
             trader.latest_logged_spot, trader.core.load_contracts) = saved
        self.assertEqual(len(calls), 1)
        self.assertNotIn("--confirm", calls[0])                  # paper = dry run
        self.assertEqual(calls[0][calls[0].index("--scripcode") + 1], "258002")  # PE 25800 = spot 25607 + 200 points


class PlumbingTests(unittest.TestCase):
    def test_snapshot_age(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "s.json"
            snapshot.write_snapshot({"ts": time.time(), "x": 1}, path)
            self.assertEqual(snapshot.read_snapshot(path)[0]["x"], 1)
            self.assertIsNone(snapshot.read_snapshot(path, now=time.time() + 60)[0])
            self.assertIsNone(snapshot.read_snapshot(Path(folder) / "missing.json")[0])

    def test_order_command_is_dry_unless_live(self):
        paper = trader.order_command(12345)
        live = trader.order_command(12345, live=True)
        self.assertNotIn("--confirm", paper)
        self.assertIn("--confirm", live)
        self.assertEqual(live[live.index("--qty") + 1], "65")
        self.assertEqual(live[live.index("--side") + 1], "B")
        self.assertEqual(live[live.index("--exchtype") + 1], "D")

    def test_reads_signal_tail(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "nifty_intrinsic_signals_2026-11-27.csv").write_text(
                ",".join(trader.SIGNAL_COLUMNS) + "\n"
                + "\n".join(f"10:00:0{i},25600,25600,1,1,0,0,BUY,NO BUY,1,1" for i in range(5)) + "\n")
            got = trader.read_signal_rows("2026-11-27", count=3, directory=folder)
            self.assertEqual([r["time"] for r in got], ["10:00:02", "10:00:03", "10:00:04"])

    def test_market_hours_switch(self):
        sat = datetime(2026, 11, 28, 10, 0, tzinfo=INDIA_TIME)
        self.assertFalse(trader.entry_allowed_now(sat, "15:15")[0])
        self.assertTrue(trader.entry_allowed_now(sat, "15:15", hours_only=False)[0])
        self.assertTrue(config.parse("market_hours_only,yes").market_hours_only)
        self.assertFalse(config.parse("market_hours_only,no").market_hours_only)
        self.assertTrue(config.load_settings().market_hours_only or True)  # shipped file parses

    def test_entry_window(self):
        tue = datetime(2026, 12, 1, 10, 0, tzinfo=INDIA_TIME)
        self.assertTrue(trader.entry_allowed_now(tue, "15:15")[0])
        self.assertFalse(trader.entry_allowed_now(tue.replace(hour=15, minute=20), "15:15")[0])
        self.assertFalse(trader.entry_allowed_now(tue.replace(day=28, month=11), "15:15")[0])  # Saturday


if __name__ == "__main__":
    unittest.main()
