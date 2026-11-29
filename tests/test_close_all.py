import sys
import threading
import time
import types
import unittest
from pathlib import Path

try:
    import py5paisa  # noqa: F401
except ImportError:  # only the login uses it, which these tests do not run
    sys.modules["py5paisa"] = types.SimpleNamespace(FivePaisaClient=None)
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Order" / "market"))
# Close_position imports the Windows-only msvcrt. Stand in only during the import: leaving a fake
# one in sys.modules would make later imports (subprocess) think this is Windows.
stubbed = "msvcrt" not in sys.modules and sys.platform != "win32"
if stubbed:
    sys.modules["msvcrt"] = types.ModuleType("msvcrt")
import close_all  # noqa: E402
if stubbed:
    del sys.modules["msvcrt"]


def position(code, qty):
    return ({"ScripCode": code, "ScripName": f"OPT{code}", "Exch": "N", "ExchType": "D",
             "OrderFor": "D", "NetQty": qty}, qty)


def stop(code, status="Pending"):
    return {"ScripCode": code, "ScripName": f"OPT{code}", "ExchOrderID": f"9{code}", "PendingQty": 65,
            "OrderStatus": status}


class FakeBroker:
    def __init__(self, positions, book=(), after=None):
        self.now, self.book, self.after = list(positions), list(book), after
        self.log, self.sent, self.lock = [], [], threading.Lock()

    def positions(self):
        return list(self.now)

    def orders(self):
        return list(self.book)

    def cancel(self, identifier):
        self.log.append("cancel")
        self.book = [o for o in self.book if o["ExchOrderID"] != identifier]
        if self.after is not None:
            self.now = self.after
        return True, ""

    def place(self, order):
        with self.lock:
            self.log.append("place")
            self.sent.append(order)
        return True, ""


def run(broker, **kw):
    lines = []
    count = close_all.close_all(broker, say=lines.append, **kw)
    return count, "\n".join(lines)


class CloseAllTests(unittest.TestCase):
    def test_closes_long_and_short_at_market(self):
        broker = FakeBroker([position(1, 65), position(2, -130)])
        self.assertEqual(run(broker)[0], 2)
        sent = {o["ScripCode"]: o for o in broker.sent}
        self.assertEqual((sent["1"]["OrderType"], sent["1"]["Qty"], sent["1"]["Price"]), ("Sell", 65, "0"))
        self.assertEqual((sent["2"]["OrderType"], sent["2"]["Qty"]), ("Buy", 130))
        self.assertEqual(len({o["RemoteOrderID"] for o in broker.sent}), 2)

    def test_nothing_open_sends_and_cancels_nothing(self):
        broker = FakeBroker([], [stop(1)])
        self.assertEqual(run(broker)[0], 0)
        self.assertEqual(broker.log, [])

    def test_cancels_only_related_pending_orders_first(self):
        broker = FakeBroker([position(1, 65)], [stop(1), stop(7), dict(stop(1, "Fully Executed"), ExchOrderID="555")])
        run(broker)
        self.assertEqual(broker.log, ["cancel", "place"])
        self.assertEqual([o["ScripCode"] for o in broker.book], [7, 1])

    def test_stop_filled_during_cancel_means_no_second_sell(self):
        broker = FakeBroker([position(1, 65)], [stop(1)], after=[])
        self.assertEqual(run(broker)[0], 0)
        self.assertEqual(broker.sent, [])

    def test_practice_changes_nothing(self):
        broker = FakeBroker([position(1, 65)], [stop(1)])
        self.assertIn("would send MARKET close", run(broker, practice=True)[1])
        self.assertEqual(broker.log, [])

    def test_read_failure_is_not_nothing_open(self):
        broker = FakeBroker([position(1, 65)])
        broker.positions = lambda: (_ for _ in ()).throw(RuntimeError("timeout"))
        self.assertIn("NOT CLOSED", run(broker)[1])

    def test_unreadable_order_book_still_closes_and_warns(self):
        broker = FakeBroker([position(1, 65)])
        broker.orders = lambda: (_ for _ in ()).throw(RuntimeError("down"))
        count, text = run(broker)
        self.assertEqual(count, 1)
        self.assertIn("NOT cancelled", text)

    def test_unclear_result_is_not_retried(self):
        broker = FakeBroker([position(1, 65)])
        calls = []

        def place(order):
            calls.append(order)
            raise TimeoutError("slow")

        broker.place = place
        self.assertIn("UNCLEAR", run(broker)[1])
        self.assertEqual(len(calls), 1)

    def test_orders_are_sent_together(self):
        broker = FakeBroker([position(i, 65) for i in range(5)])
        broker.place = lambda order: (time.sleep(0.2), (True, ""))[1]
        started = time.perf_counter()
        run(broker)
        self.assertLess(time.perf_counter() - started, 0.6)

    def test_error_response_is_rejected_not_empty(self):
        broker = close_all.Broker.__new__(close_all.Broker)
        broker.client_code = "x"
        broker._post = lambda *a: ({}, {"Message": "session expired"})
        with self.assertRaises(RuntimeError):
            broker.positions()


if __name__ == "__main__":
    unittest.main()
