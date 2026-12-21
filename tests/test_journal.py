import json
from datetime import datetime
import tempfile
import unittest
from pathlib import Path

from Rulebased_trading import journal, trader


def rec(**kw):
    base = {"date": "2026-12-11", "time": "10:00:00", "side": "CE", "strike": 25800, "points_itm": "100",
            "spot": "25900.00", "expiry": "2026-12-15", "scrip_code": "111", "qty": 65, "lots": 1,
            "product": "intraday", "mode": "LIVE", "broker_order_id": "B1", "result": "sent"}
    base.update(kw)
    return base


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_log_trade_writes_csv_and_journal_with_context(self):
        trader.log_trade(dict(rec(), context={"checks": [{"name": "x", "ok": True, "detail": "d"}]}), self.dir)
        rows = journal.trades(self.dir)
        self.assertEqual(len(rows), 1)
        self.assertEqual(json.loads(rows[0]["context"])["checks"][0]["name"], "x")
        self.assertTrue((self.dir / "rule_trades.csv").exists())

    def test_same_order_is_not_added_twice_and_csv_import_is_safe_to_repeat(self):
        trader.log_trade(rec(), self.dir)
        self.assertEqual(journal.import_csv(self.dir), 0)
        (self.dir / "journal.sqlite").unlink()
        self.assertEqual(journal.import_csv(self.dir), 1)
        self.assertEqual(journal.import_csv(self.dir), 0)

    def test_journal_failure_never_stops_the_order_log(self):
        bad = self.dir / "file"
        bad.write_text("x")
        self.assertIsNone(journal.record(rec(), bad / "sub"))

    def test_positions_fill_entry_exit_and_pnl_first_in_first_out(self):
        journal.add(rec(time="10:00:00", broker_order_id="B1"), self.dir)
        journal.add(rec(time="11:00:00", broker_order_id="B2"), self.dir)
        position = {"ScripCode": "111", "BuyAvgRate": 100, "SellAvgRate": 120, "SellQty": 65, "LTP": 90, "NetQty": 65}
        self.assertEqual(journal.apply_positions(self.dir, [position]), 2)
        rows = {r["broker_order_id"]: r for r in journal.trades(self.dir)}
        self.assertEqual(rows["B1"]["pnl"], 20 * 65)
        self.assertEqual(journal.status_of(rows["B1"]), "closed")
        self.assertIsNone(rows["B2"]["pnl"])
        self.assertEqual(rows["B2"]["open_pnl"], -10 * 65)
        self.assertIn("not read yet", journal.status_of(rows["B2"]))

    def test_a_closed_trade_is_not_changed_by_a_later_sync_and_paper_orders_are_ignored(self):
        journal.add(rec(), self.dir)
        journal.add(rec(time="10:05:00", mode="PAPER", result="paper", broker_order_id=""), self.dir)
        journal.apply_positions(self.dir, [{"ScripCode": "111", "BuyAvgRate": 100, "SellAvgRate": 120, "SellQty": 65}])
        journal.apply_positions(self.dir, [{"ScripCode": "111", "BuyAvgRate": 5, "SellAvgRate": 1, "SellQty": 65}])
        sent = [r for r in journal.trades(self.dir) if r["result"] == "sent"][0]
        self.assertEqual(sent["pnl"], 1300)
        paper = [r for r in journal.trades(self.dir, include=("paper",))][0]
        self.assertIsNone(paper["entry_price"])

    def test_manual_exit_note_and_summary(self):
        journal.add(rec(), self.dir)
        row = journal.trades(self.dir)[0]
        journal.apply_positions(self.dir, [{"ScripCode": "111", "BuyAvgRate": 100}])
        journal.set_exit(self.dir, row["id"], 90, "11:30:00")
        journal.set_note(self.dir, row["id"], "stopped out")
        row = journal.trades(self.dir)[0]
        self.assertEqual((row["pnl"], row["note"]), (-650, "stopped out"))
        self.assertEqual(journal.summary([row]), {"orders": 1, "rejected": 0, "failed": 0, "pnl": -650, "open_pnl": 0, "wins": 0, "losses": 1})

    def test_date_filter_and_default_view_hides_skipped(self):
        journal.add(rec(date="2026-12-01"), self.dir)
        journal.add(rec(time="10:01:00", result="skipped", broker_order_id=""), self.dir)
        self.assertEqual([r["result"] for r in journal.trades(self.dir, "2026-12-10")], ["skipped"])
        self.assertEqual(len(journal.trades(self.dir, include=("sent", "failed"))), 1)


class BrokerAnswerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_rejected_order_is_marked_with_5paisas_reason_and_ignored_by_pnl(self):
        journal.add(rec(broker_order_id="261212000001857"), self.dir)
        book = [{"BrokerOrderId": 261212000001857, "OrderStatus": "Rejected By 5P", "Reason": "RMS: insufficient funds",
                 "ScripName": "NIFTY 15 DEC 2026 PE 26700.00", "BuySell": "B", "ExchType": "D", "Qty": 65}]
        self.assertEqual(journal.apply_order_book(self.dir, book), (1, 0))
        row = journal.trades(self.dir)[0]
        self.assertEqual((journal.status_of(row), row["broker_reason"]), ("rejected", "RMS: insufficient funds"))
        self.assertEqual((row["side"], row["strike"]), ("CE", 25800))   # existing fields are kept
        journal.apply_positions(self.dir, [{"ScripCode": "111", "BuyAvgRate": 100, "SellAvgRate": 90, "SellQty": 65}])
        self.assertIsNone(journal.trades(self.dir)[0]["pnl"])
        s = journal.summary(journal.trades(self.dir))
        self.assertEqual((s["orders"], s["rejected"]), (0, 1))

    def test_sent_order_shows_not_confirmed_until_the_order_book_is_read(self):
        journal.add(rec(), self.dir)
        self.assertIn("not read yet", journal.status_of(journal.trades(self.dir)[0]))

    def test_script_order_is_journaled_then_completed_from_the_order_book_without_a_duplicate(self):
        body = {"ScripCode": "52851", "Qty": 65, "IsIntraday": False}
        journal.record_api_order(body, {"status": "0"}, {"Status": 0, "BrokerOrderID": 261212000001857},
                                 "manual script", "by hand", self.dir)
        book = [{"BrokerOrderId": 261212000001857, "OrderStatus": "Rejected By 5P", "BuySell": "B", "ExchType": "D",
                 "ScripName": "NIFTY 15 DEC 2026 PE 26400.00", "Qty": 65}]
        self.assertEqual(journal.apply_order_book(self.dir, book), (1, 0))
        rows = journal.trades(self.dir)
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["side"], rows[0]["strike"]), ("PE", 26400))
        self.assertEqual(journal.context_of(rows[0])["source"], "manual script")

    def test_api_failure_is_journaled_with_the_message(self):
        journal.record_api_order({"ScripCode": "1", "Qty": 65}, {"status": "0"}, {"Status": 1, "Message": "RMS blocked"},
                                 "manual script", "by hand", self.dir)
        row = journal.trades(self.dir)[0]
        self.assertEqual(journal.status_of(row), "failed")
        self.assertEqual(journal.summary([row])["failed"], 1)

    def test_buy_orders_unknown_to_the_journal_are_added_from_the_order_book_but_sells_are_not(self):
        book = [{"BrokerOrderId": 7, "OrderStatus": "Fully Executed", "BuySell": "B", "ExchType": "D", "Qty": 65,
                 "ScripName": "NIFTY 15 DEC 2026 CE 25800.00", "ScripCode": 5, "AvgRate": 101.5},
                {"BrokerOrderId": 8, "OrderStatus": "Fully Executed", "BuySell": "S", "ExchType": "D", "Qty": 65,
                 "ScripName": "NIFTY 15 DEC 2026 CE 25800.00", "ScripCode": 5}]
        self.assertEqual(journal.apply_order_book(self.dir, book)[1], 1)
        self.assertEqual(journal.apply_order_book(self.dir, book)[1], 0)
        row = journal.trades(self.dir)[0]
        self.assertEqual((row["side"], row["entry_price"], journal.status_of(row)), ("CE", 101.5, "open"))
        self.assertEqual(journal.context_of(row)["source"], "5paisa order book")

    def test_old_journal_file_gets_the_new_columns(self):
        import sqlite3
        conn = sqlite3.connect(self.dir / "journal.sqlite")
        conn.execute(journal.SCHEMA)
        conn.commit()
        conn.close()
        self.assertEqual(journal.trades(self.dir), [])


