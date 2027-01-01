import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from kite import client
from kite.nifty import orderer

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
        with mock.patch("kite.nifty.orderer.journal.contracts_for", return_value={"9": ("CE", 25400.0, "2026-12-29")}):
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
        from kite.authentication import login
        result = {}
        thread = threading.Thread(target=lambda: result.update(token=login.wait_for_token(port=38123, timeout=10)))
        thread.start()
        import time
        time.sleep(0.5)
        urllib.request.urlopen("http://127.0.0.1:38123/?status=success&request_token=ABC123&action=login").read()
        thread.join(10)
        self.assertEqual(result["token"], "ABC123")


class CloseAllTests(unittest.TestCase):
    def test_picks_live_orders_and_opposite_side_exits(self):
        from kite import close_all
        orders = [{"order_id": "1", "status": "OPEN", "variety": "regular", "tradingsymbol": "A"},
                  {"order_id": "2", "status": "COMPLETE"}, {"order_id": "3", "status": "AMO REQ RECEIVED", "variety": "amo"},
                  {"order_id": "4", "status": "REJECTED"}]
        self.assertEqual([(v, i) for v, i, _ in close_all.open_orders(orders)], [("regular", "1"), ("amo", "3")])
        positions = [{"exchange": "NFO", "tradingsymbol": "L", "quantity": 65, "product": "NRML"},
                     {"exchange": "NFO", "tradingsymbol": "S", "quantity": -130, "product": "MIS"},
                     {"exchange": "NFO", "tradingsymbol": "Z", "quantity": 0, "product": "MIS"}]
        self.assertEqual(close_all.exits(positions), [("NFO", "L", "SELL", 65, "NRML"), ("NFO", "S", "BUY", 130, "MIS")])

    def test_cancels_then_closes_and_reports_failures(self):
        from kite import close_all

        class K:
            def __init__(self):
                self.calls, self.round = [], 0
            def orders(self):
                return [{"order_id": "1", "status": "OPEN", "variety": "regular", "tradingsymbol": "A"}] if self.round == 0 else []
            def positions(self):
                return [{"exchange": "NFO", "tradingsymbol": "L", "quantity": 65, "product": "NRML"}] if self.round == 0 else []
            def cancel_order(self, variety, order_id):
                self.calls.append(("cancel", variety, order_id)); return order_id
            def place_order(self, symbol, qty, order_type, side, exchange, product, tag, **kw):
                self.calls.append(("order", symbol, qty, order_type, side, exchange, product)); self.round = 1; return "9"
        k, lines = K(), []
        with mock.patch("kite.close_all.time.sleep"):
            failed = close_all.close_all(k, out=lines.append)
        self.assertEqual(failed, 0)
        self.assertIn(("cancel", "regular", "1"), k.calls[:2])     # both go out in the same batch, in any order
        self.assertIn(("order", "L", 65, "MARKET", "SELL", "NFO", "NRML"), k.calls[:2])
        self.assertTrue(any("All orders sent in" in x for x in lines))
        self.assertTrue(any("Everything is closed" in x for x in lines))
        dry = K()
        self.assertEqual(close_all.close_all(dry, dry_run=True, out=lambda x: None), 0)
        self.assertEqual(dry.calls, [])


class CloseAllNeverSellsTwiceTests(unittest.TestCase):
    class Lagging:
        """Kite's position list still shows the old quantity after the sell (as it did on 1 Jan 2027)."""
        def __init__(self, status="COMPLETE"):
            self.status, self.sent, self.cancelled, self.n = status, [], [], 0
        def orders(self):
            return [{"order_id": f"M{i}", "status": self.status, "tradingsymbol": "L", "exchange": "NFO", "tag": "closeall"}
                    for i in range(1, self.n + 1)]
        def positions(self):
            return [{"exchange": "NFO", "tradingsymbol": "L", "quantity": 65, "product": "NRML"}]
        def cancel_order(self, variety, order_id):
            self.cancelled.append(order_id)
        def place_order(self, symbol, qty, order_type, side, exchange, product, tag, **kw):
            self.n += 1
            self.sent.append((symbol, qty, side))
            return f"M{self.n}"

    def test_a_sell_that_is_not_yet_in_the_position_list_is_not_sent_again(self):
        from kite import close_all
        kite, lines = self.Lagging(), []
        with mock.patch("kite.close_all.time.sleep"):
            close_all.close_all(kite, out=lines.append)
        self.assertEqual(kite.sent, [("L", 65, "SELL")])
        self.assertTrue(any("Everything is closed" in x for x in lines))

    def test_a_rejected_sell_is_sent_again_once(self):
        from kite import close_all
        kite = self.Lagging(status="REJECTED")
        with mock.patch("kite.close_all.time.sleep"):
            close_all.close_all(kite, out=lambda x: None)
        self.assertEqual(kite.sent, [("L", 65, "SELL"), ("L", 65, "SELL")])


