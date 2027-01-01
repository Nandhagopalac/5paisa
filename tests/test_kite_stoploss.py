import unittest
from datetime import datetime

from kite import client
from kite import stoploss

NOW = datetime(2026, 12, 31, 11, 0, tzinfo=stoploss.INDIA)
SYM = "SENSEX2710082500CE"
DEFAULTS = {"sl_enabled": True, "sl_points": 50, "sl_gap": 2, "sl_target": 100, "sl_trail": True}


class Fake:
    def __init__(self, qty=20, entry=200.0, ltp=200.0, orders=None):
        self.pos = [{"exchange": "BFO", "tradingsymbol": SYM, "quantity": qty, "average_price": entry, "product": "NRML",
                     "last_price": ltp}]
        self.price, self.book, self.sent, self.moved, self.cancelled, self.fail_place = ltp, list(orders or []), [], [], [], False
        self.support = None

    def positions(self):
        return [dict(p) for p in self.pos]

    def orders(self):
        return [dict(o) for o in self.book]

    def ltp(self, symbol, exchange="NFO"):
        return self.price

    def check_stop_support(self):
        return self.support

    def place_order(self, symbol, qty, order_type="MARKET", price=None, intraday=False, side="BUY", tag="fp",
                    exchange="NFO", product=None, trigger=None):
        if self.fail_place:
            raise client.KiteError("Insufficient margin")
        self.sent.append(dict(symbol=symbol, qty=qty, type=order_type, price=price, trigger=trigger, side=side, tag=tag,
                              exchange=exchange, product=product))
        if order_type == "SL":
            self.book.append({"order_id": "S1", "status": "TRIGGER PENDING", "tradingsymbol": symbol, "transaction_type": side,
                              "order_type": "SL", "quantity": qty, "pending_quantity": qty, "trigger_price": trigger,
                              "price": price, "tag": tag, "variety": "regular"})
        else:
            self.pos = []
        return "ID" + str(len(self.sent))

    def modify_stop(self, variety, order_id, trigger, price):
        self.moved.append((order_id, trigger, price))
        for o in self.book:
            if o["order_id"] == order_id:
                o["trigger_price"], o["price"] = trigger, price

    def cancel_order(self, variety, order_id):
        self.cancelled.append(order_id)
        self.book = [o for o in self.book if o["order_id"] != order_id]


def stop_order(trigger, qty=20, tag=stoploss.TAG, order_id="S1"):
    return {"order_id": order_id, "status": "TRIGGER PENDING", "exchange": "BFO", "tradingsymbol": SYM, "transaction_type": "SELL", "order_type": "SL",
            "quantity": qty, "pending_quantity": qty, "trigger_price": trigger, "price": trigger - 2, "tag": tag, "variety": "regular"}


