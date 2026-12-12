import json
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
        self.assertEqual(journal.status_of(rows["B2"]), "open")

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
        self.assertEqual(journal.summary([row]), {"orders": 1, "pnl": -650, "open_pnl": 0, "wins": 0, "losses": 1})

    def test_date_filter_and_default_view_hides_skipped(self):
        journal.add(rec(date="2026-12-01"), self.dir)
        journal.add(rec(time="10:01:00", result="skipped", broker_order_id=""), self.dir)
        self.assertEqual([r["result"] for r in journal.trades(self.dir, "2026-12-10")], ["skipped"])
        self.assertEqual(len(journal.trades(self.dir, include=("sent", "failed"))), 1)


class WhyTests(unittest.TestCase):
    def test_reason_text_for_automatic_first_and_scale_in_entries(self):
        from Rulebased_trading.rules import Check
        checks = [Check("Top 3 positive", True, "A +0.3%"), Check("x", False, "no")]
        first = trader.why_text("CE", checks, {"source": "automatic", "last_entry": None, "order_number": 1, "max_orders": 5})
        self.assertIn("Automatic entry: BUY CE", first)
        self.assertIn("A +0.3%", first)
        self.assertNotIn("no)", first)
        self.assertIn("First CE entry today", first)
        self.assertIn("Order 1 of max 5", first)
        more = trader.why_text("PE", checks, {"source": "automatic", "last_entry": 25900.0, "step": 10,
                                              "synthetic": 25850.0, "order_number": 2, "max_orders": 5})
        self.assertIn("below the last PE entry's 25,900.00 - 10 pts", more)
        self.assertTrue(trader.why_text("CE", checks, {}).startswith("Manual entry"))

    def test_context_is_saved_with_source_reason_and_settings(self):
        from Rulebased_trading import config
        with tempfile.TemporaryDirectory() as d:
            ctx = trader.journal_context("CE", [], "2026-12-11", config.Settings())
            ctx["source"], ctx["reason"] = "automatic", "because"
            journal.add(rec(), d, ctx)
            saved = journal.context_of(journal.trades(d)[0])
            self.assertEqual((saved["source"], saved["reason"]), ("automatic", "because"))
            self.assertIn("max_orders", saved["settings"])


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
                        {"source": "automatic", "reason": "Automatic entry: BUY CE", "decided_at": "2026-12-11 10:30:00",
                         "checks": []})
            shown = journal.trades(d)
            self.assertIn("Automatic entry: BUY CE", tab.table_html(shown))
            self.assertIn("decided 2026-12-11 10:30:00", tab.context_html(shown[0]))
            self.assertIn("Automatic entry: BUY CE", tab.csv_text(shown))
            self.assertIn("Real orders", tab.chips_html(rows))
            self.assertIn("2026-12-11", tab.csv_text(rows))
            self.assertIn("No orders", tab.table_html([]))


if __name__ == "__main__":
    unittest.main()