class TimeAndSizeTests(unittest.TestCase):
    def test_order_time_is_india_time(self):
        now = datetime(2026, 12, 12, 20, 10)
        wall = {"ExchOrderTime": "/Date(1797089789000)/"}       # 15:36:29 India time written as if it were UTC
        self.assertEqual(journal._order_time(wall, now), datetime(2026, 12, 12, 15, 36, 29))
        # later the same evening the old reading (21:06) would no longer look like the future: still 15:36
        self.assertEqual(journal._order_time(wall, datetime(2026, 12, 12, 23, 0)), datetime(2026, 12, 12, 15, 36, 29))
        self.assertEqual(journal._order_time({"Time": "2026-12-12 15:36:29"}, now), datetime(2026, 12, 12, 15, 36, 29))
        self.assertEqual(journal._order_time({}, now), now)
        self.assertEqual(journal.now_ist().tzinfo, None)

    def test_earlier_wrongly_timed_import_is_corrected_on_the_next_sync(self):
        with tempfile.TemporaryDirectory() as d:
            book = [{"BrokerOrderId": 5, "OrderStatus": "Rejected", "BuySell": "B", "ExchType": "D", "Qty": 65,
                     "ScripName": "NIFTY 15 DEC 2026 PE 26700.00", "Time": "/Date(1797089789918+0530)/"}]
            journal.apply_order_book(d, book, datetime(2026, 12, 12, 15, 53))
            conn = journal.connect(d)
            conn.execute("UPDATE trades SET time='21:06:29'")
            conn.commit()
            conn.close()
            journal.apply_order_book(d, book, datetime(2026, 12, 12, 16, 0))
            self.assertEqual(journal.trades(d)[0]["time"], "15:36:29")

    def test_file_info_and_daily_backup(self):
        with tempfile.TemporaryDirectory() as d:
            journal.add(rec(), d)
            size, count, first = journal.file_info(d)
            self.assertTrue(size > 0 and count == 1 and first == "2026-12-11")
            target = journal.backup_today(d)
            self.assertTrue(target.exists())
            self.assertEqual(journal.backup_today(d), target)


class WhyTests(unittest.TestCase):
    def test_reason_text_for_automatic_first_and_scale_in_entries(self):
        from Rulebased_trading.rules import Check
        checks = [Check("Top 3 positive", True, "A +0.3%"), Check("x", False, "no")]
        first = trader.why_text("CE", checks, {"source": "automatic", "last_entry": None, "order_number": 1, "max_orders": 5})
        self.assertIn("Rule-based entry, sent automatically: BUY CE", first)
        self.assertIn("A +0.3%", first)
        self.assertNotIn("no)", first)
        self.assertIn("First CE entry today", first)
        self.assertIn("Order 1 of max 5", first)
        more = trader.why_text("PE", checks, {"source": "automatic", "last_entry": 25900.0, "step": 10,
                                              "synthetic": 25850.0, "order_number": 2, "max_orders": 5})
        self.assertIn("below the last PE entry's 25,900.00 - 10 pts", more)
        self.assertIn("key press", trader.why_text("CE", checks, {}))

    def test_context_is_saved_with_source_reason_and_settings(self):
        from Rulebased_trading import config
        with tempfile.TemporaryDirectory() as d:
            ctx = trader.journal_context("CE", [], "2026-12-11", config.Settings())
            ctx["source"], ctx["reason"] = "automatic", "because"
            journal.add(rec(), d, ctx)
            saved = journal.context_of(journal.trades(d)[0])
            self.assertEqual((saved["source"], saved["reason"]), ("automatic", "because"))
            self.assertIn("max_orders", saved["settings"])


class KindTests(unittest.TestCase):
    def test_kind_of_every_way_an_order_can_be_made(self):
        def row(ctx):
            return {"context": json.dumps(ctx) if ctx is not None else None}
        self.assertEqual(journal.kind_of(row({"source": "automatic"})), "rule-auto")
        self.assertEqual(journal.kind_of(row({"checks": [{"name": "x", "ok": True, "detail": ""}]})), "rule-key")
        self.assertEqual(journal.kind_of(row({"source": "manual script"})), "manual-script")
        self.assertEqual(journal.kind_of(row({"source": "5paisa order book"})), "manual-other")
        self.assertEqual(journal.kind_of(row(None)), "unknown")
        self.assertEqual(journal.kind_of(row({"kind": "rule-auto"})), "rule-auto")
        self.assertTrue(journal.is_rule(row({"kind": "rule-key"})))
        self.assertFalse(journal.is_rule(row({"kind": "manual-script"})))


