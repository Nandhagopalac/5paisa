"""Saves what the two Live-tab races see, every 5 seconds in market hours, so that later it can be checked which one gave the
earlier and the better signal (see race_study.py). One row: time, NIFTY spot, the deep in-the-money intrinsic (CE, PE) and the
deep out-of-the-money price (CE, PE) with each race's lead and verdict. Saved to data/history/race_log.csv; never written for
demo prices. Information only: nothing here places or changes an order."""
import csv
from datetime import datetime
from pathlib import Path

from NiceGUI_app import profile
from Option_chain.synthetic_future import HISTORY_PATH, INDIA_TIME, in_market_hours

RACE_LOG = HISTORY_PATH.parent / "race_log.csv"
COLUMNS = ["day", "time", "spot", "atm", "itm_ce", "itm_pe", "itm_lead", "itm_verdict",
           "otm_ce", "otm_pe", "otm_lead", "otm_verdict"]
EVERY_SECONDS = 5


def _num(value):
    return "" if value is None else round(float(value), 2)


def record(samples, now=None, path=RACE_LOG):
    """Append one row (at most every 5 s). Returns True when a row was written."""
    now = now or datetime.now(INDIA_TIME)
    if not samples or not in_market_hours(now) or now.second % EVERY_SECONDS:
        return False
    last = samples[-1]
    itm, otm = profile.race(samples), profile.race(samples, otm=True)
    if not itm and not otm:
        return False
    itm, otm = itm or {}, otm or {}
    row = {"day": now.date().isoformat(), "time": now.strftime("%H:%M:%S"), "spot": _num(last.get("spot")),
           "atm": _num(min(last["values"], key=lambda k: abs(k - (last.get("spot") or k)))),
           "itm_ce": _num(itm.get("now_ce")), "itm_pe": _num(itm.get("now_pe")), "itm_lead": _num(itm.get("lead")),
           "itm_verdict": itm.get("verdict", ""),
           "otm_ce": _num(otm.get("now_ce")), "otm_pe": _num(otm.get("now_pe")), "otm_lead": _num(otm.get("lead")),
           "otm_verdict": otm.get("verdict", "")}
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.is_file() or path.stat().st_size == 0
        if not new:
            with open(path, "rb") as handle:        # one row per second at most: skip a repeat of the last written time
                handle.seek(max(0, path.stat().st_size - 200))
                tail = handle.read().decode("utf-8", "ignore").strip().splitlines()[-1].split(",")
            if tail[:2] == [row["day"], row["time"]]:
                return False
        with open(path, "a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS)
            if new:
                writer.writeheader()
            writer.writerow(row)
        return True
    except OSError:
        return False
