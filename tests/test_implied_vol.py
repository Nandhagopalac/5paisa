import unittest
from datetime import datetime

from Option_chain import implied_vol as iv
from Option_chain import synthetic_future_view as view

NOW = datetime(2026, 12, 4, 11, 0, tzinfo=iv.INDIA_TIME)


class ImpliedVolTests(unittest.TestCase):
    def test_price_to_vol_round_trip(self):
        for is_call in (True, False):
            price = iv.black76(25750, 25700, 0.02, 0.15, is_call)
            self.assertAlmostEqual(iv.implied_vol(price, 25750, 25700, 0.02, is_call), 15.0, places=1)

    def test_no_answer_when_price_cannot_be_matched(self):
        self.assertIsNone(iv.implied_vol(0, 25750, 25700, 0.02, True))
        self.assertIsNone(iv.implied_vol(10, 25750, 25700, 0.0, True))          # no time left
        self.assertIsNone(iv.implied_vol(1.0, 25750, 25700, 0.02, True))        # below intrinsic
        self.assertIsNone(iv.implied_vol("x", 25750, 25700, 0.02, True))

    def test_time_runs_to_1530_on_the_expiry_date(self):
        self.assertAlmostEqual(iv.years_to_expiry("2026-12-08", NOW) * 365, 4 + 4.5 / 24, places=3)
        self.assertEqual(iv.years_to_expiry("2026-12-01", NOW), 0.0)

    def test_without_spot_the_synthetic_future_makes_ce_and_pe_agree(self):
        ce, pe = iv.strike_ivs(25700, 167.0, 113.75, "2026-12-08", NOW)
        self.assertEqual(ce, pe)
        self.assertTrue(5 < ce < 40)

    def test_with_spot_ce_and_pe_have_their_own_iv(self):
        ce, pe = iv.strike_ivs(25700, 167.0, 113.75, "2026-12-08", NOW, spot=25698.9)
        self.assertNotEqual(ce, pe)
        self.assertGreater(ce, pe)           # synthetic future above the spot forward: the call is the dearer leg
        self.assertTrue(all(5 < x < 60 for x in (ce, pe)))


class IvColumnTests(unittest.TestCase):
    def test_live_table_has_an_iv_column_history_table_does_not(self):
        rows = [{"time": "ATM 11:00:00", "strike": 25700, "ce": 167.0, "pe": 113.75, "spot": 25698.9}]
        with_iv = view._calc_table(view._calc_rows(rows, expiry="2026-12-08", now=NOW))
        without = view._calc_table(view._calc_rows(rows))
        self.assertIn("CALL IV %", with_iv)
        self.assertIn("PUT IV %", with_iv)
        self.assertNotIn("IV %", without)
        self.assertIn("Strike + Intrinsic", with_iv)
        self.assertIn("margin:0", with_iv)


if __name__ == "__main__":
    unittest.main()