class JournalBrokerTests(unittest.TestCase):
    def setUp(self):
        from Rulebased_trading import journal
        self.journal, self.dir = journal, tempfile.mkdtemp()

    def order(self, broker=None, **kw):
        rec = {"date": "2026-12-23", "time": "10:00:00", "side": "CE", "strike": 25400, "expiry": "2026-12-29", "scrip_code": "555",
               "qty": 65, "lots": 1, "product": "intraday", "mode": "LIVE", "broker_order_id": "100", "result": "sent"}
        rec.update(kw)
        if broker:
            rec["broker"] = broker
        return self.journal.add(rec, self.dir)

    def test_default_is_5paisa_and_kite_rows_are_marked(self):
        self.order()
        self.order("Zerodha", time="10:01:00", broker_order_id="200")
        rows = {r["broker_order_id"]: self.journal.broker_of(r) for r in self.journal.trades(self.dir)}
        self.assertEqual(rows, {"100": "5paisa", "200": "Zerodha"})
        with mock.patch.object(self.journal, "BROKER", "Zerodha"):
            self.order(time="10:02:00", broker_order_id="300")
        self.assertEqual(self.journal.broker_of(self.journal.trades(self.dir)[0]), "Zerodha")

    def test_kite_sync_fills_status_price_and_pnl_and_leaves_5paisa_rows_alone(self):
        from kite import journal_sync
        self.order(broker_order_id="100")          # 5paisa row with the same scrip code
        self.order("Zerodha", time="10:01:00", broker_order_id="200")
        symbols = journal_sync.apply_orders(self.dir, [{"order_id": "200", "status": "COMPLETE", "average_price": 80.5,
                                                         "tradingsymbol": "NIFTY26DEC25400CE", "exchange_timestamp": "2026-12-23 10:01:02"}])
        self.assertEqual(symbols, {"200": "NIFTY26DEC25400CE"})
        updated = journal_sync.apply_positions(self.dir, [{"tradingsymbol": "NIFTY26DEC25400CE", "buy_price": 80.5, "sell_price": 90.5,
                                                           "last_price": 90.5, "sell_quantity": 65}], symbols)
        self.assertEqual(updated, 1)
        rows = {r["broker_order_id"]: r for r in self.journal.trades(self.dir)}
        self.assertEqual((rows["200"]["pnl"], rows["200"]["entry_price"], rows["200"]["broker_status"]), (650.0, 80.5, "COMPLETE"))
        self.assertIsNone(rows["100"]["pnl"])      # untouched
        self.assertEqual(rows["200"]["fill_time"], "2026-12-23 10:01:02")

    def test_rejected_kite_order_keeps_the_reason(self):
        from kite import journal_sync
        self.order("Zerodha", broker_order_id="200")
        journal_sync.apply_orders(self.dir, [{"order_id": "200", "status": "REJECTED", "status_message": "Margin exceeded"}])
        row = self.journal.trades(self.dir)[0]
        self.assertEqual((row["broker_status"], row["broker_reason"]), ("REJECTED", "Margin exceeded"))


class OiProbeTests(unittest.TestCase):
    def test_messages_and_summary(self):
        import json as j
        from Streaming import oi_probe
        sent = [j.loads(m) for m in oi_probe.subscribe_messages("C1", 64019)]
        self.assertEqual([m["Method"] for m in sent], ["MarketFeedV3", "GetScripInfoForFuture"])
        self.assertEqual(sent[0]["MarketFeedData"][0]["ScripCode"], 64019)
        text = oi_probe.summarize([(1, "oi", 100), (2, "oi", 100), (4, "oi", 120), (5, "volume", 7)])
        self.assertIn("OI     3 messages, 2 different values", text)
        self.assertIn("min 3.0s", text)