class StopTests(unittest.TestCase):
    def make(self, kite, **settings):
        self.cfg = {**DEFAULTS, **settings}
        self.out, self.t = [], [1000.0]
        return stoploss.StopWatcher(kite, loader=lambda: self.cfg, say=self.out.append, clock=lambda: self.t[0])

    def test_off_touches_nothing(self):
        kite = Fake()
        self.make(kite, sl_enabled=False).cycle(NOW)
        self.assertEqual((kite.sent, kite.moved, kite.cancelled), ([], [], []))

    def test_places_the_stop_right_after_the_entry(self):
        kite = Fake(entry=200.0, ltp=200.0)
        self.make(kite).cycle(NOW)
        sent = kite.sent[0]
        self.assertEqual((sent["type"], sent["side"], sent["qty"], sent["trigger"], sent["price"], sent["tag"], sent["exchange"]),
                         ("SL", "SELL", 20, 150.0, 148.0, "kitesl", "BFO"))
        self.assertEqual(sent["product"], "NRML")

    def test_settings_changed_on_the_page_move_the_stop_at_the_next_cycle(self):
        kite = Fake(entry=200.0, ltp=200.0)
        watcher = self.make(kite)
        watcher.cycle(NOW)                       # stop placed at 150
        watcher.cycle(NOW)
        self.assertEqual(kite.moved, [])
        self.cfg["sl_points"] = 30               # tighter: 170
        watcher.cycle(NOW)
        self.assertEqual(kite.moved, [("S1", 170.0, 168.0)])
        self.cfg["sl_points"] = 80               # looser: 120 (a setting change may lower it)
        watcher.cycle(NOW)
        self.assertEqual(kite.moved[-1], ("S1", 120.0, 118.0))
        self.cfg["sl_enabled"] = False           # switched off on the page: nothing is touched any more
        self.cfg["sl_points"] = 10
        watcher.cycle(NOW)
        self.assertEqual(len(kite.moved), 2)

    def test_after_a_restart_an_existing_stop_is_never_lowered(self):
        kite = Fake(entry=200.0, ltp=210.0, orders=[stop_order(240.0)])   # trailed up earlier, then the program restarted
        watcher = self.make(kite)
        watcher.cycle(NOW)
        watcher.cycle(NOW)
        self.assertEqual(kite.moved, [])

    def test_a_correct_stop_is_left_alone(self):
        kite = Fake(orders=[stop_order(150.0)])
        self.make(kite).cycle(NOW)
        self.assertEqual((kite.sent, kite.moved, kite.cancelled), ([], [], []))

    def test_trailing_moves_the_stop_up_and_never_down(self):
        kite = Fake(entry=200.0, ltp=200.0, orders=[stop_order(150.0)])
        watcher = self.make(kite)
        kite.price = 260.0          # high 260: trigger = 260 - 50 = 210
        watcher.cycle(NOW)
        self.assertEqual(kite.moved, [("S1", 210.0, 208.0)])
        kite.price = 235.0          # falls back: the stop stays at 210
        watcher.cycle(NOW)
        self.assertEqual(len(kite.moved), 1)
        self.assertEqual(kite.book[0]["trigger_price"], 210.0)

    def test_trailing_off_keeps_the_first_stop(self):
        kite = Fake(entry=200.0, ltp=200.0, orders=[stop_order(150.0)])
        watcher = self.make(kite, sl_trail=False, sl_target=0)
        kite.price = 290.0
        watcher.cycle(NOW)
        self.assertEqual(kite.moved, [])

    def test_target_sells_at_market_and_removes_the_stop(self):
        kite = Fake(entry=200.0, ltp=301.0, orders=[stop_order(150.0)])
        self.make(kite).cycle(NOW)
        self.assertEqual(kite.cancelled, ["S1"])
        self.assertEqual([(s["type"], s["side"], s["qty"]) for s in kite.sent], [("MARKET", "SELL", 20)])

    def test_market_sell_is_sent_only_once(self):
        kite = Fake(entry=200.0, ltp=301.0, orders=[stop_order(150.0)])
        kite.pos_keep = True
        watcher = self.make(kite)
        watcher.cycle(NOW)
        kite.pos = [{"exchange": "BFO", "tradingsymbol": SYM, "quantity": 20, "average_price": 200.0, "product": "NRML", "last_price": 301}]
        watcher.cycle(NOW)       # the position still shows (slow book): no second sell
        self.assertEqual(len([s for s in kite.sent if s["type"] == "MARKET"]), 1)

    def test_gap_below_the_limit_sells_at_market_after_the_wait(self):
        kite = Fake(entry=200.0, ltp=140.0, orders=[stop_order(150.0)])    # limit 148: price 140 is below it
        watcher = self.make(kite)
        watcher.cycle(NOW)
        self.assertEqual(kite.sent, [])                 # not yet: only just below
        self.t[0] += 4.0
        watcher.cycle(NOW)
        self.assertEqual(kite.sent, [])
        self.t[0] += 2.0                                 # 6 s >= 5 s
        watcher.cycle(NOW)
        self.assertEqual([s["type"] for s in kite.sent], ["MARKET"])
        self.assertEqual(kite.cancelled, ["S1"])

    def test_price_coming_back_above_the_limit_resets_the_wait(self):
        kite = Fake(entry=200.0, ltp=140.0, orders=[stop_order(150.0)])
        watcher = self.make(kite)
        watcher.cycle(NOW)
        self.t[0] += 4.0
        kite.price = 160.0
        watcher.cycle(NOW)
        kite.price = 140.0
        self.t[0] += 4.0
        watcher.cycle(NOW)
        self.assertEqual(kite.sent, [])

    def test_a_stop_with_no_position_is_cancelled(self):
        kite = Fake(orders=[stop_order(150.0)])
        kite.pos = []
        self.make(kite).cycle(NOW)
        self.assertEqual(kite.cancelled, ["S1"])

    def test_a_stop_of_the_wrong_size_is_replaced(self):
        kite = Fake(qty=40, orders=[stop_order(150.0, qty=20)])
        self.make(kite).cycle(NOW)
        self.assertEqual(kite.cancelled, ["S1"])
        self.assertEqual(kite.sent[0]["qty"], 40)

    def test_a_sell_order_that_is_not_ours_is_left_alone(self):
        kite = Fake(orders=[stop_order(150.0, tag="manual", order_id="M1")])
        self.make(kite).cycle(NOW)
        self.assertEqual((kite.sent, kite.cancelled), ([], []))

    def test_other_positions_are_never_touched(self):
        kite = Fake()
        kite.pos[0]["tradingsymbol"] = "RELIANCE"
        kite.pos[0]["exchange"] = "NSE"
        self.make(kite).cycle(NOW)
        self.assertEqual(kite.sent, [])

    def test_practice_sends_nothing(self):
        kite = Fake(entry=200.0, ltp=301.0, orders=[stop_order(150.0)])
        watcher = self.make(kite)
        watcher.practice = True
        watcher.cycle(NOW)
        self.assertEqual((kite.sent, kite.moved, kite.cancelled), ([], [], []))
        self.assertTrue(any("PRACTICE" in line for line in self.out))

    def test_stop_that_cannot_be_placed_is_tried_three_times_then_shouted(self):
        kite = Fake(ltp=200.0)
        kite.fail_place = True
        watcher = self.make(kite)
        for _ in range(5):
            watcher.cycle(NOW)
        self.assertTrue(any("try 3/3" in line for line in self.out))
        self.assertTrue(any("PROTECT IT BY HAND" in line for line in self.out))

    def test_cli_without_the_flags_places_nothing(self):
        kite = Fake()
        kite.support = "`kite orders place` has no --trigger-price"
        self.make(kite).cycle(NOW)
        self.assertEqual(kite.sent, [])
        self.assertTrue(any("CANNOT WORK" in line for line in self.out))

    def test_outside_market_hours_nothing_happens(self):
        kite = Fake()
        self.make(kite).cycle(datetime(2026, 12, 31, 8, 0, tzinfo=stoploss.INDIA))
        self.assertEqual(kite.sent, [])

    def test_levels(self):
        cfg = dict(DEFAULTS)
        self.assertEqual(stoploss.stop_levels(200.0, 200.0, cfg), (150.0, 148.0))
        self.assertEqual(stoploss.stop_levels(200.0, 249.0, cfg), (199.0, 197.0))   # trailing: 50 behind the high
        self.assertEqual(stoploss.stop_levels(200.0, 300.0, cfg), (250.0, 248.0))
        cfg["sl_trail"] = False
        self.assertEqual(stoploss.stop_levels(200.0, 300.0, cfg), (150.0, 148.0))   # not trailing: 50 below the entry
        self.assertEqual(stoploss.stop_levels(30.0, 30.0, cfg), (0.05, 0.05))      # never below one tick

    def test_only_sensex_options_are_protected(self):
        for symbol, exchange, expected in (("SENSEX2710082500PE", "BFO", True), ("NIFTY2710025000CE", "NFO", False),
                                           ("SENSEX27JANFUT", "BFO", False), ("RELIANCE", "NSE", False)):
            position = {"exchange": exchange, "tradingsymbol": symbol, "quantity": 20}
            self.assertEqual(stoploss.StopWatcher._is_sensex_long(position), expected, symbol)

    def test_other_positions_are_never_touched(self):
        kite = Fake()
        kite.pos[0]["tradingsymbol"] = "RELIANCE"
        kite.pos[0]["exchange"] = "NSE"
        self.make(kite).cycle(NOW)
        self.assertEqual(kite.sent, [])

    def test_practice_sends_nothing(self):
        kite = Fake(entry=200.0, ltp=301.0, orders=[stop_order(150.0)])
        watcher = self.make(kite)
        watcher.practice = True
        watcher.cycle(NOW)
        self.assertEqual((kite.sent, kite.moved, kite.cancelled), ([], [], []))
        self.assertTrue(any("PRACTICE" in line for line in self.out))

    def test_stop_that_cannot_be_placed_is_tried_three_times_then_shouted(self):
        kite = Fake(ltp=200.0)
        kite.fail_place = True
        watcher = self.make(kite)
        for _ in range(5):
            watcher.cycle(NOW)
        self.assertTrue(any("try 3/3" in line for line in self.out))
        self.assertTrue(any("PROTECT IT BY HAND" in line for line in self.out))

    def test_cli_without_the_flags_places_nothing(self):
        kite = Fake()
        kite.support = "`kite orders place` has no --trigger-price"
        self.make(kite).cycle(NOW)
        self.assertEqual(kite.sent, [])
        self.assertTrue(any("CANNOT WORK" in line for line in self.out))

    def test_outside_market_hours_nothing_happens(self):
        kite = Fake()
        self.make(kite).cycle(datetime(2026, 12, 31, 8, 0, tzinfo=stoploss.INDIA))
        self.assertEqual(kite.sent, [])

    def test_levels(self):
        cfg = dict(DEFAULTS)
        self.assertEqual(stoploss.stop_levels(200.0, 200.0, cfg), (150.0, 148.0))
        self.assertEqual(stoploss.stop_levels(200.0, 249.0, cfg), (199.0, 197.0))   # trailing: 50 behind the high
        self.assertEqual(stoploss.stop_levels(200.0, 300.0, cfg), (250.0, 248.0))
        cfg["sl_trail"] = False
        self.assertEqual(stoploss.stop_levels(200.0, 300.0, cfg), (150.0, 148.0))   # not trailing: 50 below the entry
        self.assertEqual(stoploss.stop_levels(30.0, 30.0, cfg), (0.05, 0.05))      # never below one tick

    def test_only_sensex_options_are_protected(self):
        for symbol, exchange, expected in (("SENSEX2710082500PE", "BFO", True), ("NIFTY2710025000CE", "NFO", False),
                                           ("SENSEX27JANFUT", "BFO", False), ("RELIANCE", "NSE", False)):
            position = {"exchange": exchange, "tradingsymbol": symbol, "quantity": 20}
            self.assertEqual(stoploss.StopWatcher._is_sensex_long(position), expected, symbol)



