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
        self.sectors = ns.load_sectors()
        self.shown = ns.listed_rows(self.rows, self.sectors)
        self.groups = ns.group_by_sector(self.shown, self.sectors)

    def test_only_stocks_in_the_csv_are_listed_once(self):
        shown = [r["sym"] for g in self.groups for r in g["rows"]]
        self.assertEqual(len(shown), len(set(shown)))
        self.assertEqual(set(self.rows_syms()) - set(shown), {"INDUSINDBK", "HEROMOTOCO", "WIPRO"})
        self.assertNotIn(ns.OTHER, [g["name"] for g in self.groups])
        financials = next(g for g in self.groups if g["name"] == "Financial Services")
        self.assertNotIn("INDUSINDBK", [r["sym"] for r in financials["rows"]])

    def test_bse_indigo_maxhealth_are_in_the_dashboard_list_and_sectors(self):
        shown = {r["sym"]: g["name"] for g in self.groups for r in g["rows"]}
        self.assertEqual(shown["BSE"], "Financial Services")
        self.assertEqual(shown["INDIGO"], "Services")
        self.assertEqual(shown["MAXHEALTH"], "Healthcare")
        self.assertEqual(shown["TATAMOTORS"], "Automobile and Auto Components")
        self.assertEqual(len(self.groups), 15)
        self.assertEqual(len(shown), 50)

    def test_shade_follows_the_size_and_direction_of_the_change(self):
        cases = [(None, "flat"), (0, "flat"), (0.04, "flat"), (-0.09, "flat"), (0.10, "up1"), (-0.10, "dn1"),
                 (0.49, "up1"), (-0.49, "dn1"), (0.50, "up2"), (-0.50, "dn2"), (-0.99, "dn2"),
                 (1.00, "up3"), (-1.00, "dn3"), (-2.63, "dn3"), (2.17, "up3")]
        for value, expected in cases:
            self.assertEqual(ns.shade(value), expected, value)
        self.assertEqual(ns.shade(0.0999), "flat" if round(0.0999, 2) < 0.10 else "up1")
        self.assertEqual(ns.shade(0.495), ns.shade(round(0.495, 2)))     # judged on the number shown

    def rows_syms(self):
        return [r["sym"] for r in self.rows]

    def test_sectors_and_stocks_are_ordered_by_weight(self):
        totals = [g["wt"] for g in self.groups]
        self.assertEqual(totals, sorted(totals, reverse=True))
        for group in self.groups:
            weights = [r["wt"] for r in group["rows"]]
            known = [w for w in weights if w is not None]
            self.assertEqual(known, sorted(known, reverse=True))
            self.assertEqual(weights[:len(known)], known)      # stocks without a weight come last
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
        none = ns.load_sectors(ROOT / "no_such_file.csv")
        groups = ns.group_by_sector(ns.listed_rows(self.rows, none), none)
        self.assertEqual(sum(len(g["rows"]) for g in groups), len(self.rows))
        self.assertEqual(groups[-1]["name"], ns.OTHER)


if __name__ == "__main__":
    unittest.main()
