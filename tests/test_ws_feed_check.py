import json
import unittest
from datetime import date

import pandas as pd

from Option_chain import ws_feed_check as w


def contracts():
    rows = [{"Expiry": date(2026, 12, 8), "Strike": float(k), "Type": t, "ScripCode": 1000 + int(k) // 50 * 2 + (t == "PE")}
            for k in range(25500, 26301, 50) for t in ("CE", "PE")]
    return pd.DataFrame(rows)


FUTURES = pd.DataFrame({"Expiry": [date(2026, 12, 29)], "ScripCode": [58875]})


class FeedCheckTests(unittest.TestCase):
    def test_subscription_list(self):
        names, items = w.build_requests(contracts(), FUTURES, 25893.0, today=date(2026, 12, 2))
        self.assertEqual(len(items), 3 + 7 * 2)                    # index, stock, future, 7 strikes x CE/PE
        self.assertEqual({i["ExchType"] for i in items}, {"C", "D"})
        self.assertIn("25900 CE", names.values())
        late_names, late_items = w.build_requests(contracts(), FUTURES, 25893.0, today=date(2026, 12, 2), late=True)
        self.assertEqual(len(late_items), 4)                       # ATM+4 and ATM-4, CE and PE
        self.assertFalse(set(late_names) & set(names))

    def test_collector_and_report(self):
        c = w.Collector()
        c.start(100.0)
        for i, price in enumerate([10, 10, 11, 12]):
            tick = {"Token": 5, "LastRate": price, "PClose": 9, "OpenRate": 9, "High": 12, "Low": 9, "TickDt": "x"}
            c.on_message(json.dumps([tick]), 100.0 + i * 0.5)
        c.on_message("not json", 103)
        c.on_message(json.dumps({"Token": 6, "LastRate": 1, "OpenInterest": 77}), 103.5)
        self.assertEqual((c.messages, c.bad), (6, 1))
        self.assertEqual(c.gaps_ms(5), [500.0, 500.0, 500.0])
        self.assertEqual(c.price_changes(5), 2)
        compares = [{"name": "A", "rest": 12.0, "ws": 12.0, "diff": 0.0, "age": 0.4},
                    {"name": "A", "rest": 12.5, "ws": 12.0, "diff": 0.5, "age": 1.2}]
        text = w.report(c, {5: "A", 6: "B", 7: "C"}, 4.0, compares, [120, 80, 100], {7}, [])
        for needle in ("1 exactly equal", "OpenInterest", "NO TICK RECEIVED", "(added late)",
                       "median 500", "Largest difference: A"):
            self.assertIn(needle, text)
        self.assertNotIn("NOT FOUND", text)

    def test_report_without_data_does_not_crash(self):
        text = w.report(w.Collector(), {1: "X"}, 10.0, [], [], set(), ["note"])
        self.assertIn("NOT FOUND", text)
        self.assertIn("no comparison was possible", text)

    def test_stale_scrip_master_gives_a_clear_message(self):
        with self.assertRaisesRegex(RuntimeError, "Refresh it"):
            w.build_requests(contracts(), FUTURES, 25893.0, today=date(2027, 1, 1))

    def test_full_run_with_a_pretend_connection(self):
        import threading
        import time
        from unittest import mock

        class Socket:
            def __init__(self):
                self.on_open = None
                self.sent = []

            def send(self, text):
                self.sent.append(json.loads(text))

        class Client:
            def __init__(self):
                self.ws = None
                self.stop = threading.Event()

            def Request_Feed(self, method, op, items):
                return {"Method": method, "Operation": op, "MarketFeedData": items}

            def connect(self, payload):
                self.ws = Socket()
                self.first = payload

            def receive_data(self, handler):
                self.ws.on_open(self.ws)
                price = 100.0
                while not self.stop.is_set():
                    price += 0.05
                    handler(self.ws, json.dumps([{"Token": 999920000, "LastRate": price, "PClose": 99}]))
                    time.sleep(0.02)

            def close_data(self):
                self.stop.set()

            def fetch_market_feed_scrip(self, requests):
                return {"Data": [{"Token": 999920000, "LastRate": 25893.0}]}

        client = Client()
        with mock.patch.object(w.core, "load_contracts", contracts), \
                mock.patch.object(w.panel, "load_futures", lambda: FUTURES), \
                mock.patch.object(w.panel, "near_future", lambda f, t=None: (date(2026, 12, 29), 58875)), \
                mock.patch.object(w.core, "upcoming_expiries", lambda c, today=None, limit=6: [date(2026, 12, 8)]), \
                mock.patch.object(w, "LATE_AFTER_SECONDS", 1), mock.patch.object(w, "COMPARE_EVERY_SECONDS", 1):
            text = w.run(client, 3, log=lambda *_: None)
        self.assertEqual(len(client.first["MarketFeedData"]), 17)
        self.assertEqual(len(client.ws.sent[0]["MarketFeedData"]), 4)         # the late subscription
        self.assertIn("Late subscription of 4 instruments", text)
        self.assertIn("NIFTY index", text)
        self.assertIn("REST vs WebSocket price", text)


if __name__ == "__main__":
    unittest.main()
