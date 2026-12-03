import json
import unittest

from Option_chain import live_prices as lp
from Option_chain import synthetic_future as core


class FakeClient:
    def __init__(self):
        self.asked = []

    def fetch_market_feed_scrip(self, requests):
        self.asked.append([r["ScripCode"] for r in requests])
        return {"Data": [{"Token": r["ScripCode"], "LastRate": 1.0} for r in requests]}


def tick(token, price, exch="C"):
    return {"Exch": "N", "ExchType": exch, "Token": token, "LastRate": price}


class LivePriceTests(unittest.TestCase):
    def setUp(self):
        lp._ticks.clear()

    def test_messages_are_stored_whatever_their_shape(self):
        self.assertEqual(lp.store_message(json.dumps([tick(999920000, 25581.0), tick(2885, 1340.0)]), now=10), 2)
        self.assertEqual(lp.store_message(json.dumps(tick(58875, 25730.0, "D")), now=10), 1)
        self.assertEqual(lp.store_message("not json", now=10), 0)
        self.assertEqual(lp.store_message(None, now=10), 0)
        self.assertEqual(lp.get("C", 999920000, now=11)["LastRate"], 25581.0)

    def test_old_or_priceless_ticks_are_not_used(self):
        lp.store_message(json.dumps([tick(999920000, 25581.0)]), now=10)
        self.assertIsNone(lp.get("C", 999920000, now=10 + lp.MAX_AGE + 0.1))
        lp.store_message(json.dumps([tick(5, 0)]), now=10)
        self.assertIsNone(lp.get("C", 5, now=10))
        self.assertIsNone(lp.get("C", "bad", now=10))

    def test_stock_and_derivative_with_the_same_token_do_not_mix(self):
        lp.store_message(json.dumps([tick(19585, 100.0, "C"), tick(19585, 7.0, "D")]), now=10)
        self.assertEqual(lp.get("C", 19585, now=10)["LastRate"], 100.0)
        self.assertEqual(lp.get("D", 19585, now=10)["LastRate"], 7.0)

    def test_fetch_quotes_uses_websocket_and_asks_rest_only_for_the_rest(self):
        import time
        client = FakeClient()
        lp.store_message(json.dumps([tick(999920000, 25581.0)]), now=time.monotonic())
        got = core.fetch_quotes(client, [core.SPOT_REQUEST, {"Exch": "N", "ExchType": "D", "ScripCode": 42745}])
        self.assertEqual(got[999920000]["LastRate"], 25581.0)       # from the WebSocket
        self.assertEqual(got[42745]["LastRate"], 1.0)               # from REST
        self.assertEqual(client.asked, [[42745]])
        client.asked.clear()
        self.assertEqual(core.fetch_quotes(client, [core.SPOT_REQUEST])[999920000]["LastRate"], 25581.0)
        self.assertEqual(client.asked, [])                           # nothing left to ask REST

    def test_stale_websocket_falls_back_to_rest(self):
        client = FakeClient()
        lp.store_message(json.dumps([tick(999920000, 25581.0)]), now=0)        # long ago
        self.assertEqual(core.fetch_quotes(client, [core.SPOT_REQUEST])[999920000]["LastRate"], 1.0)
        self.assertEqual(client.asked, [[999920000]])

    def test_extra_items_always_include_the_index(self):
        items = lp.extra_items()
        self.assertEqual(items[0], {"Exch": "N", "ExchType": "C", "ScripCode": 999920000})
        self.assertTrue(all(i["ExchType"] in ("C", "D") for i in items))


if __name__ == "__main__":
    unittest.main()
