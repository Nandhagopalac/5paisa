import json
import os
import subprocess
import unittest
from types import SimpleNamespace
from unittest import mock

from kite import client
from kite.cli.kitecli import CliKite


class Fake:
    """Stands in for subprocess.run: answers per command, remembers every command line."""

    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, command, **kw):
        self.calls.append(command)
        text = " ".join(command[2:])
        for key, (code, out) in self.answers.items():
            if text.startswith(key):
                return SimpleNamespace(returncode=code, stdout=json.dumps(out) if not isinstance(out, str) else out, stderr="")
        return SimpleNamespace(returncode=1, stdout=json.dumps({"ok": False, "error": {"type": "Error", "message": "unexpected " + text}}), stderr="")


def cli(answers):
    fake = Fake(answers)
    return CliKite(binary="kite", runner=fake), fake


class CliKiteTests(unittest.TestCase):
    def test_day_quote_reads_price_and_open(self):
        kite, fake = cli({"market quote": (0, {"BSE:SENSEX": {"last_price": 85012.5, "ohlc": {"open": 84900.0, "close": 84800.0}}})})
        self.assertEqual(kite.day_quote("SENSEX", "BSE"), (85012.5, 84900.0))
        self.assertEqual(fake.calls[0], ["kite", "--json", "market", "quote", "BSE:SENSEX"])

    def test_day_quote_without_open_is_an_error(self):
        kite, _ = cli({"market quote": (0, {"BSE:SENSEX": {"last_price": 85012.5}})})
        with self.assertRaises(client.KiteError):
            kite.day_quote("SENSEX", "BSE")

    def test_stop_loss_limit_order_and_its_modify(self):
        kite, fake = cli({"orders place": (0, {"order_id": "77"}), "orders modify": (0, {"order_id": "77"})})
        self.assertEqual(kite.place_order("SENSEX2710082500CE", 20, "SL", price=148.02, trigger=150.0, side="SELL", tag="bsesl",
                                          exchange="BFO", product="NRML"), "77")
        line = " ".join(fake.calls[0])
        for part in ("--order-type SL", "--transaction-type SELL", "--price 148.00", "--trigger-price 150.00", "--confirm"):
            self.assertIn(part, line)
        self.assertNotIn("market-protection", line)
        kite.modify_stop("regular", "77", 210.0, 208.0)
        self.assertIn("orders modify --order-id 77 --variety regular --trigger-price 210.00 --price 208.00 --confirm",
                      " ".join(fake.calls[1]))
        with self.assertRaises(client.KiteError):
            kite.place_order("X", 20, "SL", price=148.0, side="SELL")   # no trigger

    def test_check_stop_support_reads_the_help(self):
        good = {"place --help": (0, "--order-type --price --trigger-price"), "modify --help": (0, "--order-id --price --trigger-price")}
        self.assertIsNone(cli(good)[0].check_stop_support())
        bad = {"place --help": (0, "--order-type --price"), "modify --help": (0, "--order-id --price --trigger-price")}
        self.assertIn("--trigger-price", cli(bad)[0].check_stop_support())

    def test_ltp_reads_the_price_from_the_keyed_answer(self):
        kite, fake = cli({"market ltp": (0, {"BSE:SENSEX": {"instrument_token": 1, "last_price": 85012.5}})})
        self.assertEqual(kite.ltp("SENSEX", "BSE"), 85012.5)
        self.assertEqual(fake.calls[0], ["kite", "--json", "market", "ltp", "BSE:SENSEX"])

    def test_market_order_is_confirmed_protected_and_returns_the_id(self):
        kite, fake = cli({"orders place": (0, {"order_id": "2612290001"})})
        order_id = kite.place_order("SENSEX26DEC85000PE", 40, "MARKET", None, True, exchange="BFO", tag="bse")
        self.assertEqual(order_id, "2612290001")
        command = fake.calls[0]
        self.assertEqual(command[:5], ["kite", "--json", "orders", "place", "--exchange"])
        for flag, value in (("--exchange", "BFO"), ("--tradingsymbol", "SENSEX26DEC85000PE"), ("--transaction-type", "BUY"),
                            ("--order-type", "MARKET"), ("--quantity", "40"), ("--product", "MIS"), ("--market-protection", "-1"),
                            ("--tag", "bse")):
            self.assertEqual(command[command.index(flag) + 1], value, flag)
        self.assertEqual(command[-1], "--confirm")

    def test_limit_order_needs_a_price_and_rounds_it(self):
        kite, fake = cli({"orders place": (0, {"order_id": "7"})})
        with self.assertRaises(client.KiteError):
            kite.place_order("X", 20, "LIMIT", None, False)
        kite.place_order("X", 20, "LIMIT", 81.23, False)
        command = fake.calls[0]
        self.assertEqual(command[command.index("--price") + 1], "81.25")
        self.assertEqual(command[command.index("--product") + 1], "NRML")

    def test_errors_use_the_cli_words_and_expired_session_says_login(self):
        kite, _ = cli({"orders place": (1, {"ok": False, "error": {"type": "InputException", "message": "Insufficient funds"}})})
        with self.assertRaisesRegex(client.KiteError, "InputException: Insufficient funds"):
            kite.place_order("X", 20, "MARKET", None, True)
        kite, _ = cli({"user margins": (1, {"ok": False, "error": {"type": "Error", "message": "session expired; run `kite auth login`"}})})
        with self.assertRaisesRegex(client.KiteError, "Not logged in today"):
            kite.profile()
        kite, _ = cli({"orders place": (1, {"ok": False, "error": {"type": "NetworkException", "message": "timed out"}})})
        with self.assertRaisesRegex(client.KiteError, "^no clear answer"):
            kite.place_order("X", 20, "MARKET", None, True)

    def test_missing_program_and_timeout_are_explained(self):
        def missing(*a, **k):
            raise FileNotFoundError
        with self.assertRaisesRegex(client.KiteError, "not installed"):
            CliKite(binary="kite", runner=missing).profile()

        def slow(*a, **k):
            raise subprocess.TimeoutExpired("kite", 20)
        with self.assertRaisesRegex(client.KiteError, "^no clear answer"):
            CliKite(binary="kite", runner=slow).place_order("X", 20, "MARKET", None, True)

    def test_orders_positions_and_cancel(self):
        kite, fake = cli({"orders list": (0, [{"order_id": "1", "status": "OPEN"}]),
                          "portfolio positions": (0, {"net": [{"tradingsymbol": "A", "quantity": 20}], "day": []}),
                          "orders cancel": (0, {"order_id": "1"})})
        self.assertEqual(kite.orders()[0]["status"], "OPEN")
        self.assertEqual(kite.positions()[0]["tradingsymbol"], "A")
        self.assertEqual(kite.cancel_order("regular", "1"), "1")
        self.assertEqual(fake.calls[-1][-1], "--confirm")

    def test_connect_uses_the_cli_only_when_asked(self):
        with mock.patch.dict(os.environ, {"KITE_VIA": "cli"}):
            self.assertTrue(client.using_cli())
            self.assertIsInstance(client.connect(), CliKite)
            self.assertIsNone(client.check_config())
        with mock.patch.dict(os.environ, {"KITE_VIA": ""}):
            self.assertFalse(client.using_cli())

    def test_instruments_are_written_by_the_cli_and_turned_into_text_rows(self):
        rows = [{"exchange": "BFO", "name": "SENSEX", "segment": "BFO-OPT", "instrument_type": "PE", "strike": 85000.0,
                 "expiry": "2026-12-31", "lot_size": 20, "tradingsymbol": "SENSEX26DEC85000PE"},
                {"exchange": "NSE", "name": "INFY", "segment": "NSE", "lot_size": 1, "tradingsymbol": "INFY"}]

        def runner(command, **kw):
            path = command[command.index("--out") + 1]
            open(path, "w").write(json.dumps(rows))
            return SimpleNamespace(returncode=0, stdout="{}", stderr="")
        import tempfile
        from pathlib import Path
        from kite.cli import kitecli
        original = kitecli.CACHE_DIR
        kitecli.CACHE_DIR = Path(tempfile.mkdtemp())
        try:
            out = CliKite(binary="kite", runner=runner).instruments("BFO")
        finally:
            kitecli.CACHE_DIR = original
        self.assertEqual(len(out), 1)
        self.assertEqual(client.sensex_option(out, "PE", 85000, __import__("datetime").date(2026, 12, 31)), ("SENSEX26DEC85000PE", 20))


class FindBinaryTests(unittest.TestCase):
    def test_falls_back_to_the_windows_installer_folder(self):
        import tempfile
        from pathlib import Path
        from kite.cli import kitecli
        home = Path(tempfile.mkdtemp())
        (home / "Programs" / "kite").mkdir(parents=True)
        exe = home / "Programs" / "kite" / "kite.exe"
        exe.write_text("")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(home), "KITE_CLI": ""}), mock.patch.object(kitecli.shutil, "which", return_value=None):
            self.assertEqual(kitecli.find_binary(), str(exe))
        with mock.patch.dict(os.environ, {"KITE_CLI": "C:/x/kite.exe"}):
            self.assertEqual(kitecli.find_binary(), "C:/x/kite.exe")
