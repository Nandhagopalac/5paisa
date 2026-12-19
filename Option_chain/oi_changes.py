"""History of the cumulative open interest (ATM +-3 strikes): one row every time the CE or PE total CHANGES.

5paisa's option chain only refreshes OI every so often (see the 'OI feed update' line of the OPEN INTEREST box), so the file is
short: it grows by a row at each real change, not every second. The change columns compare with the previous row of the same
strikes (a moving ATM changes the strikes and would fake a change, so those cells stay empty).
Saved to data/history/oi_changes.csv, only in market hours."""
import csv
from datetime import datetime
from pathlib import Path

import pandas as pd

from Option_chain.synthetic_future import HISTORY_PATH, INDIA_TIME, in_market_hours

OI_LOG = HISTORY_PATH.parent / "oi_changes.csv"
COLUMNS = ["time", "day", "expiry", "atm", "first_strike", "last_strike", "ce_oi", "pe_oi", "pe_minus_ce", "ce_change", "pe_change"]


def _last_row(path):
    try:
        with open(path, newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
        return rows[-1] if rows else None
    except OSError:
        return None


def record_change(summary, expiry, atm, now=None, path=OI_LOG):
    """Append a row when the CE / PE total differs from the last saved row of today. Returns True when a row was written."""
    now = now or datetime.now(INDIA_TIME)
    if not summary or not summary.get("available") or not in_market_hours(now):
        return False
    ce, pe = float(summary["ce"]), float(summary["pe"])
    strikes = sorted(summary["strikes"])
    last = _last_row(path)
    same_day = bool(last) and last["day"] == now.date().isoformat()
    if same_day and float(last["ce_oi"]) == ce and float(last["pe_oi"]) == pe and float(last["first_strike"]) == strikes[0] \
            and float(last["last_strike"]) == strikes[-1]:
        return False
    same_strikes = same_day and float(last["first_strike"]) == strikes[0] and float(last["last_strike"]) == strikes[-1]
    ce_change = f"{ce - float(last['ce_oi']):.0f}" if same_strikes else ""
    pe_change = f"{pe - float(last['pe_oi']):.0f}" if same_strikes else ""
    path.parent.mkdir(parents=True, exist_ok=True)
    new_file = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        if new_file:
            writer.writerow(COLUMNS)
        writer.writerow([f"{now:%H:%M:%S}", now.date().isoformat(), expiry, f"{float(atm):.0f}", f"{strikes[0]:.0f}", f"{strikes[-1]:.0f}",
                         f"{ce:.0f}", f"{pe:.0f}", f"{pe - ce:.0f}", ce_change, pe_change])
    return True


def load(path=OI_LOG):
    """All saved rows as a DataFrame (empty when there are none)."""
    try:
        frame = pd.read_csv(path)
    except (OSError, ValueError, pd.errors.EmptyDataError):
        return pd.DataFrame(columns=COLUMNS)
    return frame
