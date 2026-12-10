import unittest

from NiceGUI_app import panel_extra as pe


def row(*cells):
    return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + "</tr>"


class HighColumnTests(unittest.TestCase):
    def test_high_added_on_both_sides(self):
        banner = '<tr><td colspan="3">CALL</td><td></td><td colspan="3">PUT</td></tr>'
        html = ('<div><table style="border-collapse:collapse;width:100%;table-layout:fixed;margin:0">' + banner
                + row("CE Prev", "CE Chg %", "CE Ltp", "Strike", "PE Ltp", "PE Chg %", "PE Prev")
                + row(1, 2, 3, 100, 4, 5, 6) + "</table></div>")
        chain = [{"strike": 100, "ce": {"high": 9.5}, "pe": {"high": None}}]
        out = pe.add_high_columns(html, chain, 100)
        self.assertIn("CE High", out)
        self.assertIn("PE High", out)
        self.assertIn(">9.5<", out)
        self.assertEqual(out.count('colspan="4"'), 2)

    def test_unknown_layout_is_left_alone(self):
        self.assertEqual(pe.add_high_columns("<table><tr></tr></table>", [{}], 1), "<table><tr></tr></table>")


if __name__ == "__main__":
    unittest.main()
