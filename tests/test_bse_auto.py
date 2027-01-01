import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path

from kite import client
from kite.bse import auto as bse_auto
from kite.bse import auto as bse_bot
from NiceGUI_app import bse_rules

INSTR = [{"name": "SENSEX", "instrument_type": t, "segment": "BFO-OPT", "strike": str(k), "expiry": e,
          "tradingsymbol": f"SENSEX{e[2:4]}{k}{t}", "lot_size": "20"}
         for t in ("CE", "PE") for k in (84500, 85000, 85500) for e in ("2026-12-24", "2026-12-31")]


class FakeRules:
    def __init__(self, on=True):
        self.use_bse = on


class FakeKite:
    day_open = 86000.0   # the Sensex (85012) is below today's open by default

    def __init__(self, fail=None):
        self.orders, self.fail = [], fail

    def day_quote(self, symbol, exchange="NFO"):
        return 85012.0, self.day_open

    def instruments(self, exchange="NFO"):
        return INSTR

    def ltp(self, symbol, exchange="NFO"):
        return 85012.0 if symbol == "SENSEX" else 310.5

    def place_order(self, symbol, qty, order_type, price, intraday, exchange="NFO", tag="x", **kw):
        if self.fail:
            raise client.KiteError(self.fail)
        self.orders.append((symbol, qty, order_type, intraday, exchange))
        return "123"


def rows(pcts):
    syms = ["RELIANCE", "HDFCBANK", "BHARTIARTL", "ICICIBANK", "SBIN", "TCS"]
    sector = {"RELIANCE": "Oil, Gas & Consumable Fuels", "HDFCBANK": "Financial Services", "BHARTIARTL": "Telecommunication",
              "ICICIBANK": "Financial Services", "SBIN": "Financial Services", "TCS": "Information Technology"}
    return [{"sym": s, "wt": 5.0, "ltp": 100.0, "pct": p, "imp": p / 10, "sector": sector[s]} for s, p in zip(syms, pcts)]


class BseAutoTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.feed, self.state = self.dir / "feed.json", self.dir / "state.json"
        self.cfg_path = self.dir / "cfg.json"
        self._orig = bse_rules.PATH
        bse_rules.PATH = self.cfg_path
        self._candle_default = bse_rules.DEFAULTS["use_candle"]
        self._high_default = bse_rules.DEFAULTS["use_candle_high"]
        bse_rules.DEFAULTS["use_candle"] = bse_rules.DEFAULTS["use_candle_high"] = False   # the candle rules have their own tests
        self.now = datetime(2026, 12, 24, 11, 0, 0, tzinfo=bse_auto.INDIA)
        self.stamp = 1000.0

    def tearDown(self):
        bse_rules.PATH = self._orig
        bse_rules.DEFAULTS["use_candle"] = self._candle_default
        bse_rules.DEFAULTS["use_candle_high"] = self._high_default

    def write_feed(self, pcts, ts=None, market_open=True):
        self.feed.write_text(json.dumps({"ts": self.stamp if ts is None else ts, "market_open": market_open, "rows": rows(pcts)}))

    def bot(self, kite=None, on=True, practice=False):
        self.kite = kite or FakeKite()
        return bse_auto.BseTrader(self.kite, INSTR, practice=practice, feed=self.feed, state_path=self.state,
                                  rules_loader=lambda: FakeRules(on), say=lambda line: None, journal_dir=self.dir)

    def looks(self, bot, n, now=None):
        out = None
        for _ in range(n):
            out = bot.step(now or self.now, self.stamp)
        return out

    DOWN = [-0.9, -0.8, -0.7, -0.1, -0.2, -0.1]

    def test_three_looks_then_one_put_order_in_the_money(self):
        self.write_feed(self.DOWN)
        bot = self.bot()
        self.assertIn("confirming (2/3)", self.looks(bot, 2))
        self.assertIn("ORDER SENT", bot.step(self.now, self.stamp))
        # spot 85012 -> ATM 85000, PE 500 ITM = 85500, nearest expiry 24 Dec, 1 lot = 20
        self.assertEqual(self.kite.orders, [("SENSEX2685500PE", 20, "MARKET", True, "BFO")])

    def test_the_table_is_printed_again_right_after_every_rules_change(self):
        self.write_feed(self.DOWN)
        lines = []
        bot = self.bot()
        bot.say = lines.append
        bot.step(self.now, self.stamp)
        bot.show_settings(bse_rules.load(), self.now)
        before = sum("CONDITIONS CHANGED" in line for line in lines)
        original = bse_rules.PATH.read_text() if bse_rules.PATH.exists() else "{}"
        bse_rules.PATH.write_text(json.dumps({"candle_minutes": 7, "use_candle": True}))
        try:
            bot.step(self.now, self.stamp)
        finally:
            bse_rules.PATH.write_text(original)
        text = "\n".join(lines)
        self.assertIn("Rules changed at", text)
        self.assertEqual(sum("CONDITIONS CHANGED" in line for line in lines), before + 1)
        self.assertIn("7-min candle", text)

    def test_one_table_holds_every_condition_with_yes_or_no(self):
        self.write_feed(self.DOWN)
        lines = []
        bot = self.bot()
        bot.say = lines.append
        bot.step(self.now, self.stamp)
        table = next(line for line in lines if "CONDITIONS CHANGED" in line)
        for label in ("Automatic entry", "Time window", "Orders today", "Gap since last entry", "Live Sensex prices", "Direction", "agree"):
            row = next((r for r in table.splitlines() if label in r), "")
            self.assertRegex(row, r"\| +(YES|NO) \| +(YES|NO) \|", label)

    def test_no_new_entry_after_the_daily_loss_limit_was_hit(self):
        from kite import stoploss
        self.write_feed(self.DOWN)
        bot = self.bot()
        stoploss.write_latch("2026-12-24", -1200, 1000, "10:30:00", bot.loss_path)
        out = self.looks(bot, 5)
        self.assertIn("daily loss limit hit at 10:30:00", out)
        self.assertEqual(self.kite.orders, [])

    def test_the_journal_row_has_the_checks_the_switched_off_rules_and_the_settings(self):
        from Rulebased_trading import journal
        self.write_feed(self.DOWN)
        bot = self.bot()
        self.looks(bot, 3)
        row = dict(journal.connect(self.dir).execute("SELECT * FROM trades").fetchone())
        ctx = journal.context_of(row)
        self.assertEqual(journal.kind_of(row), "rule-auto")
        self.assertTrue(journal.is_rule(row))
        self.assertEqual(row["broker"], "Zerodha")
        self.assertTrue(ctx["checks"] and all({"name", "ok", "detail"} <= set(c) for c in ctx["checks"]))
        off_by_default = [k for k in ("use_spot_open", "use_open_gap", "use_candle", "use_candle_high") if not bse_rules.DEFAULTS[k]]
        self.assertEqual(len(ctx["switched_off"]) >= len(off_by_default), True)
        from NiceGUI_app import journal_tab
        page = journal_tab.context_html(row)
        self.assertIn("✓", page)
        if ctx["switched_off"]:
            self.assertIn("switched OFF", page)
        self.assertIn("Stop loss", ctx["reason"])
        self.assertIn("max loss", ctx["reason"])
        for key in ("sl_points", "sl_target", "max_loss", "use_spot_open"):
            self.assertIn(key, ctx["settings"])
        self.assertIn("Zerodha answer not read yet", journal.status_of(row))

    def test_no_new_entry_after_the_daily_profit_target_even_with_many_orders_allowed(self):
        from kite import stoploss
        self.write_feed(self.DOWN)
        bot = self.bot()
        stoploss.write_latch("2026-12-24", 5200, 5000, "12:00:00", bot.loss_path.with_name("bse_max_profit_hit.json"))
        cfg = dict(bse_rules.load(), max_profit=5000, max_orders=100)
        bse_rules.save(cfg, bse_rules.PATH)
        out = self.looks(bot, 5)
        self.assertIn("daily profit target hit at 12:00:00", out)
        self.assertEqual(self.kite.orders, [])

    def test_nothing_when_bse_trading_is_off_or_prices_are_old_or_outside_the_window(self):
        self.write_feed(self.DOWN)
        self.assertIn("OFF", self.looks(self.bot(on=False), 5))
        self.write_feed(self.DOWN, ts=900.0)
        self.assertIn("old", self.looks(self.bot(), 5))
        self.write_feed(self.DOWN)
        early = self.now.replace(hour=9, minute=16)
        self.assertIn("outside the BSE window", self.looks(self.bot(), 5, early))
        self.assertIn("market closed", (self.write_feed(self.DOWN, market_open=False), self.looks(self.bot(), 1))[1])
        self.assertEqual(self.kite.orders, [])

    def test_max_orders_and_wait_between_entries(self):
        self.write_feed(self.DOWN)
        bse_rules.save(dict(bse_rules.DEFAULTS, max_orders=2, wait_minutes=1))
        bot = self.bot()
        self.looks(bot, 3)
        self.assertEqual(len(self.kite.orders), 1)
        self.assertIn("waiting 1 min", self.looks(bot, 3, self.now.replace(second=30)))
        later = self.now.replace(minute=2)
        self.looks(bot, 3, later)
        self.assertEqual(len(self.kite.orders), 2)
        self.assertIn("orders of today are used", self.looks(bot, 3, self.now.replace(minute=10)))
        self.assertEqual(len(self.kite.orders), 2)

    def test_a_failed_order_counts_and_is_never_retried(self):
        self.write_feed(self.DOWN)
        bot = self.bot(FakeKite(fail="Insufficient funds"))
        self.assertIn("ORDER FAILED", self.looks(bot, 3))
        self.assertEqual(bse_auto.load_state("2026-12-24", self.state)["count"], 1)

    def test_practice_sends_nothing_and_keeps_the_live_count_untouched(self):
        self.write_feed(self.DOWN)
        bot = self.bot(practice=True)
        self.assertIn("PRACTICE, not sent", self.looks(bot, 3))
        self.assertEqual(self.kite.orders, [])

    def test_flickering_signal_does_not_trade(self):
        bot = self.bot()
        for pcts in (self.DOWN, self.DOWN, [0.9, 0.8, 0.7, 0.1, 0.2, 0.1], self.DOWN, self.DOWN):
            self.write_feed(pcts)
            bot.step(self.now, self.stamp)
        self.assertEqual(self.kite.orders, [])

    def test_ce_and_pe_strikes_and_missing_contract(self):
        cfg = bse_rules.load(self.dir / "none.json")
        self.assertEqual(bse_auto.pick_contract(INSTR, "CE", 85012.0, cfg, date(2026, 12, 24))[2:3], (84500,))
        self.assertEqual(bse_auto.pick_contract(INSTR, "PE", 85012.0, cfg, date(2026, 12, 25))[3], date(2026, 12, 31))
        with self.assertRaises(client.KiteError):
            bse_auto.pick_contract(INSTR, "CE", 99000.0, cfg, date(2026, 12, 24))

    def test_order_settings_are_cleaned(self):
        self.cfg_path.write_text(json.dumps({"itm_points": 460, "lots": 0, "start_at": "9:5", "end_at": "15:10"}))
        cfg = bse_rules.load()
        self.assertEqual((cfg["itm_points"], cfg["lots"], cfg["start_at"], cfg["end_at"]), (500, 1, "09:20", "15:10"))

    def test_feed_reader(self):
        self.assertEqual(bse_auto.read_feed(self.dir / "missing.json", 1.0)[0], None)
        self.write_feed(self.DOWN)
        self.assertEqual(len(bse_auto.read_feed(self.feed, self.stamp)[0]), 6)


