import random
import tempfile
import unittest
from pathlib import Path

import pandas as pd

from Option_chain import signal_cache as sc
from Option_chain import synthetic_future_cum_intrinsic as ci
from Option_chain import synthetic_future_signal_history as sh


def make_log(rows):
    random.seed(11)
    lines, strike, ce, pe = [",".join(ci.LOG_COLUMNS)], 25700, 20.0, 0.0
    for i in range(rows):
        if i % 37 == 0:
            strike += random.choice((-50, 50))
        ce = max(0.0, ce + random.uniform(-4, 5))
        pe = max(0.0, pe + random.uniform(-3, 3)) if i % 5 else 0.0
        minute = 15 + i // 60
        lines.append(f"{9 + minute // 60:02d}:{minute % 60:02d}:{i % 60:02d},25700,{strike},170,120,"
                     f"{ce:.2f},{pe:.2f},NO BUY,NO BUY,{i},{i}")
    return lines


class SignalCacheTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "log.csv"

    def old(self):
        frame = sh.apply_rule(pd.read_csv(self.path, on_bad_lines="skip"))
        return frame, sh.summarize(frame), sh.shown_rows(frame)

    def check(self, cache):
        cache.update()
        frame, summary, shown = self.old()
        self.assertEqual(cache.count, len(frame))
        self.assertEqual([cache.ce_signal, cache.pe_signal], [list(frame["ce_signal"]), list(frame["pe_signal"])])
        new = cache.summary()
        self.assertEqual({k: new[k] for k in ("seconds", "ce_buys", "pe_buys", "both")},
                         {k: summary[k] for k in ("seconds", "ce_buys", "pe_buys", "both")})
        if len(summary["by_slot"]):
            pd.testing.assert_frame_equal(new["by_slot"].reset_index(drop=True),
                                          summary["by_slot"].reset_index(drop=True), check_dtype=False)
        else:
            self.assertTrue(new["by_slot"].empty)
        for buy_only in (False, True):
            old_rows = (frame[(frame.ce_signal == 'BUY') | (frame.pe_signal == 'BUY')] if buy_only else frame).iloc[::-1].head(50)
            got = cache.newest(50, buy_only)
            self.assertEqual(list(got["time"]), list(old_rows["time"]))
            self.assertEqual(list(got["ce_signal"]), list(old_rows["ce_signal"]))
            self.assertEqual(list(got["cum_pe"]), list(old_rows["cum_pe"]))

    def test_same_answers_as_the_full_recalculation_while_the_file_grows(self):
        lines = make_log(900)
        cache = sc.DaySignals(self.path)
        self.assertEqual(cache.update(), 0)                       # no file yet
        for upto in (1, 2, 40, 300, 301, 899, 901):
            self.path.write_text("\n".join(lines[:upto]) + "\n", encoding="utf-8")
            self.check(cache)
        self.assertGreater(cache.ce_buys, 0)

    def test_half_written_last_line_waits_for_its_newline(self):
        lines = make_log(50)
        text = "\n".join(lines) + "\n"
        self.path.write_text(text[:-9], encoding="utf-8")          # cut in the middle of the last line
        cache = sc.DaySignals(self.path)
        self.assertEqual(cache.update(), 49)
        self.path.write_text(text, encoding="utf-8")
        self.assertEqual(cache.update(), 50)
        self.check(cache)

    def test_replaced_file_and_changed_rule_start_again(self):
        self.path.write_text("\n".join(make_log(200)) + "\n", encoding="utf-8")
        cache = sc.DaySignals(self.path)
        cache.update()
        self.path.write_text("\n".join(make_log(30)) + "\n", encoding="utf-8")
        self.assertEqual(cache.update(), 30)
        self.check(cache)
        saved = ci.LOOKBACK
        try:
            ci.LOOKBACK = saved + 3
            cache.update()
            self.check(cache)
        finally:
            ci.LOOKBACK = saved

    def test_empty_limit_and_bad_lines(self):
        lines = make_log(20)
        lines.insert(5, "09:20:05,1,2,3,4,5,6,7,8,9,10,11,12")      # too many fields: skipped
        self.path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        cache = sc.DaySignals(self.path)
        cache.update()
        self.assertEqual(cache.count, 20)
        self.assertTrue(cache.newest(0).empty)


if __name__ == "__main__":
    unittest.main()
