"""The History details tab: the four sections of the Streamlit tab, in the same order, with the same tables, charts
(the Streamlit code's own SVG / HTML), selectors and CSV downloads:

  1. NIFTY 50 daily history and breakout checks, monthly returns, daily records
  2. Synthetic future monitor: expiry / fixed strike, live card, cumulative strip, 5-minute history, IV, IV changes
  3. BUY signals of a day (summary, per half-hour, second by second)
  4. NSE equity derivatives top-20 history

Data is read in a worker thread every 5 seconds while this tab is open; the page only swaps the blocks that changed."""
import html
import time
from datetime import datetime, timedelta

import pandas as pd
from nicegui import run, ui

from NiceGUI_app import legacy
from Option_chain import derivatives_history as dhist
from Option_chain import derivatives_history_view as dview
from Option_chain import nifty_history_view as nh
from Option_chain import nifty_monthly_returns as nm
from NiceGUI_app import long_history
from Option_chain import signal_cache
from Option_chain import synthetic_future as sf
from Option_chain import synthetic_future_cum_intrinsic as ci
from Option_chain import synthetic_future_signal_history as sh
from Option_chain import synthetic_future_view as view
from Option_chain.nse_equity_derivatives_volume import format_indian

HEAD = "font-size:13px;font-weight:700;color:#14213d;margin:10px 0 2px"


def heading(text):
    return ui.html(f'<div style="{HEAD}">{html.escape(text)}</div>')


def note(text):
    return f'<div style="font-size:11px;color:#64748b;margin:2px 0">{html.escape(text)}</div>'


def warn(text):
    return f'<div class="card" style="color:#b45309;font-size:12px;margin:3px 0">{html.escape(text)}</div>'


def info(text):
    return f'<div class="card" style="font-size:12px;margin:3px 0">{text}</div>'


