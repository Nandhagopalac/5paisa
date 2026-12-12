"""NIFTY month-end closes of the finished years, from 5paisa's daily candles (the table is calculated from these, not typed in).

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


def wanted_years(today, years=YEARS_SHOWN):
    """The years to ask for: one before the first year shown (its December is the base of January) up to last year.
    The running year comes from the normal daily candles (the last 400 days)."""
    return list(range(today.year - years, today.year))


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


# ---- the table (a copy of nifty_monthly_returns.table_html whose month cells can be clicked) and the details of one month ----
import html as _html
from datetime import timedelta

import pandas as pd

TABLE_HEAD = "padding:7px 8px;font-size:12px;color:#64748b;background:#fff8f1;text-align:right;font-weight:600;"
TABLE_CELL = ("padding:7px 8px;border-top:1px solid #edf0f5;font-size:13px;text-align:right;"
              "font-variant-numeric:tabular-nums;white-space:nowrap;")


def table_html(cells, annual, live, today):
    def cell(value, moving, year=None, month=None, extra=""):
        if value is None:
            return f'<td style="{TABLE_CELL}color:#64748b;{extra}">NA</td>'
        colour = "#dc4c4c" if value < 0 else "#3f9d0b"
        mark = "outline:2px dashed #2563eb;outline-offset:-3px;font-weight:700;" if moving else ""
        click = (f' onclick="emitEvent(\'month_click\', {{year: {year}, month: {month}}})" title="click for the open, high, low, close"'
                 if month else "")
        return f'<td{click} style="{TABLE_CELL}color:{colour};{mark}{"cursor:pointer;" if month else ""}{extra}">{value:.2f}%</td>'

    body = ""
    for year in sorted({y for y, _ in cells} | {today.year}, reverse=True):
        body += f'<tr><td style="{TABLE_CELL}text-align:left;color:#1e293b;font-weight:600">{year}</td>'
        body += "".join(cell(cells.get((year, m)), (year, m) in live, year, m) for m in range(1, 13))
        body += cell(annual.get(year), year in live, extra="background:#f8fafc;font-weight:700;") + "</tr>"
    heads = f'<th style="{TABLE_HEAD}text-align:left">Year</th>' + "".join(
        f'<th style="{TABLE_HEAD}">{_html.escape(name)}</th>' for name in nm.MONTHS + ["Annually"])
    return ('<div><table style="border-collapse:collapse;width:100%;min-width:860px;font-family:sans-serif;background:#fff">'
            f'<tr>{heads}</tr>{body}</table></div>')


def month_details(client, year, month, today):
    """The numbers behind one table cell, from 5paisa's daily candles: first/last trading day of the month, the month's open, high, low
    and close, the previous month's close and both percentages. Raises if 5paisa has no candles for the month."""
    first = date(year, month, 1)
    last = date(year, month, calendar_days(year, month))
    start = first - timedelta(days=12)            # enough days before the month to find the previous month's last close
    frame = nh.clean_daily(client.historical_data(SPOT_REQUEST["Exch"], SPOT_REQUEST["ExchType"], SPOT_REQUEST["ScripCode"], "1d",
                                                  f"{start}", f"{min(last, today)}"))
    inside = frame[(frame["date"] >= first) & (frame["date"] <= last)]
    before = frame[frame["date"] < first]
    if inside.empty:
        raise ValueError("5paisa returned no candles for this month")
    out = {"first": inside["date"].iloc[0], "last": inside["date"].iloc[-1], "days": len(inside),
           "open": float(inside["open"].iloc[0]), "high": float(inside["high"].max()), "low": float(inside["low"].min()),
           "close": float(inside["close"].iloc[-1]), "prev_date": None, "prev_close": None}
    if not before.empty:
        out["prev_date"], out["prev_close"] = before["date"].iloc[-1], float(before["close"].iloc[-1])
        out["return"] = round((out["close"] / out["prev_close"] - 1) * 100, 2)
    out["candle"] = round((out["close"] / out["open"] - 1) * 100, 2)
    out["running"] = (year, month) == (today.year, today.month)
    return out


def calendar_days(year, month):
    import calendar
    return calendar.monthrange(year, month)[1]


def details_html(year, month, d, table_value=None, sheet_value=None):
    name = f"{nm.MONTHS[month - 1]} {year}"
    row = lambda label, value, note="": (f'<tr><td style="padding:4px 14px 4px 0;color:#64748b">{label}</td>'
                                         f'<td style="padding:4px 14px 4px 0;text-align:right;font-weight:700;font-variant-numeric:tabular-nums">{value}</td>'
                                         f'<td style="padding:4px 0;color:#64748b;font-size:12px">{note}</td></tr>')
    pct = lambda v: "NA" if v is None else f'<span style="color:{"#dc4c4c" if v < 0 else "#3f9d0b"}">{v:+.2f}%</span>'
    rows = [row("First trading day", f"{d['first']:%d %b %Y}", f"{d['days']} trading days in this month so far" if d["running"] else f"{d['days']} trading days"),
            row("Open", f"{d['open']:,.2f}", "open of the first day"),
            row("High", f"{d['high']:,.2f}"), row("Low", f"{d['low']:,.2f}"),
            row("Close", f"{d['close']:,.2f}", f"close of {d['last']:%d %b %Y}" + (" (month still running)" if d["running"] else "")),
            row("Previous month's close", "NA" if d["prev_close"] is None else f"{d['prev_close']:,.2f}",
                "" if d["prev_date"] is None else f"{d['prev_date']:%d %b %Y}"),
            row("Return in the table", pct(d.get("return")), "close ÷ previous month's close − 1"),
            row("Candle change (open → close)", pct(d["candle"]), "what a monthly chart candle shows")]
    if sheet_value is not None and d.get("return") is not None and abs(sheet_value - d["return"]) > nm.MATCH_TOLERANCE:
        rows.append(row("Your sheet says", pct(sheet_value), "differs from 5paisa; the table shows the 5paisa figure"))
    return (f'<div style="font-family:Source Sans 3,sans-serif"><div style="font-size:17px;font-weight:800;margin-bottom:6px">NIFTY 50 · {name}</div>'
            f'<table style="border-collapse:collapse">{"".join(rows)}</table>'
            '<div style="margin-top:8px;font-size:12px;color:#64748b">From 5paisa daily candles (price index, no dividends). '
            'A chart\'s monthly candle measures open → close; the table measures close → close of the previous month, so the two '
            'percentages normally differ.</div></div>')