class FeedWriterTests(unittest.TestCase):
    def test_engine_writes_the_feed_only_for_live_open_market_prices(self):
        from types import SimpleNamespace
        import time as _t
        from NiceGUI_app import sensex_view
        try:
            from NiceGUI_app import engine
        except ImportError:
            self.skipTest("nicegui not installed")
        weights, _ = sensex_view.load_weights()
        stocks = [{"sym": s, "wt": 1.0, "ltp": 100.0, "pct": 0.5, "imp": 0.005} for s in weights]
        path = Path(tempfile.mkdtemp()) / "live_bse.json"
        orig = sensex_view.FEED_PATH
        sensex_view.FEED_PATH = path
        try:
            def fake(feed="websocket", asof=None, open_=True):
                return SimpleNamespace(feed=feed, stocks_asof=asof, ws_status="connected", _market=lambda now: (open_, "Open"))
            run = lambda e: engine.Engine._share_bse(e, None, stocks)
            for e, word in ((fake("demo"), "DEMO"), (fake(asof="24-Dec"), "SAVED"), (fake(open_=False), "closed")):
                run(e)
                data = json.loads(path.read_text())   # never prices, but the reason is written for the trader window
                self.assertEqual(data["rows"], [])
                self.assertIn(word, data["note"])
                rows_, why = bse_auto.read_feed(path)
                self.assertIsNone(rows_)
                self.assertIn(word, why)
                path.unlink()
            run(fake())
            self.assertEqual(len(json.loads(path.read_text())["rows"]), 30)
        finally:
            sensex_view.FEED_PATH = orig