class WsVolumeTests(unittest.TestCase):
    def test_sums_ce_and_pe_volume_of_the_ticking_strikes(self):
        import pandas as pd
        from Option_chain import live_prices
        from NiceGUI_app import ws_volume
        rows = [{"Expiry": date(2026, 12, 29), "Strike": s, "Type": t, "ScripCode": c}
                for s, ce, pe in ((25400.0, 1, 2), (25450.0, 3, 4)) for t, c in (("CE", ce), ("PE", pe))]
        contracts = pd.DataFrame(rows)
        live_prices._ticks.clear()
        for code, qty in ((1, 1000), (2, 3000), (3, 500)):   # strike 25450 PE (code 4) has no tick yet
            live_prices._ticks[("D", code)] = (100.0, {"TotalQty": qty, "LastRate": 10})
        out = ws_volume.totals(contracts, date(2026, 12, 29), 25400, each_side=1, now=102.0)
        self.assertEqual((out["ce"], out["pe"], out["n_ce"], out["n_pe"]), (1500.0, 3000.0, 2, 1))
        self.assertAlmostEqual(out["age"], 2.0)
        self.assertEqual(ws_volume.totals(contracts, date(2026, 12, 29), 25400, 1, now=200.0)["n_ce"], 0)   # too old
        html = ws_volume.card_html(out, 25400)
        self.assertIn("Strong · PE ahead", html)
        self.assertIn("leans DOWN", html)
        self.assertIn("33.3%", html)
        self.assertIn("measuring", html)
        self.assertIn("Waiting for WebSocket", ws_volume.card_html(None))
        live_prices._ticks.clear()


    def test_change_over_the_last_minute(self):
        from NiceGUI_app import ws_volume
        ws_volume._history.clear()
        data = lambda ce, pe: {"ce": ce, "pe": pe, "n_ce": 1, "n_pe": 1, "strikes": 1, "age": 0.5}
        self.assertIsNone(ws_volume.track(data(50, 50), now=0.0))
        self.assertIsNone(ws_volume.track(data(50, 50), now=10.0))          # under 15 s of history
        points, seconds = ws_volume.track(data(55, 45), now=70.0)           # compared with the reading 60 s ago
        self.assertAlmostEqual(points, 5.0)
        html = ws_volume.card_html(data(55, 45), 25400, (points, seconds))
        self.assertIn("Strong · CE ahead", html)
        self.assertIn("CE lead getting stronger", html)
        self.assertIn("CE lead shrinking (PE catching up)", ws_volume.card_html(data(55, 45), 25400, (-1.0, 60.0)))
        self.assertIn("PE lead getting stronger", ws_volume.card_html(data(45, 55), 25400, (-1.0, 60.0)))
        self.assertIn("Balanced", ws_volume.card_html(data(50, 50), 25400, (0.0, 60.0)))
        self.assertIn("no real change", ws_volume.card_html(data(50.2, 49.8), 25400, (0.0, 60.0)))
        ws_volume._history.clear()


    def test_rolling_minute_volume_and_chart(self):
        from NiceGUI_app import ws_volume
        ws_volume._samples.clear(); ws_volume._rolling.clear()

        def reading(ce, pe, extra=False):
            by = {1: ("ce", ce), 2: ("pe", pe)}
            if extra:
                by[3] = ("ce", 9_000_000)   # a strike that starts ticking later: must not count as 9 million traded
            return {"by_code": by, "ce": ce, "pe": pe}
        for second in range(0, 130, 2):
            ws_volume.sample(reading(1000 + 10 * second, 2000 + 30 * second, extra=second >= 90), now=float(second))
        last = ws_volume._rolling[-1]
        self.assertEqual((last[1], last[2]), (600.0, 1800.0))     # 60 s x 10 and 60 s x 30
        svg = ws_volume.chart_html(now=128.0)
        self.assertIn("polyline", svg)
        self.assertIn("CE 600", svg)
        self.assertIn("PE 1.8k", svg)
        ws_volume._samples.clear(); ws_volume._rolling.clear()
        self.assertIn("starts about a minute", ws_volume.chart_html())


class UpdateIpTests(unittest.TestCase):
    def run_script(self, answers, current="1.2.3.4", saved=None, argv=None):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from kite.authentication import update_ip as u
        path = Path(tempfile.mkdtemp()) / "ip.txt"
        if saved:
            path.write_text(saved)
        said, opened, it = [], [], iter(answers)
        get = lambda url, timeout=0: SimpleNamespace(text=current + "\n")
        u.main(argv or [], get=get, ask=lambda text: next(it), say=said.append, open_page=opened.append,
               clip=lambda text: True, path=path)
        return said, opened, u.registered_ip(path)

    def test_new_ip_is_proposed_page_opened_and_remembered(self):
        said, opened, saved = self.run_script(["", ""], current="223.236.155.225", saved="223.239.56.157")
        text = "\n".join(said)
        self.assertIn("223.236.155.225", text)
        self.assertIn("instead of 223.239.56.157", text)
        self.assertEqual(opened, ["https://developers.kite.trade/apps"])
        self.assertEqual(saved, "223.236.155.225")

    def test_same_ip_needs_nothing(self):
        said, opened, saved = self.run_script([], current="1.2.3.4", saved="1.2.3.4")
        self.assertIn("nothing to update", "\n".join(said))
        self.assertEqual(opened, [])

    def test_declining_does_not_remember_and_set_works(self):
        _said, _opened, saved = self.run_script(["n", "n"], current="5.6.7.8", saved="1.1.1.1")
        self.assertEqual(saved, "1.1.1.1")
        _said, _opened, saved = self.run_script([], argv=["--set", "9.9.9.9"])
        self.assertEqual(saved, "9.9.9.9")

    def test_only_real_ipv4_addresses_count(self):
        from kite.authentication import update_ip as u
        self.assertTrue(u.valid("223.236.155.225"))
        for bad in ("", "1.2.3", "999.1.1.1", "2001:db8::1", "<html>"):
            self.assertFalse(u.valid(bad))