class TabTests(unittest.TestCase):
    def test_table_and_exports(self):
        try:
            from NiceGUI_app import journal_tab as tab
        except ImportError:
            self.skipTest("nicegui not installed")
        with tempfile.TemporaryDirectory() as d:
            journal.add(rec(note="<b>x</b>"), d, {"checks": [{"name": "n", "ok": False, "detail": "bad"}]})
            rows = journal.trades(d)
            self.assertIn("journal_click", tab.table_html(rows))
            self.assertNotIn("<b>x</b>", tab.table_html(rows))
            self.assertIn("✗", tab.context_html(rows[0]))
            journal.add(rec(time="10:30:00", broker_order_id="Z"), d,
                        {"source": "automatic", "reason": "Rule-based entry: BUY CE", "decided_at": "2026-12-11 10:30:00",
                         "checks": []})
            shown = journal.trades(d)
            self.assertIn("Rule-based entry: BUY CE", tab.table_html(shown))
            self.assertIn("decided 2026-12-11 10:30:00", tab.context_html(shown[0]))
            self.assertIn("Rule-based", tab.table_html(shown))
            only = journal.trades(d)
            self.assertEqual(len(tab.only_kind(only, "manual")), 0)
            self.assertEqual(len(tab.only_kind(only, "rule")), len(only))
            self.assertIn("Rule-based entry: BUY CE", tab.csv_text(shown))
            self.assertIn("Orders sent", tab.chips_html(rows))
            self.assertIn("2026-12-11", tab.csv_text(rows))
            self.assertIn("No orders", tab.table_html([]))


if __name__ == "__main__":
    unittest.main()


class FillAndExitTimeTests(unittest.TestCase):
    def test_fill_and_exit_time_from_order_book(self):
        import tempfile
        from Rulebased_trading import journal
        with tempfile.TemporaryDirectory() as d:
            journal.add({"date": "2026-12-14", "time": "13:21:00", "side": "PE", "strike": 26000, "scrip_code": "55",
                         "qty": 65, "mode": "LIVE", "broker_order_id": "B1", "result": "sent"}, d, {})
            def stamp(h, m):
                import calendar, datetime
                return "/Date(%d000)/" % calendar.timegm(datetime.datetime(2026, 12, 14, h, m, 5).timetuple())
            book = [{"BrokerOrderId": "B1", "ScripCode": 55, "BuySell": "B", "OrderStatus": "Fully Executed",
                     "ExchOrderTime": stamp(13, 21), "ScripName": "NIFTY PE 26000.00"},
                    {"BrokerOrderId": "S1", "ScripCode": 55, "BuySell": "S", "OrderStatus": "Fully Executed",
                     "ExchOrderTime": stamp(13, 40)}]
            now = __import__("datetime").datetime(2026, 12, 14, 15, 0)
            journal.apply_order_book(d, book, now)
            row = journal.rows(d)[0] if hasattr(journal, "rows") else None
            conn = journal.connect(d)
            row = conn.execute("SELECT fill_time, exit_time FROM trades WHERE broker_order_id='B1'").fetchone()
            conn.close()
            self.assertEqual(row["fill_time"], "2026-12-14 13:21:05")
            self.assertEqual(row["exit_time"], "2026-12-14 13:40:05")


class ScriptOrderContractTests(unittest.TestCase):
    def test_side_strike_and_expiry_are_filled_from_the_scrip_master(self):
        import csv as _csv
        import tempfile
        from pathlib import Path
        folder = tempfile.TemporaryDirectory()
        master = Path(folder.name) / "scrip_master.csv"
        with open(master, "w", newline="") as handle:
            writer = _csv.writer(handle)
            writer.writerow(["Exch", "ExchType", "ScripCode", "Name", "Expiry", "ScripType", "StrikeRate"])
            writer.writerow(["N", "D", "58786", "NIFTY 22 Dec 2026 PE 26400.00", "2026-12-22", "PE", "26400"])
            writer.writerow(["N", "D", "58790", "NIFTY 22 Dec 2026 PE 26500.00", "2026-12-22", "PE", "26500"])
        directory = Path(folder.name)
        journal.record_api_order({"ScripCode": 58786, "Qty": 65, "IsIntraday": False}, {"status": "0"},
                                 {"Status": 2, "Message": "Access denied. Your IP is not authorized."}, "manual script", "why", directory)
        self.assertEqual(journal.fill_contracts(directory, master), 1)
        row = journal.trades(directory, include=("failed",))[0]
        self.assertEqual((row["side"], row["strike"], row["expiry"]), ("PE", 26400.0, "2026-12-22"))
        self.assertEqual(journal.fill_contracts(directory, master), 0)        # nothing left to complete
