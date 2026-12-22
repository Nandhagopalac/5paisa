import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from kite import client, orderer

CONFIG = {"api_key": "KEY", "api_secret": "SECRET", "market_protection": 2.0, "limit_buffer": 0.5}
INSTRUMENTS = [{"name": "NIFTY", "instrument_type": "CE", "segment": "NFO-OPT", "strike": "25400", "expiry": "2026-12-29",
                "tradingsymbol": "NIFTY2612925400CE", "lot_size": "75"}]


class FakeKite:
    def __init__(self, ltp=80.0, fail=None):
        self.config, self.sent, self._ltp, self.fail = CONFIG, [], ltp, fail
        self.session = mock.Mock()

    def profile(self):
        return {"user_id": "AB1234"}

    def instruments(self):
        return INSTRUMENTS

    def ltp(self, symbol):
        return self._ltp

    def place_order(self, symbol, qty, order_type, price, intraday):
        if self.fail:
            raise client.KiteError(self.fail)
        self.sent.append((symbol, qty, order_type, price, intraday))
        return "2201"


class ClientTests(unittest.TestCase):
    def test_checksum_and_pasted_token(self):
        self.assertEqual(len(client.checksum("a", "b", "c")), 64)
        self.assertEqual(client.token_from_text("http://127.0.0.1/?status=success&request_token=XYZ&action=login"), "XYZ")
        self.assertEqual(client.token_from_text(" ABC "), "ABC")

    def test_token_only_good_for_the_day_it_was_saved(self):
        path = Path(tempfile.mkdtemp()) / "t.json"
        client.save_token("tok", path, today=date(2026, 12, 22))
        self.assertEqual(client.load_token(path, today=date(2026, 12, 22)), "tok")
        self.assertIsNone(client.load_token(path, today=date(2026, 12, 23)))
        self.assertIsNone(client.load_token(Path(tempfile.mkdtemp()) / "none.json"))

    def test_market_order_carries_protection_and_limit_needs_price(self):
        kite = client.Kite(CONFIG, "tok")
        with mock.patch.object(kite, "_send", return_value={"order_id": "7"}) as send:
            kite.place_order("S", 75, "MARKET", intraday=True)
            body = send.call_args.kwargs["data"]
            self.assertEqual((body["order_type"], body["product"], body["market_protection"]), ("MARKET", "MIS", 2.0))
            kite.place_order("S", 75, "LIMIT", 80.03)
            body = send.call_args.kwargs["data"]
            self.assertEqual((body["price"], body["product"], "market_protection" in body), ("80.05", "NRML", False))
            with self.assertRaises(client.KiteError):
                kite.place_order("S", 75, "LIMIT")

    def test_not_logged_in(self):
        with self.assertRaises(client.KiteError):
            client.Kite(CONFIG)._headers()

    def test_symbol_lookup(self):
        self.assertEqual(client.option_symbol(INSTRUMENTS, "CE", 25400, date(2026, 12, 29)), ("NIFTY2612925400CE", 75))
        with self.assertRaises(client.KiteError):
            client.option_symbol(INSTRUMENTS, "PE", 25400, date(2026, 12, 29))


class OrdererTests(unittest.TestCase):
    def make(self, kind="MARKET", **kw):
        kite = FakeKite(**kw)
        o = orderer.KiteOrderer(kind, kite=kite, instruments=INSTRUMENTS, prewarm=False)
        o.symbols["555"] = ("NIFTY2612925400CE", 75)
        return o, kite

    def test_market_and_limit(self):
        o, kite = self.make()
        self.assertEqual(o.place("555", 75, True)[:3], (True, "2201", "accepted (MARKET NIFTY2612925400CE)"))
        self.assertEqual(kite.sent[0], ("NIFTY2612925400CE", 75, "MARKET", None, True))
        o, kite = self.make("LIMIT", ltp=80.0)
        ok, _, message, _ = o.place("555", 75)
        self.assertTrue(ok)
        self.assertEqual(kite.sent[0][3], 80.5)
        self.assertIn("@ 80.50", message)

    def test_rejection_and_unclear_answers_are_not_sent_twice(self):
        o, _ = self.make(fail="InputException: IP not allowed")
        ok, order_id, message, _ = o.place("555", 75)
        self.assertEqual((ok, order_id), (False, ""))
        self.assertIn("IP not allowed", message)
        o, _ = self.make(fail="no clear answer from Kite (timeout)")
        self.assertIn("CHECK the Kite order book", o.place("555", 75)[2])

    def test_bad_order_type(self):
        with self.assertRaises(client.KiteError):
            orderer.KiteOrderer("STOP", kite=FakeKite(), instruments=[], prewarm=False)

    def test_scrip_code_is_translated_through_the_scrip_master(self):
        o, _ = self.make()
        with mock.patch("kite.orderer.journal.contracts_for", return_value={"9": ("CE", 25400.0, "2026-12-29")}):
            self.assertEqual(o.symbol_for("9")[0], "NIFTY2612925400CE")
            self.assertEqual(o.index[("CE", 25400.0, "2026-12-29")], ("NIFTY2612925400CE", 75))
            with self.assertRaises(client.KiteError):
                o.symbol_for("10")


if __name__ == "__main__":
    unittest.main()


class LoginListenerTests(unittest.TestCase):
    def test_token_is_picked_up_from_the_redirect(self):
        import threading
        import urllib.request
        from kite import login
        result = {}
        thread = threading.Thread(target=lambda: result.update(token=login.wait_for_token(port=38123, timeout=10)))
        thread.start()
        import time
        time.sleep(0.5)
        urllib.request.urlopen("http://127.0.0.1:38123/?status=success&request_token=ABC123&action=login").read()
        thread.join(10)
        self.assertEqual(result["token"], "ABC123")