def frame_table(frame, formats=None, max_height=340):
    """A pandas frame as the same kind of light table the Streamlit app shows."""
    formats = formats or {}
    th = "padding:3px 8px;border:1px solid #dde5f0;font-size:11px;background:#f1f5f9;position:sticky;top:0;text-align:right;"
    td = "padding:2px 8px;border:1px solid #eef2f7;font-size:12px;text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;"
    head = "".join(f'<th style="{th}">{html.escape(str(c))}</th>' for c in frame.columns)
    rows = []
    for record in frame.itertuples(index=False):
        cells = []
        for column, value in zip(frame.columns, record):
            if value is None or (isinstance(value, float) and pd.isna(value)):
                text = "-"
            elif column in formats:
                text = formats[column].format(value)
            else:
                text = str(value)
            cells.append(f'<td style="{td}">{html.escape(text)}</td>')
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return (f'<div style="max-height:{max_height}px;overflow:auto;border:1px solid #dde5f0;border-radius:6px;background:#fff">'
            f'<table style="border-collapse:collapse;width:100%;font-family:sans-serif;margin:0"><thead><tr>{head}</tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def metric(label, value, sub="", color="#0f172a"):
    return (f'<div style="min-width:90px"><div style="font-size:10px;color:#64748b">{html.escape(label)}</div>'
            f'<div style="font-size:17px;font-weight:700;color:{color}">{html.escape(str(value))}</div>'
            f'<div style="font-size:10px;color:#64748b">{html.escape(sub)}</div></div>')


def download_button(text, make, filename):
    """The file is made only when the button is pressed (nothing is rebuilt every few seconds for it)."""
    ui.button(text, on_click=lambda: ui.download.content(make(), filename)).props("flat dense no-caps color=primary")


def pick(label, options, value=None, width=170):
    return ui.select(options, value=value, label=label).props("dense outlined options-dense").style(f"width:{width}px")


def keep_options(select, options, default=None):
    """Update the list of a selector without losing the chosen value."""
    values = list(options.keys() if isinstance(options, dict) else options)
    current = select.value
    select.set_options(options)
    select.value = current if current in values else (default if default in values else (values[0] if values else None))


# ============ 1. NIFTY daily history, checks, monthly returns, records ============
def monthly_html(daily, fetched_on, now, point, older=None):
    """The monthly returns table and its notes (what nifty_monthly_returns.render draws)."""
    out = ['<div style="%s">NIFTY 50 · monthly returns</div>' % HEAD]
    try:
        saved, allowed = nm.load_saved(), True
    except Exception as error:
        saved, allowed = {}, False
        out.append(warn(f"Saved month-end closes could not be read ({nm.CLOSES_PATH.name}): {error}"))
    fresh, proven = nm.month_closes(daily, fetched_on)
    updated = saved | {key: fresh[key] for key in proven}
    if allowed and updated != saved:
        try:
            nm.save_closes(updated)
        except OSError as error:
            out.append(warn(f"Month-end closes could not be saved: {error}"))
    current = (point[0], point[1]) if point else None
    # The table is calculated from 5paisa's candles. Your reference sheet only fills months 5paisa cannot give, and is compared with them.
    cells, annual, live, _ = nm.build(({}, {}), (older.closes if older else {}) | saved | fresh, now.date(), current)
    sheet, sheet_annual = nm.load_reference()
    mismatches = []
    for key, value in sorted(sheet.items()):
        if key not in cells:
            cells[key] = value
        elif abs(cells[key] - value) > nm.MATCH_TOLERANCE:
            mismatches.append((key, value, cells[key]))
    for year, value in sheet_annual.items():
        annual.setdefault(year, value)
    first = now.year - long_history.YEARS_SHOWN + 1          # the last 20 years (this one included); the year before is only a base
    cells = {key: value for key, value in cells.items() if key[0] >= first}
    annual = {year: value for year, value in annual.items() if year >= first}
    # a fixed-height box that scrolls (newest year on top, header stays): twenty years do not make the page longer
    out.append('<div class="m-scroll" style="max-height:400px;overflow:auto;border:1px solid #edf0f5;border-radius:6px">'
               + long_history.table_html(cells, annual, live, now.date()) + "</div>")
    if older is not None and (older.running or older.note):
        out.append(note("Older years: " + ("loading from 5paisa in the background, the table fills in by itself... " if older.running else "")
                        + (older.note + "." if older.note and not older.running else "")))
    running = (now.year, now.month)
    month = nm.MONTHS[now.month - 1]
    if running in live:
        out.append(note(f"Blue dashed box = {month} {now.year} so far and the year so far, using the {point[2]}. "
                        "A month is fixed after it ends."))
    elif running not in cells:
        out.append(note(f"{month} {now.year} shows NA until a current NIFTY price and last month's close are available."))
    missing, key = [], nm.previous_month(running)
    while key not in cells and key > min(cells):
        missing.append(f"{nm.MONTHS[key[1] - 1]} {key[0]}")
        key = nm.previous_month(key)
    if missing:
        out.append(warn("No data to calculate: " + ", ".join(reversed(missing)) + "."))
    if mismatches:
        shown = sorted(mismatches, key=lambda x: -abs(x[1] - x[2]))[:6]
        out.append(warn(f"Your sheet differs from 5paisa in {len(mismatches)} month(s); the table shows 5paisa. Biggest: " + "; ".join(
            f"{nm.MONTHS[m - 1]} {y}: sheet {a:.2f}%, 5paisa {b:.2f}%" for (y, m), a, b in shown)))
    out.append(note("Every figure is calculated from 5paisa daily candles: the month's last close against the previous month's last "
                    "close (price index, no dividends). Click a month to see its open, high, low, close and both percentages."))
    return "".join(out), nm.as_csv(cells, annual, now.date())


def nifty_section(engine):
    heading("NIFTY 50 · daily history and breakout checks")
    message = ui.html("")
    checks = ui.html("")
    monthly = ui.html("", sanitize=False)   # our own markup; the cells carry a click handler
    with ui.row().classes("items-center gap-2"):
        monthly_csv = download_button("Download monthly returns (CSV)", lambda: state["monthly_csv"], "nifty_monthly_returns.csv")
    heading("Daily records")
    rows_pick = pick("Days shown", [20, 60, 120, "All"], 20, 130)
    records = ui.html("").classes("w-full")
    with ui.row().classes("items-center gap-2"):
        download_button("Download NIFTY daily history (CSV)", lambda: state["records"].to_csv(index=False), "nifty_daily_history.csv")
    ui.html(note("Source: 5paisa daily candles. Compare the latest rows with NSE's official data. In the table, each day's "
                 "close is checked against levels from earlier days. Past levels, not advice."))
    older = long_history.Backfill()
    sheet_months = nm.load_reference()[0]
    dialog = ui.dialog()
    with dialog, ui.card().classes("min-w-[430px]"):
        detail = ui.html("")
        ui.button("Close", on_click=dialog.close).props("flat dense")

    async def month_clicked(event):
        year, month = int(event.args["year"]), int(event.args["month"])
        detail.set_content(info(f"Loading {nm.MONTHS[month - 1]} {year} from 5paisa..."))
        dialog.open()
        try:
            found = await run.io_bound(long_history.month_details, engine.client, year, month, datetime.now(sf.INDIA_TIME).date())
            detail.set_content(long_history.details_html(year, month, found, sheet_value=sheet_months.get((year, month))))
        except Exception as error:
            detail.set_content(warn(f"Could not load {nm.MONTHS[month - 1]} {year} from 5paisa: {error}"))

    ui.on("month_click", month_clicked)
    state = {"tried": float("-inf"), "daily": None, "error": "", "day": None, "fetched": None, "monthly_csv": "",
             "records": pd.DataFrame(), "shown": {}}

    def compute(rows):
        now = datetime.now(sf.INDIA_TIME)
        wait = nh.RETRY_SECONDS if state["error"] else nh.RELOAD_SECONDS
        if state["day"] != now.date() or time.monotonic() - state["tried"] >= wait:
            state["day"], state["tried"] = now.date(), time.monotonic()
            try:
                state["daily"], state["error"] = nh.fetch_daily(engine.client, now.date()), ""
                state["fetched"] = now.date()
            except Exception as error:   # keep the last good data
                state["error"] = f"Could not load daily history from 5paisa: {error}"
        out = {"message": warn(state["error"]) if state["error"] else ""}
        daily = state["daily"]
        if daily is None:
            return out
        older.start(engine.client, now.date())
        point = nh.reference_point(daily, engine._last_spot, now)
        if point is None:
            out["checks"] = info("Waiting for the live NIFTY price...")
        else:
            day, current, label = point
            extra = ""
            if day > daily["date"].iloc[-1] + timedelta(days=4):
                extra = warn(f"Daily history ends on {daily['date'].iloc[-1]:%d %b %Y}: 'yesterday' may be out of date.")
            out["checks"] = extra + nh.checks_html(current, nh.levels(daily, day), label)
        try:
            out["monthly"], state["monthly_csv"] = monthly_html(daily, state["fetched"] or now.date(), now, point, older)
        except Exception as error:   # the rest of the history must still show
            out["monthly"] = warn(f"Monthly returns could not be shown: {error}")
        table = nh.records(daily)
        state["records"] = table
        shown = table if rows == "All" else table.head(int(rows))
        out["records"] = frame_table(shown, {c: "{:,.2f}" for c in ("Open", "High", "Low", "Close")} | {"Change": "{:+,.2f}"}, 420)
        return out

    def apply(out):
        for key, element in (("message", message), ("checks", checks), ("monthly", monthly), ("records", records)):
            if key in out and state["shown"].get(key) != out[key]:
                state["shown"][key] = out[key]
                element.set_content(out[key])

    return lambda: compute(rows_pick.value), apply


# ============ 2. Synthetic future monitor and its history ============
def history_blocks(history, day, choice, mode, cache):
    """Charts, IV, IV changes and the calculation table of one day / strike, from the saved 5-minute readings."""
    day_rows = history[history["Time"].dt.date == day]
    frame = (day_rows[day_rows["mode"] == "ATM"] if choice == view.FOLLOW_ATM else
             day_rows[(day_rows["mode"] == "FIXED") & (day_rows["strike"] == float(choice.replace(",", "")))]).reset_index(drop=True)
    out = {}
    if frame.empty:
        out["head"] = info("No readings for this choice.")
        return out
    out["head"] = note(f"{len(frame)} readings · first {frame['Time'].iloc[0]:%H:%M}, last {frame['Time'].iloc[-1]:%H:%M} IST. "
                       "Intrinsic = CE − PE on the ITM leg; extrinsic = premium − intrinsic.")
    out["charts"] = "".join(f'<div style="flex:1 1 340px;min-width:0">{chart}</div>' for chart in (
        view._lines(frame, [("spot", view.BLUE, "Spot"), ("synthetic", view.ORANGE, "Synthetic future")], "Spot vs synthetic future"),
        view._lines(frame, [("ce_extrinsic", view.GREEN, "CE ext"), ("pe_extrinsic", view.RED, "PE ext"),
                            ("total_extrinsic", view.PURPLE, "Total")], "Extrinsic (time) value melting"),
        view._lines(frame, [("ce", view.GREEN, "CE"), ("pe", view.RED, "PE"), ("straddle", view.PURPLE, "Straddle")],
                    "Option prices at the strike")))
    key = (day, choice, len(frame), str(frame["Time"].iloc[-1]), len(history))
    if cache.get("key") != key:
        cache["key"] = key
        data = view._with_iv(frame)
        cache["iv_frame"] = data
        cache["iv_html"] = iv_html(data)
        cache["changes_html"] = iv_changes_html(frame)
        cache["frame"] = frame
    out["iv"], out["changes"] = cache["iv_html"], cache["changes_html"]
    if mode.startswith("Every 5"):
        rows = [{"time": f"{t:%H:%M}", "strike": k, "ce": c, "pe": p}
                for t, k, c, p in zip(frame["Time"], frame["strike"], frame["ce"], frame["pe"])]
        out["calc"] = view._calc_table(view._calc_rows(rows)[::-1], 340)
    else:
        log = view._tick_log(day, choice)
        out["calc"] = note(f"{len(log)} price changes saved on {day:%d %b} (every change, kept all day on disk; each new day "
                           "starts a new file). Showing the latest 400.") + (
            view._calc_table(view._calc_rows(log[-400:])[::-1], 340) if log else "")
    return out


def iv_html(data):
    out = [f'<div style="{HEAD}">Implied volatility · every 5 minutes</div>']
    if data["iv"].dropna().empty:
        return out[0] + note("No IV could be worked out for this day (prices at or below intrinsic value, or no time left).")
    valid = data.dropna(subset=["iv"])
    first, last = valid.iloc[0], valid.iloc[-1]
    out.append(note(f"Average IV: first {first['iv']:.2f}% at {first['Time']:%H:%M} · last {last['iv']:.2f}% at "
                    f"{last['Time']:%H:%M} · low {data['iv'].min():.2f}% · high {data['iv'].max():.2f}%. Worked out from each "
                    "saved CE/PE price (Black-76, forward from spot)."))
    chart = view._lines(data, [("ce_iv", view.GREEN, "CE IV"), ("pe_iv", view.RED, "PE IV"), ("iv", view.PURPLE, "Average")],
                        "NIFTY implied volatility (%)", 190)
    out.append(f'<div style="display:flex;flex-wrap:wrap;gap:10px"><div style="flex:1 1 340px;min-width:0">{chart}</div>'
               f'<div style="flex:1 1 340px;min-width:0">{view._iv_table(data)}</div></div>')
    return "".join(out)


def iv_changes_html(frame):
    out = [f'<div style="{HEAD}">IV changes · what moved the volatility</div>']
    rows = view._iv_changes(frame)
    if not rows:
        return out[0] + note("Needs at least two saved readings with a usable IV.")
    same = [r for r in rows if r["time_effect"] is not None]
    rolled = sum(r["iv_change"] for r in rows if r["time_effect"] is None)
    total = sum(r["iv_change"] for r in rows)
    parts = {k: sum(r[f"{k}_effect"] for r in same) for k, _ in view._DRIVERS}
    out.append(note(
        f"Day move {total:+.2f} IV points over {len(rows)} steps = time passing {parts['time']:+.2f} · spot moving "
        f"{parts['spot']:+.2f} · option prices repriced {parts['repricing']:+.2f} · ATM strike changes {rolled:+.2f} "
        f"({len(rows) - len(same)} steps). Each step is split by recalculating the IV with only the clock, then the spot, "
        "then the prices changed. \"Repriced\" is the part the market itself decided."))
    out.append(view._iv_change_table(rows))
    return "".join(out)


def ladder_html(engine):
    """Live ATM numbers and the strike ladder: the CE / PE prices of the ATM and every strike above and below it
    (the strikes of the synthetic panel), each worked out like the live card's table."""
    panel = engine._panel.get("data")
    if not panel:
        return info("Waiting for the option prices of the strike ladder...")
    chain = [row for row in panel["chain"] if row["ce"]["ltp"] and row["pe"]["ltp"]]
    atm = panel["atm"]
    rows = [{"time": "ATM" if r["strike"] == atm else f'{"+" if r["strike"] > atm else "−"}{abs(int(r["strike"] - atm)) // int(sf.STRIKE_STEP)}',
             "strike": r["strike"], "ce": r["ce"]["ltp"], "pe": r["pe"]["ltp"], "spot": panel["spot"]} for r in chain]
    shown = view._calc_rows(rows, expiry=panel["expiry"].isoformat() if hasattr(panel["expiry"], "isoformat") else panel["expiry"])
    shown.sort(key=lambda r: -r["strike"])
    ce_iv = next((r["ce_iv"] for r in shown if r["strike"] == atm), None)
    pe_iv = next((r["pe_iv"] for r in shown if r["strike"] == atm), None)
    iv = (ce_iv + pe_iv) / 2 if ce_iv and pe_iv else ce_iv or pe_iv
    cells = "".join([
        view._cell("NIFTY spot", view._num(panel["spot"])),
        view._cell("ATM strike", f'{atm:,}', f'CE {view._num(panel["ce"])} · PE {view._num(panel["pe"])}'),
        view._cell("Synthetic future (ATM)", view._num(panel["synthetic"]), "", view.ORANGE),
        view._cell("Synthetic − spot", view._signed(panel["synthetic"] - panel["spot"]), "", view._tone(panel["synthetic"] - panel["spot"])),
        view._cell("ATM implied volatility", f"{view._num(iv)}%" if iv else "-", f'CE {view._num(ce_iv)}% · PE {view._num(pe_iv)}%', "#0e7490")])
    return ('<div style="background:#fff;border:1px solid #dde5f0;border-radius:8px;padding:8px 12px">'
            f'<div style="display:flex;gap:10px 22px;flex-wrap:wrap">{cells}</div><div style="height:8px"></div>'
            f'<div style="overflow-x:auto;max-width:100%">{view._calc_table(shown)}</div>'
            + note(f"{len(shown)} strikes: ATM and {(len(shown) - 1) // 2} above / below (+1 = one strike up). Same calculation as the "
                   "live card; expiry " + str(panel["expiry"]) + ".") + "</div>")


def synthetic_section(engine):
    heading("Synthetic future & strike monitor")
    with ui.row().classes("items-end gap-3"):
        expiry = pick("Weekly expiry", {e.isoformat(): f"{e:%a %d %b %Y}" for e in engine.expiries},
                      engine.expiry.isoformat() if engine.expiry else None, 190)
        expiry.on_value_change(lambda e: engine.set_expiry(datetime.fromisoformat(e.value).date()))
        strike = ui.number("Also monitor a fixed strike (0 = none)", value=engine.fixed_strike, min=0, step=sf.STRIKE_STEP,
                           precision=0, format="%d").props("outlined").style("width:240px")
        strike.on_value_change(lambda e: engine.set_fixed_strike(e.value or 0))

        def use_atm():
            if engine._last_spot:
                strike.value = sf.atm_strike(engine._last_spot)
        ui.button("Use current ATM", on_click=use_atm).props("flat dense no-caps color=primary")
    ui.html(note("ATM always follows the spot and is always recorded. A fixed strike is recorded next to it, so you can watch "
                 "how its time value melts all day."))
    closed = ui.html("")
    ladder = ui.html("").classes("w-full")
    cum = ui.html("").classes("w-full")
    heading("History · every 5 minutes, 09:15 – 15:30")
    with ui.row().classes("items-end gap-3"):
        day_pick = pick("Day", {}, None, 190)
        strike_pick = pick("Strike", [view.FOLLOW_ATM], view.FOLLOW_ATM, 190)
    head = ui.html("")
    charts = ui.html("").classes("w-full").style("display:block")
    iv = ui.html("").classes("w-full")
    changes = ui.html("").classes("w-full")
    mode = ui.radio(["Every 5 minutes (saved all day)", "Every price change (saved all day)"],
                    value="Every 5 minutes (saved all day)").props("inline dense")
    calc = ui.html("").classes("w-full")
    state = {"history": None, "shown": {}, "cache": {}}
    download_button("Download 5-minute history (CSV)",
                    lambda: state["history"].drop(columns=["Time"]).to_csv(index=False), "nifty_synthetic_future_history.csv")
    with ui.row().classes("items-center gap-2"):
        download_button("Download IV history (CSV)", lambda: _iv_csv(state), "nifty_iv_history.csv")
        download_button("Download IV changes, all days (CSV)", lambda: _changes_csv(state), "nifty_iv_changes.csv")

    def compute(params):
        history = sf.load_history()
        state["history"] = history
        out = {"days": None}
        today = datetime.now(sf.INDIA_TIME).replace(tzinfo=None)
        out["closed"] = "" if ci.in_market_hours(today) else note(
            "Market is closed: prices show the last quotes and nothing is saved until 09:15.")
        if history.empty:
            out["head"] = info("No readings saved yet. They are saved every 5 minutes between 09:15 and 15:30 while an app is "
                               "recording. To keep collecting with it closed, run <code>python .\\Option_chain\\synthetic_future.py</code> in a terminal.")
            for key in ("charts", "iv", "changes", "calc"):
                out[key] = ""
            return out
        days = sorted(history["Time"].dt.date.unique(), reverse=True)
        out["days"] = {d.isoformat(): f"{d:%a %d %b %Y}" for d in days}
        day = datetime.fromisoformat(params["day"]).date() if params["day"] in out["days"] else days[0]
        day_rows = history[history["Time"].dt.date == day]
        fixed = sorted(day_rows.loc[day_rows["mode"] == "FIXED", "strike"].unique())
        out["strikes"] = [view.FOLLOW_ATM] + [f"{int(s):,}" for s in fixed]
        choice = params["strike"] if params["strike"] in out["strikes"] else view.FOLLOW_ATM
        out.update(history_blocks(history, day, choice, params["mode"], state["cache"]))
        return out

    def apply(out):
        for key, element in (("closed", closed), ("head", head), ("charts", charts), ("iv", iv), ("changes", changes),
                             ("calc", calc)):
            if key in out and state["shown"].get(key) != out[key]:
                state["shown"][key] = out[key]
                element.set_content(out[key] if key != "charts" else f'<div style="display:flex;flex-wrap:wrap;gap:10px">{out[key]}</div>')
        if out.get("days") is not None:
            keep_options(day_pick, out["days"])
            keep_options(strike_pick, out["strikes"], view.FOLLOW_ATM)

    def params():
        return {"day": day_pick.value, "strike": strike_pick.value, "mode": mode.value}

    def live_blocks(snap_html):
        for key, element, value in (("ladder", ladder, ladder_html(engine)), ("cum", cum, snap_html.get("cum", ""))):
            if state["shown"].get("live_" + key) != value:
                state["shown"]["live_" + key] = value
                element.set_content(value)

    return (lambda: compute(params())), apply, live_blocks


def _iv_csv(state):
    cache = state["cache"]
    data = cache.get("iv_frame")
    if data is None:
        return ""
    return data[["recorded_at", "spot", "strike", "ce", "pe", "ce_iv", "pe_iv", "iv"]].rename(columns={"iv": "average_iv"}).to_csv(index=False)


def _changes_csv(state):
    history = state["history"]
    every = []
    for _day, part in history[history["mode"] == "ATM"].groupby(history["Time"].dt.date):
        every += view._iv_changes(part.reset_index(drop=True))
    return (pd.DataFrame(every).drop(columns=["time"]) if every else pd.DataFrame()).to_csv(index=False)


# ============ 3. BUY signals of a day ============
def signal_section():
    heading("BUY signals · a day")
    day_pick = pick("Day", {}, None, 170)
    summary = ui.html("").classes("w-full")
    slots = ui.html("").classes("w-full")
    heading("Second by second (newest first)")
    rows_pick = pick("Rows shown", [300, 1000, 5000, "All"], 300, 130)
    table = ui.html("").classes("w-full")
    download_button("Download day as CSV (signals as recorded)", lambda: sh.load_log(day_pick.value).to_csv(index=False),
                    "intrinsic_signals.csv")
    rule = ui.html("")
    state = {"shown": {}}

    def compute(params):
        days = sh.available_days()
        today = datetime.now(sf.INDIA_TIME).date().isoformat()
        if today not in days:
            days = [today] + days
        out = {"days": days}
        day = params["day"] if params["day"] in days else days[0]
        cache = signal_cache.get(day)
        if not cache.count:
            out["summary"] = info("No signals recorded for this day yet. Seconds are recorded while an app is recording (09:15 – 15:30).")
            out["slots"] = out["table"] = out["rule"] = ""
            return out
        data = cache.summary()
        out["summary"] = sh._metrics(data)
        out["slots"] = (f'<div style="{HEAD}">BUY signals per half-hour</div>' + frame_table(data["by_slot"], None, 260)
                        if not data["by_slot"].empty else "")
        shown = cache.newest(None if params["rows"] == "All" else int(params["rows"]), buy_only=not ci.SHOW_NO_BUY)
        out["table"] = sh._table(shown)
        entries = "BUY entries (NO BUY values are skipped)" if ci.REFERENCE_ROWS == "BUY" else "entries"
        out["rule"] = note(f"BUY = this second's intrinsic value is higher than each of the last {ci.LOOKBACK} {entries}. CE and PE "
                           f"are judged separately; zeros are skipped, and the first {ci.LOOKBACK} non-zero values only fill the list. "
                           + (" No CE BUY after the strike steps down, no PE BUY after it steps up." if ci.STRIKE_TREND else "")
                           + " It is a simple rule, not a prediction or advice.")
        return out

    def apply(out):
        keep_options(day_pick, out["days"], out["days"][0])
        for key, element in (("summary", summary), ("slots", slots), ("table", table), ("rule", rule)):
            if state["shown"].get(key) != out[key]:
                state["shown"][key] = out[key]
                element.set_content(out[key])

    return (lambda: compute({"day": day_pick.value, "rows": rows_pick.value})), apply


# ============ 4. NSE equity derivatives history ============
def nse_section():
    heading("NSE equity derivatives · Top 20 contracts · history")
    day_pick = pick("Day", {}, None, 190)
    tiles = ui.html("").classes("w-full")
    caption = ui.html("")
    charts = ui.html("").classes("w-full")
    heading("All readings")
    table = ui.html("").classes("w-full")
    state = {"history": None, "shown": {}}
    download_button("Download all history (CSV)", lambda: state["history"].to_csv(index=False), "nse_top20_ce_pe_history.csv")

    def compute(params):
        history = dhist.load_history()
        state["history"] = history
        if history.empty:
            return {"days": None, "tiles": info(f"No history saved yet. A reading is saved about every {dhist.INTERVAL_MINUTES} minutes "
                                                "while an app is recording."), "caption": "", "charts": "", "table": ""}
        days = sorted(history["Time"].dt.date.unique(), reverse=True)
        out = {"days": {d.isoformat(): f"{d:%a %d %b %Y}" for d in days}}
        day = datetime.fromisoformat(params["day"]).date() if params["day"] in out["days"] else days[0]
        frame = history[history["Time"].dt.date == day].reset_index(drop=True)
        frame["CE added"], frame["PE added"] = frame["CE"].diff(), frame["PE"].diff()
        last = frame.iloc[-1]
        previous = frame.iloc[-2] if len(frame) > 1 else None
        ratio = last["PE"] / last["CE"] if last["CE"] else 0
        who = "CE" if last["Lead"] > 0 else "PE" if last["Lead"] < 0 else "Equal"
        out["tiles"] = ('<div class="card" style="display:flex;flex-wrap:wrap;gap:8px 24px">'
                        + metric("CE volume", format_indian(last["CE"]), "" if previous is None else dview._signed(last["CE"] - previous["CE"]))
                        + metric("PE volume", format_indian(last["PE"]), "" if previous is None else dview._signed(last["PE"] - previous["PE"]))
                        + metric("PE / CE", f"{ratio:.2f}")
                        + metric("Leader now", who, format_indian(abs(last["Lead"])) if who != "Equal" else "") + "</div>")
        out["caption"] = note(f"{len(frame)} readings on {day:%d %b %Y}, first {frame['Time'].iloc[0]:%H:%M}, "
                              f"last {frame['Time'].iloc[-1]:%H:%M} IST.")
        changes = frame.dropna(subset=["CE added"])
        gaps = int((frame["Time"].diff() > pd.Timedelta(minutes=dhist.INTERVAL_MINUTES * 2)).sum())
        added = (dview.bar_chart(changes, ["CE added", "PE added"], f"Added in each {dhist.INTERVAL_MINUTES} min", legend=dview._legend())
                 if not changes.empty else note("The change between readings appears after the second reading."))
        out["charts"] = ('<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:flex-start">'
                         f'<div style="flex:1 1 300px;min-width:0">{dview.line_chart(frame, "CE vs PE volume")}</div>'
                         f'<div style="flex:1 1 300px;min-width:0">{dview.bar_chart(frame, ["Lead"], "Who leads (CE − PE)")}</div>'
                         f'<div style="flex:1 1 300px;min-width:0">{added}</div>'
                         f'<div style="flex:1.25 1 300px;min-width:0"><b>Every {dhist.INTERVAL_MINUTES} min</b> ({len(frame)} readings'
                         + (f", {gaps} gap(s) when the dashboard was off" if gaps else "") + f"){dview._readings_table(frame)}</div></div>")
        shown = frame[["Time", "CE", "PE", "Lead", "CE added", "PE added"]].copy()
        shown["Time"] = shown["Time"].dt.strftime("%d %b %H:%M")
        out["table"] = frame_table(shown.iloc[::-1], {c: "{:,.0f}" for c in ("CE", "PE", "Lead", "CE added", "PE added")}, 300)
        return out

    def apply(out):
        if out.get("days") is not None:
            keep_options(day_pick, out["days"])
        for key, element in (("tiles", tiles), ("caption", caption), ("charts", charts), ("table", table)):
            if state["shown"].get(key) != out[key]:
                state["shown"][key] = out[key]
                element.set_content(out[key])

    return (lambda: compute({"day": day_pick.value})), apply


def oi_section():
    """Open interest (ATM +-3 strikes): a row for every change of the CE / PE total, newest first."""
    from Option_chain import oi_changes
    heading("Open interest · every change (ATM ± 3 strikes)")
    day_pick = pick("Day", {}, None, 190)
    tiles = ui.html("").classes("w-full")
    table = ui.html("").classes("w-full")
    state = {"frame": None, "shown": {}}
    download_button("Download OI history (CSV)", lambda: state["frame"].to_csv(index=False), "nifty_oi_changes.csv")

    def compute(params):
        frame = oi_changes.load()
        state["frame"] = frame
        if frame.empty:
            return {"days": None, "tiles": info("No OI change saved yet. A row is saved at every change while an app is recording "
                                                "in market hours."), "table": ""}
        days = sorted(frame["day"].unique(), reverse=True)
        out = {"days": {d: d for d in days}}
        day = params["day"] if params["day"] in out["days"] else days[0]
        rows = frame[frame["day"] == day].reset_index(drop=True)
        last = rows.iloc[-1]
        lead = "PE OI higher: bias UP" if last["pe_minus_ce"] > 0 else "CE OI higher: bias DOWN" if last["pe_minus_ce"] < 0 else "equal"
        out["tiles"] = ('<div class="card" style="display:flex;flex-wrap:wrap;gap:8px 24px">'
                        + metric("CE OI", format_indian(last["ce_oi"]), "" if pd.isna(last["ce_change"]) else f"{last['ce_change']:+,.0f} at last change")
                        + metric("PE OI", format_indian(last["pe_oi"]), "" if pd.isna(last["pe_change"]) else f"{last['pe_change']:+,.0f} at last change")
                        + metric("PE − CE", f"{last['pe_minus_ce']:+,.0f}", lead)
                        + metric("Changes today", str(len(rows)), f"last at {last['time']}") + "</div>")
        shown = rows[["time", "atm", "first_strike", "last_strike", "ce_oi", "pe_oi", "pe_minus_ce", "ce_change", "pe_change"]].copy()
        shown.columns = ["Time", "ATM", "From strike", "To strike", "CE OI", "PE OI", "PE − CE", "CE change", "PE change"]
        out["table"] = frame_table(shown.iloc[::-1], {c: "{:,.0f}" for c in shown.columns[1:]}, 300)
        return out

    def apply(out):
        if out.get("days") is not None:
            keep_options(day_pick, out["days"])
        for key, element in (("tiles", tiles), ("table", table)):
            if state["shown"].get(key) != out[key]:
                state["shown"][key] = out[key]
                element.set_content(out[key])

    return (lambda: compute({"day": day_pick.value})), apply


def bse_section(engine):
    heading("BSE Sensex · sectors and about the weights")
    box = ui.html("").classes("w-full")

    def compute():
        from NiceGUI_app import sensex_view
        weights, note = sensex_view.load_weights()
        rows = sensex_view.sensex_rows(engine.snapshot().get("stocks"), weights)
        return sensex_view.weights_cards(rows, note) if rows else info("Waiting for stock prices...")

    def apply(out):
        if box.content != out:
            box.set_content(out)

    return compute, apply


# ============ the tab ============
def build_history(engine, active):
    sections = []
    with ui.column().classes("w-full gap-1"):
        sections.append(nifty_section(engine))
        ui.separator()
        syn_compute, syn_apply, live_blocks = synthetic_section(engine)
        sections.append((syn_compute, syn_apply))
        ui.separator()
        sections.append(signal_section())
        ui.separator()
        sections.append(nse_section())
        ui.separator()
        sections.append(oi_section())
        ui.separator()
        sections.append(bse_section(engine))
    busy = {"on": False}

    async def refresh():
        if not active() or busy["on"]:
            return
        busy["on"] = True
        try:
            live_blocks(engine.snapshot().get("html") or {})
            for compute, apply in sections:
                try:
                    apply(await run.io_bound(compute))
                except Exception as error:   # one broken section must not blank the others
                    ui.notify(f"History: {error}", type="warning", timeout=3000)
        finally:
            busy["on"] = False

    ui.timer(5.0, refresh)
    ui.timer(0.3, refresh, once=True)
