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


class IvHistoryTests(unittest.TestCase):
    def frame(self):
        import pandas as pd
        rows = [{"recorded_at": "2026-12-04 09:20:00", "expiry": "2026-12-08", "spot": 25700.0, "strike": 25700.0,
                 "ce": 170.0, "pe": 120.0},
                {"recorded_at": "2026-12-04 09:25:00", "expiry": "2026-12-08", "spot": 25710.0, "strike": 25700.0,
                 "ce": 176.0, "pe": 116.0},
                {"recorded_at": "2026-12-04 09:30:00", "expiry": "2026-12-08", "spot": 25705.0, "strike": 25700.0,
                 "ce": 0.0, "pe": 118.0}]
        frame = pd.DataFrame(rows)
        frame["Time"] = pd.to_datetime(frame["recorded_at"])
        return frame

    def test_reading_ivs_and_bad_rows(self):
        ce, pe = iv.reading_ivs(self.frame().to_dict("records")[0])
        self.assertTrue(5 < ce < 40 and 5 < pe < 40)
        self.assertEqual(iv.reading_ivs({"recorded_at": "2026-12-04 09:20:00"}), (None, None))

    def test_history_gets_iv_columns_and_changes(self):
        data = view._with_iv(self.frame())
        self.assertEqual(list(data.columns[-4:]), ["ce_iv", "pe_iv", "iv", "iv_change"])
        self.assertTrue(data["iv_change"].isna().iloc[0])
        self.assertAlmostEqual(data["iv_change"].iloc[1], data["iv"].iloc[1] - data["iv"].iloc[0])
        table = view._iv_table(data)
        self.assertIn("CE IV %", table)
        self.assertEqual(table.count("<tr>"), 4)        # header + 3 readings (the unusable one shows dashes)


class IvChangeTests(unittest.TestCase):
    A = {"recorded_at": "2026-12-04 10:00:00", "expiry": "2026-12-08", "spot": 25700.0, "strike": 25700.0,
         "ce": 170.0, "pe": 120.0}
    B = {"recorded_at": "2026-12-04 10:05:00", "expiry": "2026-12-08", "spot": 25712.0, "strike": 25700.0,
         "ce": 178.0, "pe": 115.0}

    def test_three_steps_add_up_to_the_total(self):
        why = iv.explain_change(self.A, self.B)
        self.assertAlmostEqual(why["time"] + why["spot"] + why["repricing"], why["total"], places=6)
        self.assertGreater(why["time"], 0)                    # less time left, same prices: IV rises
        self.assertAlmostEqual(why["iv_after"] - why["iv_before"], why["total"], places=6)

    def test_only_the_clock_moving_is_all_time_effect(self):
        later = dict(self.B, spot=self.A["spot"], ce=self.A["ce"], pe=self.A["pe"])
        why = iv.explain_change(self.A, later)
        self.assertAlmostEqual(why["total"], why["time"], places=6)
        self.assertEqual((why["spot"], why["repricing"]), (0.0, 0.0))

    def test_a_new_atm_strike_gives_only_the_total(self):
        why = iv.explain_change(self.A, dict(self.B, strike=25750.0, ce=140.0, pe=150.0))
        self.assertIsNotNone(why["total"])
        self.assertEqual((why["time"], why["spot"], why["repricing"]), (None, None, None))

    def test_unusable_readings_give_none(self):
        self.assertIsNone(iv.explain_change(self.A, dict(self.B, ce=0.0)))
        self.assertIsNone(iv.explain_change(self.A, {}))

    def test_section_rows_and_table(self):
        import pandas as pd
        frame = pd.DataFrame([self.A, self.B, dict(self.B, recorded_at="2026-12-04 10:10:00", strike=25750.0,
                                                     ce=140.0, pe=150.0, spot=25740.0)])
        frame["Time"] = pd.to_datetime(frame["recorded_at"])
        rows = view._iv_changes(frame)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1]["driver"], "ATM strike moved")
        self.assertIn("Main driver", view._iv_change_table(rows))