if __name__ == "__main__":
    unittest.main()


class DailyLossTests(unittest.TestCase):
    def make(self, kite, limit=1000, **settings):
        import tempfile
        self.latch = tempfile.mkdtemp() + "/hit.json"
        self.cfg = {**DEFAULTS, "max_loss": limit, **settings}
        self.out = []
        return stoploss.StopWatcher(kite, loader=lambda: self.cfg, say=self.out.append, clock=lambda: 1000.0, latch_path=self.latch)

    @staticmethod
    def losing(pnl, qty=20):
        kite = Fake(qty=qty, entry=200.0, ltp=200.0)
        kite.pos[0]["pnl"] = pnl
        return kite

    def test_below_the_limit_nothing_extra_happens(self):
        kite = self.losing(-848.75)
        self.make(kite).cycle(NOW)
        self.assertFalse([o for o in kite.sent if o["type"] == "MARKET"])

    def test_at_the_limit_everything_is_sold_at_market_once_even_with_stop_loss_off(self):
        kite = self.losing(-1000.0)
        watcher = self.make(kite, sl_enabled=False)
        watcher.cycle(NOW)
        sells = [o for o in kite.sent if o["type"] == "MARKET"]
        self.assertEqual([(o["side"], o["qty"], o["symbol"], o["exchange"]) for o in sells], [("SELL", 20, SYM, "BFO")])
        kite.pos = [{"exchange": "BFO", "tradingsymbol": SYM, "quantity": 20, "average_price": 200.0, "product": "NRML", "pnl": -1000.0}]
        watcher.cycle(NOW)                       # still shown as open: it is NOT sent again
        self.assertEqual(len([o for o in kite.sent if o["type"] == "MARKET"]), 1)
        self.assertIsNotNone(stoploss.loss_latch("2026-12-31", 1000, self.latch))

    def test_our_stop_is_cancelled_first_and_an_order_of_someone_else_is_not_sold_twice(self):
        kite = self.losing(-1500.0)
        kite.book = [stop_order(150.0)]
        self.make(kite).cycle(NOW)
        self.assertEqual(kite.cancelled, ["S1"])
        kite = self.losing(-1500.0)
        kite.book = [stop_order(150.0, qty=20, tag="mine", order_id="X9")]   # a sell order that is not ours: cancelled too, then ONE sell
        self.make(kite).cycle(NOW)
        self.assertEqual(kite.cancelled, ["X9"])
        self.assertEqual(len([o for o in kite.sent if o["type"] == "MARKET"]), 1)

    def test_a_stop_without_an_exchange_field_is_still_cancelled(self):
        kite = self.losing(-1500.0)
        order = stop_order(150.0)
        del order["exchange"]
        kite.book = [order]
        self.make(kite).cycle(NOW)
        self.assertEqual(kite.cancelled, ["S1"])

    def test_booked_loss_of_closed_trades_counts_too(self):
        kite = self.losing(-200.0)
        kite.pos.append({"exchange": "BFO", "tradingsymbol": "SENSEX2710082400PE", "quantity": 0, "average_price": 0.0, "pnl": -850.0})
        self.make(kite).cycle(NOW)
        self.assertTrue([o for o in kite.sent if o["type"] == "MARKET"])

    def test_off_practice_and_pnl_from_values(self):
        kite = self.losing(-5000.0)
        self.make(kite, limit=0).cycle(NOW)
        self.assertFalse([o for o in kite.sent if o["type"] == "MARKET"])
        kite = self.losing(-5000.0)
        watcher = self.make(kite)
        watcher.practice = True
        watcher.cycle(NOW)
        self.assertEqual(kite.sent, [])
        self.assertEqual(stoploss.position_pnl({"quantity": 25, "last_price": 510.2, "buy_value": 13587.5, "sell_value": 0}), 25 * 510.2 - 13587.5)

    def test_raising_the_limit_on_the_page_lets_trading_go_on(self):
        stoploss.write_latch("2026-12-31", -1100, 1000, "11:00:00", self.make(Fake()).latch_path)
        self.assertIsNotNone(stoploss.loss_latch("2026-12-31", 1000, self.latch))
        self.assertIsNotNone(stoploss.loss_latch("2026-12-31", 500, self.latch))
        self.assertIsNone(stoploss.loss_latch("2026-12-31", 2000, self.latch))
        self.assertIsNone(stoploss.loss_latch("2026-12-31", 0, self.latch))
        self.assertIsNone(stoploss.loss_latch("2027-01-01", 1000, self.latch))