class SameFolderTests(unittest.TestCase):
    def test_trader_reads_the_file_the_dashboard_writes_and_the_data_folder_is_the_projects(self):
        from NiceGUI_app import sensex_view
        self.assertEqual(bse_auto.FEED.resolve(), sensex_view.FEED_PATH.resolve())
        root = Path(__file__).resolve().parents[1]
        for path in (bse_auto.FEED, bse_auto.STATE, bse_auto.HISTORY_DIR):
            self.assertEqual(path.resolve().relative_to(root).parts[:2], ("data", "history"), path)


class ManualOrderTests(unittest.TestCase):
    def run_dialog(self, answers, kite):
        from kite.bse.manual_order import place_order as mo
        said, it = [], iter(answers)
        import unittest.mock as m
        class Dec24(date):   # the test expiries are in December 2026: pretend it is that week
            @classmethod
            def today(cls):
                return cls(2026, 12, 21)
        with m.patch.object(mo.journal, "record") as rec, m.patch.object(client, "date", Dec24):
            out = mo.run(kite, ask=lambda text, default=None: next(it) or (str(default) if default is not None else ""), say=said.append)
        return out, said, rec

    def test_sends_one_market_order_on_bfo_after_y(self):
        kite = FakeKite()
        out, said, rec = self.run_dialog(["PE", "", "2026-12-24", "2", "y", "y"], kite)
        self.assertEqual(out, "123")
        self.assertEqual(kite.orders, [("SENSEX2685000PE", 40, "MARKET", True, "BFO")])
        self.assertIn("40 qty (2 lot x 20)", " ".join(said))
        self.assertEqual(rec.call_args[0][0]["broker"], "Zerodha")

    def test_anything_but_y_sends_nothing(self):
        kite = FakeKite()
        out, said, rec = self.run_dialog(["CE", "85000", "2026-12-24", "1", "y", "n"], kite)
        self.assertIsNone(out)
        self.assertEqual(kite.orders, [])
        rec.assert_not_called()

    def test_a_refused_order_is_journalled_and_raised(self):
        with self.assertRaises(client.KiteError):
            self.run_dialog(["CE", "85000", "2026-12-24", "1", "y", "y"], FakeKite(fail="market closed"))


