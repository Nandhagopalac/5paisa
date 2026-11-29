import contextlib
import io
import tempfile
import time
import types
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from Option_chain.synthetic_future import INDIA_TIME
from Rulebased_trading import config, hotkey, trader
from tests.test_rulebased_trading import rows, snap
from tests.test_synthetic_future import make_contracts

NOW = datetime(2026, 12, 1, 10, 0, 2, tzinfo=INDIA_TIME)
SIGNALS = rows(("BUY", "NO BUY"), ("BUY", "NO BUY"), ("BUY", "NO BUY"))


class Console:
    def __init__(self, keys):
        self.keys = list(keys)

    def kbhit(self):
        return bool(self.keys)

    def getwch(self):
        return self.keys.pop(0)


class WindowsConsole(Console):
    """After the arrow prefix, the key code is waiting but kbhit() does not report it."""

    def kbhit(self):
        return bool(self.keys) and self.keys[0] not in ("H", "P", "K", "M")


class Orderer:
    def __init__(self, ok=True):
        self.ok, self.sent = ok, []

    def place(self, code, qty, intraday):
        self.sent.append((code, qty))
        return self.ok, "1" if self.ok else "", "accepted" if self.ok else "no clear answer", 1.0


class KeyTests(unittest.TestCase):
    def test_all_four_arrows_and_nothing_else(self):
        for code in "HPKM":
            self.assertTrue(hotkey.read_arrow(Console(["\xe0", code])))
        self.assertFalse(hotkey.read_arrow(Console(["y", "H", "\r", "\x00", ";"])))   # letters, Enter, F1

    def test_arrow_found_when_kbhit_hides_the_second_half(self):
        for code in "HPKM":
            self.assertTrue(hotkey.read_arrow(WindowsConsole(["\xe0", code])))

    def test_held_key_counts_once(self):
        gate = hotkey.PressGate()
        held = [0, 0.5] + [0.5 + i * 0.03 for i in range(1, 200)]
        self.assertEqual(sum(gate.accept(t) for t in held), 1)
        self.assertTrue(gate.accept(held[-1] + 1.2))


class PressTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.history = Path(folder.name)
        self.cfg = config.Settings(confirm_order=True, market_hours_only=True, max_orders=2)
        self.snapshot = dict(snap(), spot=25367.5)
        original_log = trader.log_trade
        for name, value in {
            "HISTORY_DIR": self.history,
            "load_current_settings": lambda e: (self.cfg, ""),
            "read_signal_rows": lambda day, **k: SIGNALS,
            "read_snapshot": lambda *a, **k: (self.snapshot, 0),
            "log_trade": lambda record: original_log(record, self.history),
            "press_key": lambda prompt: self.fail("asked for Y"),
        }.items():
            patch = mock.patch.object(trader, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def make(self, orderer):
        contracts = make_contracts()
        expiry = sorted(contracts["Expiry"].unique())[0]
        return hotkey.HotkeyTrader(types.SimpleNamespace(live=True), contracts, expiry, orderer)

    def press(self, app, moment=NOW):
        with contextlib.redirect_stdout(io.StringIO()):
            return app.press(moment)

    def test_one_press_sends_without_y(self):
        orderer = Orderer()
        self.assertTrue(self.press(self.make(orderer)))
        self.assertEqual(len(orderer.sent), 1)

    def test_blocked_presses_send_nothing(self):
        orderer = Orderer()
        app = self.make(orderer)
        self.snapshot = dict(snap(net=-0.5), spot=25367.5)       # a rule fails
        self.assertFalse(self.press(app))
        self.snapshot = None                                     # dashboard stopped
        self.assertFalse(self.press(app))
        self.snapshot = dict(snap(), spot=25367.5)
        self.assertFalse(self.press(app, NOW.replace(hour=16)))  # outside market hours / stale signals
        self.assertEqual(orderer.sent, [])

    def test_daily_limit_counts_unclear_orders_and_survives_restart(self):
        orderer = Orderer(ok=False)
        app = self.make(orderer)
        self.press(app)
        self.press(app)
        self.assertFalse(self.press(app))
        self.assertFalse(self.press(self.make(orderer)))         # restarted
        self.assertEqual(len(orderer.sent), 2)

    def test_log_error_after_send_still_counts(self):
        self.cfg = config.Settings(max_orders=1)
        orderer = Orderer()
        app = self.make(orderer)
        with mock.patch.object(trader, "log_trade", side_effect=PermissionError("open in Excel")):
            self.press(app)
            self.assertFalse(self.press(app))
        self.assertEqual(len(orderer.sent), 1)


if __name__ == "__main__":
    unittest.main()
