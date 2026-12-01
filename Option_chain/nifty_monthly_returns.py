"""NIFTY 50 month-by-month returns (year x month table) for the History details tab.

A month's return = last close of that month / last close of the month before - 1.
The year's figure uses the previous year's December close in the same way.

* Months in nifty_monthly_returns_reference.csv (2019 to Nov 2026, from the user's sheet) are
  shown as written there.
* Later months are calculated from 5paisa daily candles. The running month uses the current NIFTY
  price and changes with the market; it is fixed once the month is over.
* Finished month-end closes are saved on this PC, so the table keeps going after the days have
  dropped out of the downloaded candles.
"""
import calendar
import html
import os
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

REFERENCE_PATH = Path(__file__).with_name("nifty_monthly_returns_reference.csv")
CLOSES_PATH = Path(__file__).resolve().parents[1] / "data" / "history" / "nifty_month_closes.csv"
MONTHS = [calendar.month_abbr[m] for m in range(1, 13)]
MATCH_TOLERANCE = 0.05      # percentage points between the sheet and 5paisa before we warn
END_GAP_DAYS = 4            # without a later candle, a month's last candle must be this near its end


def load_reference(path=None):
    """({(year, month): %}, {year: annual %}) from the sheet."""
    monthly, annual = {}, {}
    for row in pd.read_csv(path or REFERENCE_PATH).to_dict("records"):
        year = int(row["year"])
        for number, name in enumerate(MONTHS, 1):
            if pd.notna(row[name.lower()]):
                monthly[year, number] = float(row[name.lower()])
        if pd.notna(row["annual"]):
            annual[year] = float(row["annual"])
    return monthly, annual


def previous_month(key):
    year, month = key
    return (year, month - 1) if month > 1 else (year - 1, 12)


def month_closes(daily, fetched_on):
    """({(year, month): (close, date)}, set of months safe to save) for finished months.

    A month is safe to save only when a candle from a later month proves it is complete.
    """
    closes, proven = {}, set()
    if daily is None or daily.empty:
        return closes, proven
    newest = daily["date"].iloc[-1]
    for row in daily.itertuples():                       # oldest first: the last one wins
        closes[row.date.year, row.date.month] = (float(row.close), row.date)
    for key, (_, day) in list(closes.items()):
        later_candle = key < (newest.year, newest.month)
        end = date(*key, calendar.monthrange(*key)[1])
        if later_candle:
            proven.add(key)
        elif not (key < (fetched_on.year, fetched_on.month) and day >= end - timedelta(days=END_GAP_DAYS)):
            del closes[key]                              # still running, or the data stops too early
    return closes, proven


def load_saved(path=None):
    path = Path(path or CLOSES_PATH)
    if not path.exists():
        return {}
    out = {}
    for row in pd.read_csv(path, dtype={"month": str}).to_dict("records"):
        year, month = row["month"].split("-")
        out[int(year), int(month)] = (float(row["close"]), date.fromisoformat(row["date"]))
    return out