class TopSectorsTests(unittest.TestCase):
    CFG = dict(bse_rules.DEFAULTS, use_top_green=False, use_top_move=False, use_sensex_move=False, use_breadth=False,
               use_spot_open=False, use_open_gap=False)

    def check(self, side, pcts):
        return bse_rules.checks_for(side, rows(pcts), self.CFG)[0]

    def test_sectors_of_the_top_three_must_all_be_positive_for_ce(self):
        # RELIANCE oil, HDFCBANK financials (with ICICIBANK, SBIN), BHARTIARTL telecom
        self.assertTrue(self.check("CE", [0.1, 0.8, 0.7, 0.1, 0.1, 0.0])[1])
        # the stock is green but its sector (financials) is red because the other banks fall harder
        name, ok, detail = self.check("CE", [0.1, 0.2, 0.7, -2.0, -2.0, 0.0])
        self.assertFalse(ok)
        self.assertIn("Financial", detail)

    def test_negative_sectors_for_pe(self):
        self.assertTrue(self.check("PE", [-0.1, -0.8, -0.7, -0.1, -0.1, 0.0])[1])
        self.assertFalse(self.check("PE", [-0.1, -0.8, 0.7, -0.1, -0.1, 0.0])[1])

    def test_no_sector_data_fails(self):
        plain = [{k: v for k, v in r.items() if k != "sector"} for r in rows([0.5] * 6)]
        name, ok, detail = bse_rules.checks_for("CE", plain, self.CFG)[0]
        self.assertFalse(ok)
        self.assertEqual(detail, "no sector data")


