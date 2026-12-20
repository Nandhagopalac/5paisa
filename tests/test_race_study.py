import csv
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from NiceGUI_app import profile, race_log, race_study
from Option_chain.synthetic_future import INDIA_TIME


def chain(otm_ce=10.0):
    rows = [{"strike": k, "ce": {"ltp": 200.0}, "pe": {"ltp": 200.0}} for k in range(25000, 26401, 50)]
    for row in rows:
        if row["strike"] == 26200:
            row["ce"]["ltp"] = otm_ce
    return rows


class RecordTests(unittest.TestCase):
    def test_writes_every_five_seconds_in_market_hours_only(self):
        folder = tempfile.TemporaryDirectory()
        path = Path(folder.name) / "race_log.csv"
        samples = profile.new_samples()
        for i in range(30):
            samples.append(profile.make_sample(f"10:00:{i:02d}", 25700.0, 25700.0, chain(10.0 + i * 0.1)))
        at = lambda hh, mm, ss: datetime(2026, 12, 21, hh, mm, ss, tzinfo=INDIA_TIME)      # a Monday
        self.assertTrue(race_log.record(samples, at(10, 0, 25), path))
        self.assertFalse(race_log.record(samples, at(10, 0, 25), path))     # the same second again
        self.assertFalse(race_log.record(samples, at(10, 0, 26), path))     # not a 5-second mark
        self.assertFalse(race_log.record(samples, at(7, 0, 25), path))      # before the market
        with open(path, newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["spot"], "25700.0")
        self.assertEqual(list(rows[0]), race_log.COLUMNS)


def log_rows(spots, itm, otm, start=36000, step=30):
    return [{"day": "2026-12-21", "time": "x", "t": start + i * step, "spot": s, "itm_verdict": a, "otm_verdict": b}
            for i, (s, a, b) in enumerate(zip(spots, itm, otm))]


class StudyTests(unittest.TestCase):
    def test_events_are_the_moments_a_signal_starts_or_flips(self):
        rows = log_rows([1] * 6, ["", "CE", "CE", "", "PE", "PE"], [""] * 6)
        self.assertEqual(race_study.events(rows, "itm"), [(1, "CE"), (4, "PE")])

    def test_forward_move_has_the_signal_direction(self):
        spots = [100 + i for i in range(40)]            # rises 1 point per 30 s
        rows = log_rows(spots, ["CE"] + [""] * 39, ["PE"] + [""] * 39)
        self.assertEqual(race_study.forward_move(rows, 0, "CE", 60), 2.0)
        self.assertEqual(race_study.forward_move(rows, 0, "PE", 60), -2.0)
        self.assertIsNone(race_study.forward_move(rows, 35, "CE", 600))      # not enough rows after it

    def test_win_rate_and_who_is_first(self):
        spots = [100 + i for i in range(40)]
        rows = log_rows(spots, [""] * 4 + ["CE"] * 36, [""] * 2 + ["CE"] * 38)    # out-of-the-money fires 60 s earlier
        result = race_study.study({"2026-12-21": rows})
        self.assertEqual(result["otm"]["count"], 1)
        self.assertEqual(result["otm"][60][:2], (1, 100.0))
        self.assertEqual(result["both"]["count"], 1)
        first = race_study.who_first({"2026-12-21": rows})
        self.assertEqual(first["otm"], [60])
        self.assertEqual(first["itm"], [])

    def test_report_without_data_explains_itself(self):
        self.assertIn("No race log yet", race_study.report({}))
        self.assertIn("Race study", race_study.report({"2026-12-21": log_rows([1, 2], ["", ""], ["", ""])}))


if __name__ == "__main__":
    unittest.main()
