import tempfile
import unittest
from pathlib import Path

from Rulebased_trading import config, stoploss


def buy(key, scrip=101, qty=65, rate=260.0, status="Fully Executed", intraday="D"):
    return {"BrokerOrderId": key, "ExchOrderID": f"X{key}", "ScripCode": scrip, "ScripName": "NIFTY PE", "BuySell": "B", "ExchType": "D",
            "OrderStatus": status, "Qty": qty, "TradedQty": qty, "PendingQty": 0, "AvgRate": rate, "DelvIntra": intraday}


def sell(remote, scrip=101, qty=65, status="Pending", exch="E1"):
    return {"BrokerOrderId": "s" + remote, "ExchOrderID": exch, "RemoteOrderID": remote, "ScripCode": scrip, "ScripName": "NIFTY PE",
            "BuySell": "S", "ExchType": "D", "OrderStatus": status, "Qty": qty, "PendingQty": qty}


def position(scrip=101, net=65, avg=260.0):
    return ({"ScripCode": scrip, "ScripName": "NIFTY PE", "BuyAvgRate": avg, "OrderFor": "D"}, net)


CFG = config.Settings(sl_enabled=True, sl_points=20, sl_gap=2)


class PlanTests(unittest.TestCase):
    def test_example_from_the_trader(self):
        self.assertEqual(stoploss.plan(260, 20, 2), ((240.0, 238.0), ""))

    def test_rounds_to_the_tick_and_refuses_a_stop_that_would_be_below_zero(self):
        self.assertEqual(stoploss.plan(260.07, 20, 2)[0], (240.05, 238.05))
        self.assertIsNone(stoploss.plan(21, 20, 2)[0])
        self.assertIsNone(stoploss.plan(0, 20, 2)[0])

    def test_settings_are_read_from_the_rules_file(self):
        cfg = config.parse("sl_enabled,yes\nsl_points,15\nsl_gap,3\n")
        self.assertEqual((cfg.sl_enabled, cfg.sl_points, cfg.sl_gap), (True, 15, 3))
        self.assertFalse(config.Settings().sl_enabled)   # off unless switched on


class DecideTests(unittest.TestCase):
    def fresh(self, book=()):
        state = stoploss.new_state("2026-12-16")
        stoploss.decide(list(book), [], state, CFG, now=0.0, stamp=1)   # start-up: marks what is already filled
        return state

    def test_a_buy_that_fills_after_start_gets_a_stop_on_its_own_price(self):
        state = self.fresh()
        actions = stoploss.decide([buy("1", rate=261.5)], [position()], state, CFG, now=1.0, stamp=2)
        self.assertEqual([a[0] for a in actions], ["place"])
        _, key, scrip, quantity, entry, intraday, why, remote = actions[0]
        self.assertEqual((scrip, quantity, entry, intraday), ("101", 65, 261.5, False))
        self.assertTrue(remote.startswith("sl"))

    def test_nothing_is_sent_twice_while_the_first_stop_is_alive_or_too_recent(self):
        state = self.fresh()
        first = stoploss.decide([buy("1")], [position()], state, CFG, now=1.0, stamp=2)
        self.assertEqual(len(first), 1)
        again = stoploss.decide([buy("1")], [position()], state, CFG, now=2.0, stamp=3)
        self.assertEqual(again, [])
        book = [buy("1"), sell(first[0][7])]
        self.assertEqual(stoploss.decide(book, [position()], state, CFG, now=3.0, stamp=4), [])

    def test_a_rejected_stop_is_retried_a_few_times_then_reported(self):
        state = self.fresh()
        remote = stoploss.decide([buy("1")], [position()], state, CFG, now=1.0, stamp=2)[0][7]
        rejected = [buy("1"), sell(remote, status="Rejected by RMS")]
        retry = stoploss.decide(rejected, [position()], state, CFG, now=7.0, stamp=3)
        self.assertEqual(retry[0][0], "place")
        remote2 = retry[0][7]
        retry = stoploss.decide([buy("1"), sell(remote2, status="Rejected")], [position()], state, CFG, now=13.0, stamp=4)
        self.assertEqual(retry[0][0], "place")
        last = stoploss.decide([buy("1"), sell(retry[0][7], status="Rejected")], [position()], state, CFG, now=19.0, stamp=5)
        self.assertEqual(last[0][0], "warn")
        self.assertIn("PLACE IT BY HAND", last[0][1])

    def test_positions_without_cover_are_protected_but_covered_ones_are_not(self):
        state = self.fresh([buy("0")])   # filled before start: only the position check applies
        actions = stoploss.decide([buy("0")], [position(avg=250.0)], state, CFG, now=1.0, stamp=2)
        self.assertEqual((actions[0][0], actions[0][3], actions[0][4]), ("place", 65, 250.0))
        covered = self.fresh([buy("0")])
        self.assertEqual(stoploss.decide([buy("0"), sell("hand")], [position()], covered, CFG, now=1.0, stamp=2), [])
        partly = self.fresh([buy("0")])
        out = stoploss.decide([buy("0"), sell("hand", qty=40)], [position()], partly, CFG, now=1.0, stamp=2)
        self.assertEqual(out[0][3], 25)

    def test_our_stop_left_behind_after_the_position_is_gone_is_cancelled_but_other_orders_are_not(self):
        state = self.fresh()
        book = [sell("sl123", exch="E9"), sell("manual", exch="E8")]
        actions = stoploss.decide(book, [], state, CFG, now=1.0, stamp=2)
        self.assertEqual([(a[0], a[1]) for a in actions], [("cancel", "E9")])

    def test_short_positions_are_left_alone(self):
        state = self.fresh()
        self.assertEqual(stoploss.decide([], [position(net=-65)], state, CFG, now=1.0, stamp=2), [])