def save_closes(closes, path=None):
    path = Path(path or CLOSES_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [{"month": f"{y}-{m:02d}", "close": close, "date": day.isoformat()}
            for (y, m), (close, day) in sorted(closes.items())]
    temp = path.with_suffix(".tmp")
    pd.DataFrame(rows).to_csv(temp, index=False)
    os.replace(temp, path)


def change(close, base):
    return round((close / base - 1) * 100, 2)


def build(reference, closes, today, point=None):
    """The table.

    reference: load_reference(). closes: finished month-end closes. point: (day, price) of the
    current NIFTY price, or None. Returns (cells, annual, live, mismatches):
    cells {(year, month): %}, annual {year: %}, live = set of changing cells/years.
    """
    sheet, sheet_annual = reference
    cells, live, mismatches = dict(sheet), set(), []
    for key, (close, _) in sorted(closes.items()):
        base = closes.get(previous_month(key))
        if base is None:
            continue
        value = change(close, base[0])
        if key not in sheet:
            cells[key] = value
        elif abs(value - sheet[key]) > MATCH_TOLERANCE:
            mismatches.append((key, sheet[key], value))

    running = None
    if point and (point[0].year, point[0].month) == (today.year, today.month):
        running = (today.year, today.month)
        base = closes.get(previous_month(running))
        if base is not None and running not in sheet:
            cells[running] = change(point[1], base[0])
            live.add(running)

    annual = dict(sheet_annual)
    for year in sorted({y for y, _ in cells} | {today.year}):
        if year in sheet_annual and year < today.year and (year, 12) in sheet:
            continue                                     # a full year already on the sheet
        base = closes.get((year - 1, 12))
        if year == today.year and (year, today.month) in live:
            end, moving = point[1], True
        else:
            done = [k for k in closes if k[0] == year]
            end, moving = (closes[max(done)][0] if done else None), False
            # the year's figure must reach the last month shown in its row
            if done and max(done)[1] < max((m for y, m in cells if y == year), default=0):
                end = None
        if base is not None and end is not None:
            annual[year] = change(end, base[0])
            if moving:
                live.add(year)
    return cells, annual, live, mismatches


def table_html(cells, annual, live, today):
    th = "padding:7px 8px;font-size:12px;color:#64748b;background:#fff8f1;text-align:right;font-weight:600;"
    td = ("padding:7px 8px;border-top:1px solid #edf0f5;font-size:13px;text-align:right;"
          "font-variant-numeric:tabular-nums;white-space:nowrap;")

    def cell(value, moving, extra=""):
        if value is None:
            return f'<td style="{td}color:#64748b;{extra}">NA</td>'
        colour = "#dc4c4c" if value < 0 else "#3f9d0b"
        mark = "outline:2px dashed #2563eb;outline-offset:-3px;font-weight:700;" if moving else ""
        return f'<td style="{td}color:{colour};{mark}{extra}">{value:.2f}%</td>'

    years = sorted({y for y, _ in cells} | {today.year}, reverse=True)
    body = ""
    for year in years:
        body += f'<tr><td style="{td}text-align:left;color:#1e293b;font-weight:600">{year}</td>'
        body += "".join(cell(cells.get((year, m)), (year, m) in live) for m in range(1, 13))
        body += cell(annual.get(year), year in live, "background:#f8fafc;font-weight:700;") + "</tr>"
    heads = f'<th style="{th}text-align:left">Year</th>' + "".join(
        f'<th style="{th}">{html.escape(name)}</th>' for name in MONTHS + ["Annually"])
    return ('<div style="overflow-x:auto"><table style="border-collapse:collapse;width:100%;min-width:860px;'
            f'font-family:sans-serif;background:#fff"><tr>{heads}</tr>{body}</table></div>')


def as_csv(cells, annual, today):
    years = sorted({y for y, _ in cells} | {today.year}, reverse=True)
    rows = [{"Year": y, **{name: cells.get((y, m)) for m, name in enumerate(MONTHS, 1)},
             "Annually": annual.get(y)} for y in years]
    return pd.DataFrame(rows).to_csv(index=False)


def render(daily, fetched_on, now, point):
    """Draw the table. point = reference_point(...) result or None."""
    import streamlit as st

    st.markdown("**NIFTY 50 · monthly returns**")
    try:
        saved = load_saved()
    except Exception as error:
        saved = {}
        st.warning(f"Saved month-end closes could not be read ({CLOSES_PATH.name}): {error}")
        save_allowed = False
    else:
        save_allowed = True
    fresh, proven = month_closes(daily, fetched_on)
    updated = saved | {key: fresh[key] for key in proven}
    if save_allowed and updated != saved:
        try:
            save_closes(updated)
        except OSError as error:
            st.warning(f"Month-end closes could not be saved: {error}")
    current = (point[0], point[1]) if point else None
    cells, annual, live, mismatches = build(load_reference(), saved | fresh, now.date(), current)
    st.markdown(table_html(cells, annual, live, now.date()), unsafe_allow_html=True)
    running = (now.year, now.month)
    if running in live:
        st.caption(f"Blue dashed box = {MONTHS[now.month - 1]} {now.year} so far and the year so far, "
                   f"using the {point[2]}. A month is fixed after it ends.")
    elif running not in cells:
        st.caption(f"{MONTHS[now.month - 1]} {now.year} shows NA until a current NIFTY price "
                   "and last month's close are available.")
    missing = []
    key = previous_month(running)
    while key not in cells and key > min(cells):
        missing.append(f"{MONTHS[key[1] - 1]} {key[0]}")
        key = previous_month(key)
    if missing:
        st.warning("No data to calculate: " + ", ".join(reversed(missing)) + ".")
    if mismatches:
        st.warning("5paisa daily closes differ from the sheet (the table shows the sheet): " + "; ".join(
            f"{MONTHS[m - 1]} {y}: sheet {a:.2f}%, 5paisa {b:.2f}%" for (y, m), a, b in mismatches))
    st.caption("Return = month's last close against the previous month's last close. Up to Nov 2026: "
               "your reference sheet. Later months: calculated from 5paisa. Price index only (no dividends).")
    st.download_button("Download monthly returns (CSV)", as_csv(cells, annual, now.date()),
                       file_name="nifty_monthly_returns.csv", mime="text/csv", key="nifty_monthly_csv")
