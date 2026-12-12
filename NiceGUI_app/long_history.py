"""NIFTY month-end closes for the years before the reference sheet (2019), from 5paisa's daily candles.

One request per year, in the background, once: every finished year is saved (data/history/nifty_month_closes_old.csv) together with the
list of years already asked for, so the next start needs no requests. The Streamlit page does not read this file."""
import json
import threading
import time
from datetime import date
from pathlib import Path

from Option_chain import nifty_history_view as nh
from Option_chain import nifty_monthly_returns as nm
from Option_chain.synthetic_future import SPOT_REQUEST

OLD_PATH = Path(nm.CLOSES_PATH).with_name("nifty_month_closes_old.csv")
DONE_PATH = OLD_PATH.with_suffix(".done.json")
YEARS_SHOWN = 20
LAST_BACKFILL_YEAR = 2018        # 2019 onwards comes from the reference sheet and the normal daily candles


def wanted_years(today, years=YEARS_SHOWN):
    """The years to ask for: one before the first year shown (its December is the base of January) up to 2018."""
    return list(range(today.year - years, LAST_BACKFILL_YEAR + 1))


def fetch_year(client, year, today):
    daily = nh.clean_daily(client.historical_data(SPOT_REQUEST["Exch"], SPOT_REQUEST["ExchType"], SPOT_REQUEST["ScripCode"], "1d",
                                                  f"{year}-01-01", f"{year}-12-31"))
    closes, _ = nm.month_closes(daily, today)
    return {key: value for key, value in closes.items() if key[0] == year}


def load(old_path=None, done_path=None):
    try:
        done = set(json.loads(Path(done_path or DONE_PATH).read_text()))
    except (OSError, ValueError):
        done = set()
    try:
        closes = nm.load_saved(old_path or OLD_PATH)
    except Exception:   # an unreadable file is fetched again
        closes, done = {}, set()
    return closes, done


def save(closes, done, old_path=None, done_path=None):
    nm.save_closes(closes, old_path or OLD_PATH)
    Path(done_path or DONE_PATH).write_text(json.dumps(sorted(done)))


def backfill(client, today, old_path=None, done_path=None, pause=1.0, progress=None):
    """Ask 5paisa for every wanted year not asked for before. Returns (closes, years with no candles, error text)."""
    closes, done = load(old_path, done_path)
    empty, error = [], ""
    for year in wanted_years(today):
        if year in done:
            continue
        try:
            got = fetch_year(client, year, today)
        except ValueError:          # 5paisa answered with no usable candles: that year is not available
            got = {}
        except Exception as problem:   # network / login trouble: try again next time, keep what we have
            error = f"{type(problem).__name__}: {problem}"
            break
        closes.update(got)
        done.add(year)
        if not got:
            empty.append(year)
        save(closes, done, old_path, done_path)
        if progress:
            progress(year)
        time.sleep(pause)
    return closes, empty, error


class Backfill:
    """Runs backfill() once in a thread; the page reads .closes / .note whenever it redraws."""
    def __init__(self):
        self.closes, self.note, self.running, self.started = load()[0], "", False, False

    def start(self, client, today):
        if self.started:
            return
        self.started = True
        self.running = True

        def work():
            try:
                self.closes, empty, error = backfill(client, today, progress=lambda year: setattr(self, "note", f"older years: loaded {year}..."))
                parts = []
                if empty:
                    parts.append("5paisa has no candles for " + ", ".join(str(y) for y in empty))
                if error:
                    parts.append("could not load the rest yet (" + error + ")")
                self.note = "; ".join(parts)
                self.started = not error     # on an error the next redraw after a while tries again
            finally:
                self.running = False

        threading.Thread(target=work, daemon=True).start()