class SendTests(unittest.TestCase):
    class Broker:
        def __init__(self, ok=True):
            self.ok, self.placed, self.cancelled = ok, [], []

        def place(self, body):
            self.placed.append(body)
            return self.ok, "" if self.ok else "Insufficient margin"

        def cancel(self, exch):
            self.cancelled.append(exch)
            return True, ""

    def run_one(self, practice=False, ok=True, entry=260.0):
        state = stoploss.new_state("d")
        state["sent"]["k"] = {"at": 0, "remote": "sl1", "tries": 1, "qty": 65, "scrip": "101", "entry": entry}
        broker, lines = self.Broker(ok), []
        action = ("place", "k", "101", 65, entry, False, "test", "sl1")
        placed = stoploss.run_actions([action, ("cancel", "E5", "gone")], broker, CFG, state, practice, say=lines.append)
        return broker, lines, placed

    def test_body_is_a_sell_stop_loss_limit_order(self):
        broker, lines, placed = self.run_one()
        body = broker.placed[0]
        self.assertEqual((body["OrderType"], body["Qty"], body["StopLossPrice"], body["Price"], body["IsIntraday"]),
                         ("Sell", 65, "240.00", "238.00", False))
        self.assertEqual((placed, broker.cancelled), (1, ["E5"]))
        self.assertTrue(any("ACCEPTED" in line for line in lines))

    def test_practice_sends_nothing(self):
        broker, lines, placed = self.run_one(practice=True)
        self.assertEqual((broker.placed, broker.cancelled, placed), ([], [], 0))
        self.assertTrue(any("PRACTICE" in line for line in lines))

    def test_a_rejection_is_shown_and_a_hopeless_entry_is_not_sent(self):
        _, lines, placed = self.run_one(ok=False)
        self.assertEqual(placed, 0)
        self.assertTrue(any("REJECTED: Insufficient margin" in line for line in lines))
        broker, lines, _ = self.run_one(entry=15.0)
        self.assertEqual(broker.placed, [])
        self.assertTrue(any("BY HAND" in line for line in lines))


class StateTests(unittest.TestCase):
    def test_state_survives_a_restart_on_the_same_day_only(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "state.json"
            state = stoploss.new_state("2026-12-16")
            state["done"]["1"] = "sl1"
            stoploss.save_state(state, path)
            self.assertEqual(stoploss.load_state(path, "2026-12-16")["done"], {"1": "sl1"})
            self.assertEqual(stoploss.load_state(path, "2026-12-17")["done"], {})


if __name__ == "__main__":
    unittest.main()


class ScaleInTests(unittest.TestCase):
    def test_second_entry_is_protected_even_though_the_first_stop_is_pending(self):
        state = stoploss.new_state("d")
        stoploss.decide([], [], state, CFG, now=0.0, stamp=1)
        first = stoploss.decide([buy("1")], [position()], state, CFG, now=1.0, stamp=2)
        book = [buy("1"), sell(first[0][7])]
        second = stoploss.decide(book + [buy("2", rate=270.0)], [position(net=130)], state, CFG, now=2.0, stamp=3)
        self.assertEqual([(a[0], a[3], a[4]) for a in second], [("place", 65, 270.0)])

    def test_a_stop_the_user_placed_by_hand_for_the_new_buy_is_respected(self):
        state = stoploss.new_state("d")
        stoploss.decide([], [], state, CFG, now=0.0, stamp=1)
        book = [buy("1"), sell("hand", qty=65)]
        self.assertEqual(stoploss.decide(book, [position()], state, CFG, now=1.0, stamp=2), [])


class StatusTests(unittest.TestCase):
    def test_status_words(self):
        self.assertIn("nothing to protect", stoploss.status_text([], [], CFG))
        self.assertIn("OK", stoploss.status_text([sell("x")], [position()], CFG))
        self.assertIn("NOT FULLY COVERED", stoploss.status_text([], [position()], CFG))
        self.assertIn("40 of 65", stoploss.status_text([sell("x", qty=40)], [position()], CFG))


class SingleInstanceTests(unittest.TestCase):
    def test_a_second_watcher_is_refused_while_the_first_runs(self):
        import socket
        sock = socket.socket()
        sock.bind(("127.0.0.1", stoploss.LOCK_PORT))
        try:
            self.assertFalse(stoploss.single_instance())
        finally:
            sock.close()