class DailyProfitTests(unittest.TestCase):
    def make(self, kite, loss=1000, profit=5000):
        import tempfile
        self.latch = tempfile.mkdtemp() + "/loss.json"
        self.cfg = {**DEFAULTS, "max_loss": loss, "max_profit": profit}
        return stoploss.StopWatcher(kite, loader=lambda: self.cfg, say=lambda t: None, clock=lambda: 1000.0, latch_path=self.latch)

    @staticmethod
    def with_pnl(pnl):
        kite = Fake(qty=20, entry=200.0, ltp=200.0)
        kite.pos[0]["pnl"] = pnl
        return kite

    def test_profit_target_sells_everything_at_market_and_blocks_new_entries(self):
        kite = self.with_pnl(5000.0)
        self.make(kite).cycle(NOW)
        self.assertEqual(len([o for o in kite.sent if o["type"] == "MARKET"]), 1)
        hit = stoploss.day_stop("2026-12-31", self.cfg, self.latch)
        self.assertEqual(hit["kind"], "profit")

    def test_below_the_target_and_above_the_loss_limit_nothing_happens(self):
        kite = self.with_pnl(4999.0)
        self.make(kite).cycle(NOW)
        self.assertFalse([o for o in kite.sent if o["type"] == "MARKET"])
        self.assertIsNone(stoploss.day_stop("2026-12-31", self.cfg, self.latch))

    def test_profit_target_off_means_a_big_profit_is_left_alone(self):
        kite = self.with_pnl(90000.0)
        self.make(kite, profit=0).cycle(NOW)
        self.assertFalse([o for o in kite.sent if o["type"] == "MARKET"])

    def test_the_loss_limit_still_works_next_to_a_profit_target(self):
        kite = self.with_pnl(-1000.0)
        self.make(kite).cycle(NOW)
        self.assertEqual(len([o for o in kite.sent if o["type"] == "MARKET"]), 1)
        self.assertEqual(stoploss.day_stop("2026-12-31", self.cfg, self.latch)["kind"], "loss")

    def test_a_higher_target_on_the_page_lets_trading_go_on(self):
        kite = self.with_pnl(5200.0)
        self.make(kite).cycle(NOW)
        self.assertIsNotNone(stoploss.day_stop("2026-12-31", self.cfg, self.latch))
        self.assertIsNone(stoploss.day_stop("2026-12-31", {**self.cfg, "max_profit": 8000}, self.latch))
        self.assertIsNone(stoploss.day_stop("2026-12-31", {**self.cfg, "max_profit": 0}, self.latch))
