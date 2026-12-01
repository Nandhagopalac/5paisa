import ast
import unittest
from pathlib import Path

import pandas as pd

from Option_chain import nifty_sectors as ns

ROOT = Path(__file__).resolve().parents[1]


def app_weights():
    tree = ast.parse((ROOT / "Streaming" / "nifty50_streamlit_app.py").read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", "") == "NIFTY50_WEIGHT_ESTIMATES":
            return ast.literal_eval(node.value)
    raise AssertionError("weights not found")


def make_rows():
    symbols = pd.read_csv(ROOT / "nifty50_trading_data.csv")["tradingsymbol"].str.strip()
    weights = app_weights()
    rows = [{"sym": s, "wt": weights.get(s), "ltp": 100.0, "pct": 1.0,
             "imp": weights[s] / 100 if s in weights else None} for s in symbols]
    return sorted(rows, key=lambda r: (r["wt"] is None, -(r["wt"] or 0), r["sym"]))


class SectorOrderTests(unittest.TestCase):
    def setUp(self):
        self.rows = make_rows()
        self.groups = ns.group_by_sector(self.rows, ns.load_sectors())

    def test_every_dashboard_stock_has_a_sector_and_appears_once(self):
        shown = [r["sym"] for g in self.groups for r in g["rows"]]
        self.assertEqual(sorted(shown), sorted(r["sym"] for r in self.rows))
        self.assertNotIn(ns.OTHER, [g["name"] for g in self.groups])

    def test_sectors_and_stocks_are_ordered_by_weight(self):
        totals = [g["wt"] for g in self.groups]
        self.assertEqual(totals, sorted(totals, reverse=True))
        for group in self.groups:
            weights = [r["wt"] for r in group["rows"]]
            self.assertEqual(weights, sorted(weights, reverse=True))
            self.assertAlmostEqual(group["pct"], 1.0)

    def test_the_weight_sorted_list_used_by_the_rules_is_unchanged(self):
        before = [r["sym"] for r in self.rows]
        ns.group_by_sector(self.rows, ns.load_sectors())
        self.assertEqual([r["sym"] for r in self.rows], before)
        self.assertEqual(before[:5], ["RELIANCE", "BHARTIARTL", "HDFCBANK", "ICICIBANK", "SBIN"])

    def test_two_columns_keep_the_order_and_whole_sectors(self):
        columns = ns.split_columns(self.groups, 2)
        self.assertEqual(len(columns), 2)
        self.assertEqual([g["name"] for c in columns for g in c], [g["name"] for g in self.groups])
        lines = [sum(1 + len(g["rows"]) for g in c) for c in columns]
        self.assertLessEqual(abs(lines[0] - lines[1]), 8, lines)
        self.assertEqual(ns.split_columns([], 2), [])

    def test_missing_sector_file_still_shows_every_stock(self):
        groups = ns.group_by_sector(self.rows, ns.load_sectors(ROOT / "no_such_file.csv"))
        self.assertEqual(sum(len(g["rows"]) for g in groups), len(self.rows))
        self.assertEqual(groups[-1]["name"], ns.OTHER)


if __name__ == "__main__":
    unittest.main()
