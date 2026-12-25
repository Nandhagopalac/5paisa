import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from NiceGUI_app import sensex_update as su

PAGE = [("Reliance Industries Ltd", 10.16), ("HDFC Bank Ltd", 8.12), ("Bharti Airtel Ltd", 7.55), ("ICICI Bank Ltd", 7.15),
        ("State Bank of India", 6.13), ("Tata Consultancy Services Ltd", 5.49), ("Bajaj Finance Ltd", 4.19),
        ("Larsen & Toubro Ltd", 3.58), ("Sun Pharmaceutical Industries Ltd", 3.15), ("Hindustan Unilever Ltd", 3.12),
        ("Kotak Mahindra Bank Ltd", 3.09), ("Infosys Ltd", 2.73), ("Axis Bank Ltd", 2.65), ("Mahindra & Mahindra Ltd", 2.65),
        ("Titan Company Ltd", 2.62), ("Maruti Suzuki India Ltd", 2.57), ("Adani Ports and Special Economic Zone Ltd", 2.55),
        ("Eternal Ltd", 2.40), ("HCL Technologies Ltd", 2.35), ("ITC Ltd", 2.32), ("UltraTech Cement Ltd", 2.12),
        ("Bharat Electronics Ltd", 1.88), ("NTPC Ltd", 1.87), ("Bajaj Finserv Ltd", 1.77),
        ("Power Grid Corporation of India Ltd", 1.51), ("Asian Paints Ltd", 1.46), ("InterGlobe Aviation Ltd", 1.27),
        ("Shriram Finance Ltd", 1.24), ("Tata Steel Ltd", 1.21), ("Tech Mahindra Ltd", 1.10)]


def page(rows=PAGE, stamp="Dec 24,2026"):
    body = "".join(f"<tr><td>{i}</td><td><a href='x'>{n.replace('&', '&amp;')}</a></td><td>{w:.2f}%</td></tr>"
                   for i, (n, w) in enumerate(rows, 1))
    return (f"<html><script>var a='9.99';</script><p>The weightage of HDFC BANK LTD is <b>8.17 %</b> as per the current market cap on {stamp}.</p>"
            f"<table>{body}</table><table><tr><td>Financial Services</td><td>34.00%</td></tr></table></html>")


class SensexUpdateTests(unittest.TestCase):
    def test_parse_matches_all_30_and_reads_the_date(self):
        rows, as_of = su.parse(page(), su.name_map())
        self.assertEqual(len(rows), 30)
        self.assertEqual(rows[0], ("RELIANCE", "Reliance Industries Ltd", 10.16))
        self.assertIn(("M&M", "Mahindra & Mahindra Ltd", 2.65), rows)
        self.assertEqual(as_of, date(2026, 12, 24))
        self.assertIsNone(su.check(rows))

    def test_update_writes_a_file_the_bse_tab_can_read(self):
        path = Path(tempfile.mkdtemp()) / "w.csv"
        ok, message = su.update(fetch=page, path=path, today=date(2026, 12, 25))
        self.assertTrue(ok, message)
        try:
            from NiceGUI_app import bse_tab
        except ImportError:
            self.skipTest("nicegui is not installed")
        weights, note = bse_tab.load_weights(path)
        self.assertEqual(len(weights), 30)
        self.assertEqual(weights["RELIANCE"], 10.16)
        self.assertIn("as_of: 2026-12-24", note)

    def test_bad_pages_never_replace_the_file(self):
        path = Path(tempfile.mkdtemp()) / "w.csv"
        path.write_text("OLD", encoding="utf-8")
        for fetch in (lambda: page(PAGE[:29]), lambda: page(PAGE[:29] + [("Some New Company Ltd", 1.1)]),
                      lambda: page([(n, w * 1.2) for n, w in PAGE]), lambda: "<html>blocked</html>"):
            ok, message = su.update(fetch=fetch, path=path)
            self.assertFalse(ok)
            self.assertEqual(path.read_text(encoding="utf-8"), "OLD")

        def down():
            raise OSError("no network")
        self.assertIn("no network", su.update(fetch=down, path=path)[1])

    def test_due_once_a_day_with_hourly_retries(self):
        today = date(2026, 12, 25)
        self.assertTrue(su.due({}, today))
        self.assertTrue(su.due({"day": "2026-12-24", "ok": True}, today))                  # yesterday's success does not count
        self.assertFalse(su.due({"day": "2026-12-25", "ok": True}, today))
        self.assertFalse(su.due({"day": "2026-12-25", "ok": False, "tries": 1, "at": 1000.0}, today, now=1100.0))
        self.assertTrue(su.due({"day": "2026-12-25", "ok": False, "tries": 1, "at": 1000.0}, today, now=5000.0))
        self.assertFalse(su.due({"day": "2026-12-25", "ok": False, "tries": 4, "at": 1000.0}, today, now=99999.0))


if __name__ == "__main__":
    unittest.main()
