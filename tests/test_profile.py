import unittest

from NiceGUI_app import profile


def chain(spot_f):
    rows = []
    for k in range(25000, 26401, 50):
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
        self.assertIn(">CE Intr<", html)
        self.assertIn(">PE Chg 1m<", html)
        self.assertIn("#f0a868", html)                 # the ATM row
        self.assertIn("+22.00", html)                  # strike 25500: 88 -> 110 over the last 30 s
        self.assertGreater(highs["ce"][25500.0], 100)
        self.assertEqual(profile.table_html(profile.new_samples(), highs), "")


if __name__ == "__main__":
    unittest.main()


class RaceTests(unittest.TestCase):
    def feed(self, futures):
        samples = profile.new_samples()
        for i, f in enumerate(futures):
            samples.append(profile.make_sample(f"09:{20 + i // 60:02d}:{i % 60:02d}", f - 14, f, chain(f)))
        return samples

    def test_ce_wins_when_the_future_climbs(self):
        r = profile.race(self.feed([25700.0 + i * 0.2 for i in range(150)]))      # +30 pts in 150 s
        self.assertEqual(r["verdict"], "CE")
        self.assertGreater(r["gain_ce"], 0)
        self.assertLess(r["gain_pe"], 0)
        self.assertIn("BUY CE", profile.race_html(r))

    def test_pe_wins_when_it_falls_and_level_gives_no_signal(self):
        self.assertEqual(profile.race(self.feed([25700.0 - i * 0.2 for i in range(150)]))["verdict"], "PE")
        level = profile.race(self.feed([25700.0 + (i % 2) * 0.1 for i in range(150)]))
        self.assertEqual(level["verdict"], "")
        self.assertIn("NO SIGNAL", profile.race_html(level))

    def test_needs_some_history(self):
        r = profile.race(self.feed([25700.0, 25710.0, 25720.0]))
        self.assertFalse(r["ready"])
        self.assertIn("collecting data", profile.race_html(r))
        self.assertIsNone(profile.race(profile.new_samples()))


class OtmRaceTests(unittest.TestCase):
    def feed(self, steps):
        """Deep out-of-the-money prices: the CE strike (ATM+100) price moves by `ce` per second, the PE strike (ATM-100) by `pe`."""
        samples = profile.new_samples()
        for i, (ce, pe) in enumerate(steps):
            rows = [{"strike": k, "ce": {"ltp": 200.0}, "pe": {"ltp": 200.0}} for k in range(25000, 26401, 50)]
            for row in rows:
                if row["strike"] == 25800:
                    row["ce"]["ltp"] = 10.0 + ce * i
                if row["strike"] == 25600:
                    row["pe"]["ltp"] = 10.0 + pe * i
            samples.append(profile.make_sample(f"09:{20 + i // 60:02d}:{i % 60:02d}", 25700.0, 25700.0, rows))
        return samples

    def test_uses_the_prices_of_the_far_strikes(self):
        r = profile.race(self.feed([(0.02, 0.0)] * 150), otm=True)
        self.assertEqual((r["k_ce"], r["k_pe"]), (25800.0, 25600.0))
        self.assertEqual(r["verdict"], "CE")
        self.assertGreater(r["gain_ce"], 1.0)
        self.assertIn("out-of-the-money price", profile.race_html(r))
        self.assertIn("BUY CE", profile.race_html(r))

    def test_pe_wins_and_level_gives_no_signal(self):
        self.assertEqual(profile.race(self.feed([(0.0, 0.02)] * 150), otm=True)["verdict"], "PE")
        self.assertEqual(profile.race(self.feed([(0.0, 0.0)] * 150), otm=True)["verdict"], "")

    def test_both_races_are_shown_side_by_side(self):
        html = profile.races_html(self.feed([(0.02, 0.0)] * 150))
        self.assertIn("in-the-money intrinsic", html)
        self.assertIn("out-of-the-money price", html)


    def test_strikes_follow_the_synthetic_future_not_the_spot(self):
        samples = profile.new_samples()
        rows = [{"strike": k, "ce": {"ltp": 50.0}, "pe": {"ltp": 50.0}} for k in range(25000, 26401, 50)]
        samples.append(profile.make_sample("10:00:00", 25700.0, 25800.0, rows))     # spot 25,700 but synthetic future 25,800
        r = profile.race(samples, otm=True)
        self.assertEqual((r["k_ce"], r["k_pe"]), (25900.0, 25700.0))                  # 25,800 +- 100
        self.assertEqual(profile.race(samples)["k_ce"], 25200.0)                     # in the money still uses the spot (25,700 - 500)
