import unittest

from NiceGUI_app import profile


def chain(spot_f):
    rows = []
    for k in range(25100, 26101, 50):
        diff = spot_f - k               # CE - PE of a consistent chain
        rows.append({"strike": k, "ce": {"ltp": 200 + max(diff, 0)}, "pe": {"ltp": 200 + max(-diff, 0)}})
    return rows


class ProfileTests(unittest.TestCase):
    def test_sides_and_flip(self):
        sample = profile.make_sample("09:20:00", 25574.0, 25588.0, chain(25588.0))
        self.assertGreater(sample["values"][25500.0], 0)      # strike below the future: CE side
        self.assertLess(sample["values"][25650.0], 0)         # above: PE side
        line = profile.side_line(sample)
        self.assertIn("CE side", line)
        self.assertIn("PE side", line)
        self.assertIn("25,588.00", line)

    def test_build_moves_with_the_price(self):
        samples = profile.new_samples()
        for i, f in enumerate((25588.0, 25600.0, 25640.0)):
            samples.append(profile.make_sample(f"09:20:0{i}", f, f, chain(f)))
        data = profile.build(samples)
        self.assertEqual(len(data["x"]), 3)
        self.assertEqual(len(data["path"]), 3)
        self.assertGreaterEqual(data["path"][2][1], data["path"][0][1])   # the flip strike moved up with the price
        options = profile.chart_options(data)
        self.assertEqual(options["series"][0]["type"], "heatmap")

    def test_empty_and_missing_prices(self):
        self.assertIsNone(profile.build(profile.new_samples()))
        self.assertIsNone(profile.make_sample("x", 1, 1, [{"strike": 1, "ce": {"ltp": None}, "pe": {"ltp": 3}}]))


class TableTests(unittest.TestCase):
    def test_table_has_both_sides_atm_and_changes(self):
        samples, highs = profile.new_samples(), profile.new_highs()
        for i, f in enumerate((25588.0, 25588.0, 25610.0)):
            sample = profile.make_sample(f"09:20:{i * 30:02d}", f - 14, f, chain(f))
            samples.append(sample)
            profile.update_highs(highs, "2026-12-18", sample)
        html = profile.table_html(samples, highs, seconds=30)
        self.assertIn("CE Intrinsic", html)
        self.assertIn("PE Intrinsic", html)
        self.assertIn("#f0a868", html)                 # the ATM row
        self.assertIn("+22.00", html)                  # strike 25500: 88 -> 110 over the last 30 s
        self.assertGreater(highs["ce"][25500.0], 100)
        self.assertEqual(profile.table_html(profile.new_samples(), highs), "")


if __name__ == "__main__":
    unittest.main()
