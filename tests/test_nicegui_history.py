import unittest
from datetime import date, datetime, timedelta

import pandas as pd

try:
    from NiceGUI_app import history_tab as ht
except ImportError:   # NiceGUI is optional: the Streamlit app does not need it
    ht = None
from Option_chain import synthetic_future as sf


def history_frame():
    rows, t = [], datetime(2026, 12, 8, 9, 15)
    for i in range(20):
        spot, ce, pe = 25600 + i, 110.0 - i * 0.2, 105.0 - i * 0.1
        rows.append({"Time": t, "recorded_at": t.isoformat(), "spot": spot, "atm": 25600, "mode": "ATM", "strike": 25600.0,
                     "ce": ce, "pe": pe, "synthetic": 25600 + ce - pe, "ce_extrinsic": ce, "pe_extrinsic": pe,
                     "total_extrinsic": ce + pe, "straddle": ce + pe, "expiry": "2026-12-15"})
        t += timedelta(minutes=5)
    return pd.DataFrame(rows)


@unittest.skipIf(ht is None, "nicegui is not installed")
class HistoryTabTests(unittest.TestCase):
    def test_frame_table_formats_and_escapes(self):
        frame = pd.DataFrame({"A": [1234.5, None], "B": ["<x>", "y"]})
        out = ht.frame_table(frame, {"A": "{:,.2f}"})
        self.assertIn("1,234.50", out)
        self.assertIn("&lt;x&gt;", out)
        self.assertIn(">-<", out)

    def test_history_blocks_build_charts_iv_and_changes(self):
        cache = {}
        out = ht.history_blocks(history_frame(), date(2026, 12, 8), ht.view.FOLLOW_ATM, "Every 5 minutes", cache)
        for key in ("head", "charts", "iv", "changes", "calc"):
            self.assertTrue(out[key], key)
        self.assertIn("Spot vs synthetic future", out["charts"])
        self.assertIn("Implied volatility", out["iv"])

    def test_empty_choice_says_so(self):
        out = ht.history_blocks(history_frame(), date(2026, 12, 8), "25,700", "Every 5 minutes", {})
        self.assertIn("No readings", out["head"])

    def test_keep_options_keeps_value(self):
        class Select:
            value = "b"
            def set_options(self, options):
                self.options = options
        s = Select()
        ht.keep_options(s, ["a", "b", "c"])
        self.assertEqual(s.value, "b")
        ht.keep_options(s, ["a", "c"])
        self.assertEqual(s.value, "a")


if __name__ == "__main__":
    unittest.main()