class CandleTests(BseAutoTests):
    UP = [0.9, 0.8, 0.7, 0.1, 0.2, 0.1]

    def at(self, hour, minute, second=0):
        return datetime(2026, 12, 24, hour, minute, second, tzinfo=bse_auto.INDIA)

    def test_close_of_the_last_finished_candle(self):
        c = bse_bot.Candles()
        for minute, price in ((555, 100), (557, 101), (559, 102), (560, 103), (564, 104), (565, 105)):   # 09:15 ... 09:25
            c.add(self.at(minute // 60, minute % 60), price)
        self.assertIsNone(c.close(self.at(9, 17), 5))                    # still inside the first candle
        self.assertEqual(c.close(self.at(9, 21), 5), 102)                # 09:15-09:19 closed at the last price seen: 102
        self.assertEqual(c.close(self.at(9, 26), 5), 104)                # 09:20-09:24
        self.assertEqual(c.close(self.at(9, 26), 10), 104)               # 10-minute candles: 09:15-09:24
        self.assertIsNone(c.close(self.at(9, 21), 10))
        self.assertIsNone(c.close(datetime(2026, 12, 25, 9, 26, tzinfo=bse_auto.INDIA), 5))   # another day

    def test_ce_above_and_pe_below_the_last_candle_close(self):
        bse_rules.save(dict(bse_rules.DEFAULTS, use_candle=True, candle_minutes=5, use_spot_open=False, use_open_gap=False))
        for pcts, close, word in ((self.UP, 84900.0, "ORDER SENT"), (self.UP, 85100.0, "rules not met"),
                                  (self.DOWN, 85100.0, "ORDER SENT"), (self.DOWN, 84900.0, "rules not met")):
            self.write_feed(pcts)
            self.state.unlink(missing_ok=True)
            bot = self.bot()
            bot.candles.add(self.now.replace(minute=2), close)           # 11:02 -> the 11:00-11:04 candle... finished by 11:05
            now = self.now.replace(minute=6)
            out = None
            for _ in range(3):
                out = bot.step(now, self.stamp)
            self.assertIn(word, out, (pcts[0], close))

    def test_both_timeframes_must_agree(self):
        # 3-minute rule for timing, 15-minute rule for direction; the Sensex is 85012
        bse_rules.save(dict(bse_rules.DEFAULTS, use_candle=True, candle_minutes=3, use_candle_high=True, candle_high_minutes=15,
                            use_spot_open=False, use_open_gap=False))
        now = self.now.replace(hour=11, minute=33)      # last finished 3-min candle: 11:30-11:32; last finished 15-min: 11:15-11:29
        for pcts, small, big, word in ((self.UP, 84990.0, 84900.0, "ORDER SENT"),        # above both: CE
                                       (self.UP, 84990.0, 85100.0, "rules not met"),      # above the small, below the big: no CE
                                       (self.DOWN, 85100.0, 85200.0, "ORDER SENT"),       # below both: PE
                                       (self.DOWN, 85100.0, 84900.0, "rules not met")):   # below the small only: no PE
            self.write_feed(pcts)
            self.state.unlink(missing_ok=True)
            bot = self.bot()
            bot.candles.add(self.now.replace(hour=11, minute=28), big)     # the close of the 11:15-11:29 candle
            bot.candles.add(self.now.replace(hour=11, minute=31), small)   # the close of the 11:30-11:32 candle
            out = None
            for _ in range(3):
                out = bot.step(now, self.stamp)
            self.assertIn(word, out, (pcts[0], small, big))

    def test_no_finished_candle_yet_means_no_order(self):
        bse_rules.save(dict(bse_rules.DEFAULTS, use_candle=True, use_spot_open=False, use_open_gap=False))
        self.write_feed(self.DOWN)
        out = self.looks(self.bot(), 3)
        self.assertIn("no finished 5-min candle yet", out)
        self.assertEqual(self.kite.orders, [])

    def test_dashboard_line_leaves_the_candle_rule_out(self):
        names = [c[0] for c in bse_rules.checks_for("CE", rows(self.UP), dict(bse_rules.DEFAULTS, use_candle=True))]
        self.assertFalse(any("candle" in n for n in names))


class SpotVsOpenTests(BseAutoTests):
    UP = [0.9, 0.8, 0.7, 0.1, 0.2, 0.1]

    def run_three(self, pcts, kite):
        self.write_feed(pcts)
        bot = self.bot(kite)
        return self.looks(bot, 3)

    def test_spot_above_open_allows_the_call_and_blocks_the_put(self):
        kite = FakeKite()
        kite.day_open = 84000.0
        self.assertIn("ORDER SENT", self.run_three(self.UP, kite))
        kite2 = FakeKite()
        kite2.day_open = 84000.0
        self.assertIn("rules not met", self.run_three(self.DOWN, kite2))
        self.assertIn("not above today's open", self.run_three(self.DOWN, kite2))

    def test_spot_below_open_blocks_the_call_and_allows_the_put(self):
        kite = FakeKite()    # open 86000, spot 85012
        self.assertIn("rules not met", self.run_three(self.UP, kite))
        self.assertIn("ORDER SENT", self.run_three(self.DOWN, FakeKite()))

    def test_no_price_or_open_from_kite_means_no_order(self):
        class NoQuote(FakeKite):
            def day_quote(self, symbol, exchange="NFO"):
                raise client.KiteError("no price or open")
        out = self.run_three(self.DOWN, NoQuote())
        self.assertIn("not available", out)
        self.assertEqual(self.kite.orders, [])

    def test_gap_of_30_points_from_the_open(self):
        for day_open, pcts, word in ((84970.0, self.UP, "ORDER SENT"),    # 42 above the open: call
                                     (84990.0, self.UP, "rules not met"),  # only 22 above: not enough
                                     (85054.0, self.DOWN, "ORDER SENT"),   # 42 below: put
                                     (85030.0, self.DOWN, "rules not met")):  # only 18 below
            kite = FakeKite()
            kite.day_open = day_open
            self.state.unlink(missing_ok=True)
            self.assertIn(word, self.run_three(pcts, kite), day_open)

    def test_rule_switched_off_does_not_ask_kite(self):
        bse_rules.save(dict(bse_rules.DEFAULTS, use_spot_open=False, use_open_gap=False), self.cfg_path)
        class NoQuote(FakeKite):
            def day_quote(self, symbol, exchange="NFO"):
                raise AssertionError("must not be asked")
        self.assertIn("ORDER SENT", self.run_three(self.DOWN, NoQuote()))

    def test_the_dashboard_line_leaves_the_rule_out_without_an_index_price(self):
        names = [c[0] for c in bse_rules.checks_for("CE", rows(self.UP), bse_rules.DEFAULTS)]
        self.assertFalse(any("open" in n for n in names))
        names = [c[0] for c in bse_rules.checks_for("CE", rows(self.UP), bse_rules.DEFAULTS, {"ltp": 2, "open": 1})]
        self.assertTrue(any("above today's open" in n for n in names))


class NoMarketDataTests(BseAutoTests):
    def test_no_price_permission_sends_nothing_and_keeps_the_day_count(self):
        class NoData(FakeKite):
            def ltp(self, symbol, exchange="NFO"):
                raise client.KiteError("PermissionException: Insufficient permission for that call.")
        self.write_feed(self.DOWN)
        bot = self.bot(NoData())
        self.assertIn("NO order sent", self.looks(bot, 3))
        self.assertEqual(self.kite.orders, [])
        self.assertEqual(bse_auto.load_state("2026-12-24", self.state)["count"], 0)


class LockTests(unittest.TestCase):
    def test_second_trader_of_the_same_kind_is_refused_but_practice_is_separate(self):
        folder = Path(tempfile.mkdtemp())
        keep = list(bse_auto._LOCK)
        try:
            self.assertTrue(bse_auto.single_instance(False, folder))
            self.assertFalse(bse_auto.single_instance(False, folder))
            self.assertTrue(bse_auto.single_instance(True, folder))
            self.assertFalse(bse_auto.single_instance(True, folder))
        finally:
            for handle in bse_auto._LOCK[len(keep):]:
                handle.close()
            del bse_auto._LOCK[len(keep):]

    def test_a_lock_left_by_a_finished_program_does_not_block(self):
        folder = Path(tempfile.mkdtemp())
        keep = len(bse_auto._LOCK)
        self.assertTrue(bse_auto.single_instance(False, folder))
        bse_auto._LOCK.pop().close()        # the program ended: the lock is gone
        self.assertTrue(bse_auto.single_instance(False, folder))
        bse_auto._LOCK.pop().close()
        self.assertEqual(len(bse_auto._LOCK), keep)


class EverySettingIsUsedTests(unittest.TestCase):
    """The guard for 'whatever is on the Trading Rules page, the real trader uses it': a new setting added to bse_rules.DEFAULTS
    fails here until the trader (kite/bse/auto.py, kite/stoploss.py) really reads it."""

    SPOT = {"ltp": 85100.0, "open": 85000.0, "candle_close": 85050.0, "candle_close_high": 85020.0}

    def test_every_entry_rule_switch_adds_exactly_one_check_to_the_trader_and_its_table_row(self):
        from kite.bse import report
        switches = [k for k in bse_rules.DEFAULTS if k.startswith("use_")]
        self.assertGreaterEqual(len(switches), 9)
        for key in switches:
            only = {k: (False if k in switches else v) for k, v in bse_rules.DEFAULTS.items()}
            only[key] = True
            for side in ("CE", "PE"):
                checks = bse_rules.checks_for(side, rows([0.9, 0.8, 0.7, 0.1, 0.2, 0.1]), only, self.SPOT, need_spot=True)
                self.assertEqual(len(checks), 1, f"{key}: the trader does not check it ({side})")
            self.assertEqual(len(bse_rules.rule_names(only)), 1, f"{key}: missing in the trader window's table names")
            self.assertIn("<tr><td", bse_rules.table_html(only), f"{key}: missing in the rules table")
            self.assertTrue(any("ON:" in line for line in report.settings_lines(only)), f"{key}: missing in the trader's Settings list")

    def test_every_other_setting_is_read_by_the_trader_code(self):
        import re
        from pathlib import Path
        code = "".join(Path(f).read_text(encoding="utf-8") for f in ("kite/bse/auto.py", "kite/bse/report.py", "kite/stoploss.py",
                                                                   "NiceGUI_app/bse_rules.py"))
        code = code.replace(Path("NiceGUI_app/bse_rules.py").read_text(encoding="utf-8").split("def load")[0], "")   # not the defaults list itself
        for key in bse_rules.DEFAULTS:
            self.assertRegex(code, r'\["%s"\]' % re.escape(key), f"{key} is on the page but nothing reads it")
