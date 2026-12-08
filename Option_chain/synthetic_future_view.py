"""Streamlit tab: NIFTY synthetic future (live, every second) and strike monitor.

Live part: spot -> ATM strike -> synthetic future = ATM strike + CE - PE, plus the
intrinsic / extrinsic split for the monitored strike.
History part: one reading every 5 minutes from 09:15 to 15:30 (see synthetic_future.py).
Charts are inline SVG (no altair dependency).
"""
import csv
import html
from datetime import datetime

import pandas as pd
import streamlit as st

from Option_chain.derivatives_history_view import (
    BOTTOM, LEFT, RIGHT, TOP, W, _frame, _wrap,
)
from Option_chain.synthetic_future import (
    INDIA_TIME, SLOT_MINUTES, STRIKE_STEP, atm_strike, load_contracts,
    load_history, record_reading, append_tick, load_ticks, last_tick_tokens, take_reading, upcoming_expiries, in_market_hours,
)
from Option_chain import synthetic_future as _core
from Option_chain import synthetic_future_cum_intrinsic as _signal
from Option_chain import implied_vol as _iv
from Option_chain import intrinsic_ranges as _ranges
from Option_chain.intrinsic_ranges import median_status
from Option_chain.synthetic_future_cum_intrinsic import log_path, render_cum_intrinsic

LIVE_REFRESH_SECONDS = 1
# split screen / narrow window: drop the long "how it is calculated" column so the table fits
NARROW_CSS = "<style>@media (max-width:1100px){.hn{display:none}}</style>"
GREEN, RED, BLUE, ORANGE, PURPLE = "#16a36a", "#e34b4b", "#2563eb", "#ea580c", "#7c3aed"
FOLLOW_ATM = "ATM (follows spot)"


@st.cache_data(show_spinner=False)
def _contracts(path, mtime):
    return load_contracts(path)


def _num(value, decimals=2):
    return "-" if value is None or pd.isna(value) else f"{value:,.{decimals}f}"


def _signed(value, decimals=2):
    return "-" if value is None or pd.isna(value) else f"{value:+,.{decimals}f}".replace("-", "−")


def _tone(value):
    return GREEN if value > 0 else RED if value < 0 else "#475569"


# ---------------- live ----------------
def _cell(label, value, sub="", color="#0f172a"):
    return (f'<div style="min-width:84px"><div style="font-size:10px;color:#64748b">{html.escape(label)}</div>'
            f'<div style="font-size:15px;font-weight:700;color:{color};font-variant-numeric:tabular-nums">{value}</div>'
            f'<div style="font-size:10px;color:#64748b">{sub}</div></div>')


def _dash(value, decimals=2):
    return "-" if not value else f"{value:,.{decimals}f}"


def _calc_rows(rows, expiry=None, now=None):
    """rows: [{time, strike, ce, pe}] -> display dicts in the 'future / premium / intrinsic / extrinsic' layout.
    With an expiry every row also gets "iv": the implied volatility (%) of the strike, or None."""
    out = []
    for r in rows:
        strike, ce, pe = float(r["strike"]), float(r["ce"]), float(r["pe"])
        legs = _core.leg_values(strike, ce, pe)
        diff = ce - pe
        future = strike + diff
        out.append({
            "time": r["time"], "strike": strike, "ce": ce, "pe": pe, "future": future,
            "ce_state": "ITM" if diff > 0 else "ATM" if diff == 0 else "OTM",
            "pe_state": "ITM" if diff < 0 else "ATM" if diff == 0 else "OTM",
            "how": f"{strike:,.0f} + {ce:,.2f} − {pe:,.2f} = {future:,.2f}", **legs,
            **(dict(zip(("ce_iv", "pe_iv"), _iv.strike_ivs(strike, ce, pe, expiry, now, r.get("spot")))) if expiry else {}),
        })
    return out


def _calc_table(rows, max_height=None):
    """Call | Strike | IV | Put table: Future(strike+intrinsic), ITM/OTM, premium, intrinsic, extrinsic."""
    th = "padding:3px 7px;border:1px solid #d5dce8;font-size:10px;color:#334155;white-space:nowrap;"
    td = "padding:3px 7px;border:1px solid #e3e8f0;font-size:11px;text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;"
    call_bg, put_bg, mid_bg = "#f0fdf4", "#fef2f2", "#f1f5f9"
    has_iv = bool(rows) and "ce_iv" in rows[0]
    head = (
        f'<tr><th style="{th}background:#fff" rowspan="2">Time</th>'
        f'<th style="{th}background:{call_bg};color:{GREEN}" colspan="{6 if has_iv else 5}">CALL</th>'
        f'<th style="{th}background:{mid_bg}" rowspan="2">STRIKE</th>'
        f'<th style="{th}background:{put_bg};color:{RED}" colspan="{5 if has_iv else 4}">PUT</th>'
        f'<th class="hn" style="{th}background:#fff" rowspan="2">How it is calculated</th></tr><tr>'
        + "".join(f'<th style="{th}background:{call_bg}">{h}</th>' for h in
                  ("FUTURE (Strike + Intrinsic)", "ITM / OTM", "Premium", "Intrinsic", "Extrinsic")
                  + (("CALL IV %",) if has_iv else ()))
        + "".join(f'<th style="{th}background:{put_bg}">{h}</th>' for h in
                  (("PUT IV %",) if has_iv else ()) + ("Intrinsic", "Extrinsic", "Premium", "ITM / OTM"))
        + '</tr>')
    body = []
    for r in rows:
        call_future = f'<b style="color:{GREEN}">{r["future"]:,.2f}</b>' if r["ce_state"] != "OTM" else "-"
        ci = f'<b style="color:{BLUE}">{r["ce_intrinsic"]:,.2f}</b>' if r["ce_intrinsic"] else "-"
        pi = f'<b style="color:{BLUE}">{r["pe_intrinsic"]:,.2f}</b>' if r["pe_intrinsic"] else "-"
        body.append(
            f'<tr><td style="{td}text-align:left">{html.escape(r["time"])}</td>'
            f'<td style="{td}background:{call_bg}">{call_future}</td>'
            f'<td style="{td}background:{call_bg};text-align:center">{r["ce_state"]}</td>'
            f'<td style="{td}background:{call_bg}"><b>{r["ce"]:,.2f}</b></td>'
            f'<td style="{td}background:{call_bg}">{ci}</td>'
            f'<td style="{td}background:{call_bg}">{r["ce_extrinsic"]:,.2f}</td>'
            + (f'<td style="{td}background:{call_bg};color:{PURPLE}"><b>{_dash(r["ce_iv"])}</b></td>' if has_iv else "")
            + f'<td style="{td}background:{mid_bg};text-align:center"><b>{r["strike"]:,.0f}</b></td>'
            + (f'<td style="{td}background:{put_bg};color:{PURPLE}"><b>{_dash(r["pe_iv"])}</b></td>' if has_iv else "")
            + f'<td style="{td}background:{put_bg}">{pi}</td>'
            f'<td style="{td}background:{put_bg}">{r["pe_extrinsic"]:,.2f}</td>'
            f'<td style="{td}background:{put_bg}"><b>{r["pe"]:,.2f}</b></td>'
            f'<td style="{td}background:{put_bg};text-align:center">{r["pe_state"]}</td>'
            f'<td class="hn" style="{td}text-align:left;color:#64748b">{html.escape(r["how"])}</td></tr>')
    box = f"max-height:{max_height}px;overflow:auto;" if max_height else "overflow-x:auto;overflow-y:hidden;"   # y hidden: no empty strip under the last row
    return (f'{NARROW_CSS}<div style="{box}border:1px solid #dde5f0;border-radius:6px;background:#fff">'
            '<table style="border-collapse:collapse;width:100%;font-family:sans-serif;margin:0">'   # margin:0 - Streamlit adds 16px below every table
            f'<thead style="position:sticky;top:0;z-index:1">{head}</thead><tbody>{"".join(body)}</tbody></table></div>')


def strike_ranges(day, path=None):
    """Every strike recorded on this day: lowest and highest CE / PE intrinsic with their times, and when the
    strike was first and last seen. Zeros (that leg is not in the money) are left out of min / max.
    Reads the one-line-per-second signal log."""
    return _ranges.strike_ranges(path or log_path(day))


def range_status(entry, now):
    """"near maximum" starts at near_max_pct (Trading Rules tab; 80 = top 20%) of today's MIN to MAX range.

    "near min" (up to near_min_points above MIN) is checked first, so it wins when the day's range is small.

    'near min', 'near maximum', 'above min', 'at minimum', or 'range just started' while MIN and MAX are the same."""
    # the live value counts too: the saved log can be a second behind
    low = min(entry["min"][0], now) if entry else now
    high = max(entry["max"][0], now) if entry else now
    if round(high - low, 2) <= 0:
        return "range just started"
    if round(now - low, 2) <= 0:
        return "at minimum"
    if _signal.NEAR_MIN_POINTS and round(now - low, 2) <= _signal.NEAR_MIN_POINTS:
        return "near min"
    return "near maximum" if (now - low) / (high - low) * 100 >= _signal.NEAR_MAX_PCT - 1e-9 else "above min"


def _range_html(current, ranges, now_ce, now_pe):
    """One row per strike, highest strike on top; the current strike is highlighted."""
    th = ("padding:3px 10px;border:1px solid #d5dce8;font-size:10px;color:#334155;text-align:center;"
          "background:#fff;white-space:nowrap;")
    td = ("padding:3px 10px;border:1px solid #e3e8f0;font-size:12px;text-align:right;white-space:nowrap;"
          "font-variant-numeric:tabular-nums;")

    def point(entry, key):
        if not entry:
            return "-"
        value, when = entry[key]
        return f'<b>{value:,.2f}</b> <span style="font-size:10px;color:#64748b">at {html.escape(when)}</span>'

    _signal.refresh_settings()  # a saved change on the Trading Rules tab applies at the next redraw

    def status(entry, now):
        """The current value's place in today's range at this strike, in words (current strike only)."""
        if not now:  # this leg has no intrinsic right now
            return "-"
        text = range_status(entry, now)
        look = {"near maximum": "background:#0b6b3a;color:#fff;font-weight:800",
                "above min": "background:#bbf7d0;color:#166534;font-weight:700",
                "near min": "background:#dc2626;color:#fff;font-weight:800",
                "at minimum": "background:#dc2626;color:#fff;font-weight:800"}.get(text, "color:#64748b")
        return (f'<span style="display:block;text-align:center;border-radius:4px;padding:1px 8px;{look}">'
                f'{text}</span>')

    def median(entry, now, is_now):
        """Middle of MIN and MAX; the current strike also says whether the value is above or below it."""
        result = median_status(entry, now if is_now else None)
        if not result:
            return "-"
        middle, text = result
        if not text:
            return f"<b>{middle:,.2f}</b>"
        look = {"above median": "background:#bbf7d0;color:#166534",
                "below median": "background:#fde68a;color:#92400e"}.get(text, "background:#e2e8f0;color:#334155")
        return (f"<b>{middle:,.2f}</b>"
                f'<span style="display:block;text-align:center;border-radius:4px;padding:0 6px;margin-top:2px;'
                f'font-size:10px;font-weight:700;{look}">{text}</span>')

    now_values = {"ce": now_ce, "pe": now_pe}
    strikes = sorted({*ranges, float(current)}, reverse=True)
    body = ""
    for strike in strikes:
        data = ranges.get(strike) or {}
        is_now = strike == float(current)
        mark = "background:#fef3c7;" if is_now else ""
        name = f'<b>{strike:,.0f}</b>' + (' <span style="font-size:10px;color:#b45309">◀ now</span>' if is_now else "")
        cells = ""
        for leg, bg in (("ce", "#f0fdf4"), ("pe", "#fef2f2")):
            style = f'{td}background:{"#fef3c7" if is_now else bg}'
            values = [point(data.get(leg), "min"), point(data.get(leg), "max"),
                      median(data.get(leg), now_values[leg], is_now),
                      status(data.get(leg), now_values[leg]) if is_now else "-"]
            cells += "".join(f'<td style="{style}">{value}</td>' for value in values)
        seen = f'{html.escape(data["first"])} – {html.escape(data["last"])}' if data else "-"
        body += (f'<tr><td style="{td}text-align:left;{mark}">{name}</td>{cells}'
                 f'<td style="{td}font-size:10px;color:#64748b;{mark}">{seen}</td></tr>')
    head = (f'<tr><th style="{th}" rowspan="2">Strike</th>'
            f'<th style="{th}color:{GREEN}" colspan="4">CE intrinsic</th>'
            f'<th style="{th}color:{RED}" colspan="4">PE intrinsic</th>'
            f'<th style="{th}" rowspan="2">First – last reading</th></tr><tr>'
            + "".join(f'<th style="{th}">{h}</th>' for h in ("MIN", "MAX", "Median", "Now", "MIN", "MAX", "Median", "Now")) + "</tr>")
    count = len(strikes)
    return (f'<div style="font-size:11px;font-weight:700;color:#14213d;margin:8px 0 3px">Intrinsic range today · '
            f'{count} strike{"s" if count != 1 else ""} · zeros left out'
            f'<span style="font-weight:600;color:{BLUE};margin-left:14px">Now at {current:,.0f}: '
            f'CE {_dash(now_ce)} · PE {_dash(now_pe)}</span></div>'
            '<div style="max-height:330px;overflow:auto"><table style="border-collapse:collapse;'
            f'font-family:sans-serif;min-width:960px;margin:0"><thead style="position:sticky;top:0;z-index:1">{head}</thead><tbody>{body}</tbody></table></div>')


def _live_card(rows):
    r = rows[0]  # the ATM row (always present)
    leader = "CE" if r["atm_ce"] > r["atm_pe"] else "PE" if r["atm_pe"] > r["atm_ce"] else "Equal"
    lead = abs(r["atm_ce"] - r["atm_pe"])
    ce_iv, pe_iv = _iv.strike_ivs(r["atm"], r["atm_ce"], r["atm_pe"], r["expiry"], spot=r["spot"])
    atm_iv = (ce_iv + pe_iv) / 2 if ce_iv and pe_iv else ce_iv or pe_iv
    top = "".join([
        _cell("NIFTY spot", _num(r["spot"])),
        _cell("ATM strike", f'{r["atm"]:,}', f'CE {_num(r["atm_ce"])} · PE {_num(r["atm_pe"])}'),
        _cell("Synthetic future (ATM)", _num(r["synthetic"]),
              f'{r["atm"]:,} {"+" if leader != "PE" else "−"} {_num(lead)} ({leader} leads)', ORANGE),
        _cell("Synthetic − spot", _signed(r["basis"]), "premium over spot" if r["basis"] >= 0 else "discount to spot",
              _tone(r["basis"])),
        _cell("Total extrinsic (ATM)", _num(r["total_extrinsic"]), f'straddle {_num(r["straddle"])}', PURPLE),
        _cell("ATM implied volatility", f'{_num(atm_iv)}%' if atm_iv else "-",
              f'CE {_num(ce_iv)}% · PE {_num(pe_iv)}%', "#0e7490"),
    ])
    shown = _calc_rows([
        {"time": ("ATM " if x["mode"] == "ATM" else "Fixed ") + x["recorded_at"][11:],
         "strike": x["strike"], "ce": x["ce"], "pe": x["pe"], "spot": x["spot"]} for x in rows], expiry=r["expiry"])
    return (
        '<div style="background:#fff;border:1px solid #dde5f0;border-radius:8px;padding:8px 12px">'
        f'<div style="display:flex;gap:10px 22px;flex-wrap:wrap">{top}</div>'
        '<div style="height:8px"></div>' + _calc_table(shown) +
        _range_html(r["strike"], strike_ranges(datetime.fromisoformat(r["recorded_at"]).date().isoformat()),
                    shown[0]["ce_intrinsic"], shown[0]["pe_intrinsic"]) +
        f'<div style="font-size:10px;color:#64748b;margin-top:10px">'
        f'ATM always follows the spot. Intrinsic = CE − PE on the ITM leg (the leg with the higher premium); '
        f'extrinsic = premium − intrinsic. Expiry {html.escape(r["expiry"])} · saved every {SLOT_MINUTES} min '
        f'between 09:15 and 15:30.</div></div>'
    )


def _live(client, contracts):
    expiry = st.session_state.get("syn_expiry")
    fixed = int(st.session_state.get("syn_strike") or 0) or None
    try:
        rows = take_reading(client, contracts, expiry, fixed,
                            last_spot=st.session_state.get("syn_last_spot"))
        st.session_state.syn_last_spot = rows[0]["spot"]
        st.session_state.syn_rows = rows
        today = datetime.now(INDIA_TIME).date()
        if st.session_state.get("syn_seen_day") != today:  # new browser session or new day
            st.session_state.syn_seen_day = today
            st.session_state.syn_last_seen = last_tick_tokens(today)
        last_seen = st.session_state.syn_last_seen
        st.session_state.syn_error = None
        for row in rows:
            token = (float(row["strike"]), row["ce"], row["pe"])
            if last_seen.get(row["mode"]) != token:  # every price change is saved for the whole day
                last_seen[row["mode"]] = token
                try:
                    append_tick(row)
                except OSError as error:
                    st.session_state.syn_error = f"Could not save price changes: {error}"
            try:
                record_reading(row)
            except OSError as error:
                st.session_state.syn_error = f"Could not save history: {error}"
    except Exception as error:  # network / API hiccups must not break the page
        st.session_state.syn_error = str(error)

    if st.session_state.get("syn_error"):
        st.warning(st.session_state.syn_error)
    rows = st.session_state.get("syn_rows")
    if rows:
        if fixed and not any(r["mode"] == "FIXED" for r in rows):
            st.caption(f"No price for strike {fixed:,} yet (not listed for this expiry or no trades).")
        st.markdown(_live_card(rows), unsafe_allow_html=True)
    elif not st.session_state.get("syn_error"):
        st.info("Waiting for prices...")


# ---------------- history charts ----------------
def _lines(frame, series, title, height=150):
    """series: [(column, colour, label)]. One point per saved reading; hover shows all values."""
    times = list(frame["Time"])
    values = [v for c, _, _ in series for v in frame[c].dropna()]
    low, high = min(values), max(values)
    pad = (high - low) * 0.1 or 1
    decimals = 1 if (high - low) < 20 else 0
    parts, x, y = _frame(height, low - pad, high + pad, times, lambda v: f"{v:,.{decimals}f}")
    for column, colour, _ in series:
        points = [(i, v) for i, v in enumerate(frame[column]) if pd.notna(v)]
        if len(points) > 1:
            parts.append('<polyline fill="none" stroke="%s" stroke-width="2" points="%s"/>' % (
                colour, " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in points)))
        for i, v in points:
            parts.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="2.2" fill="{colour}"/>')
    slot = (W - LEFT - RIGHT) / len(times)
    for i in range(len(times)):
        text = f"{times[i]:%H:%M}  " + "  ".join(f"{label} {_num(frame[c].iloc[i])}" for c, _, label in series)
        parts.append(f'<rect x="{x(i) - slot / 2:.1f}" y="{TOP}" width="{slot:.1f}" height="{height - TOP - BOTTOM}" '
                     f'fill="#000" fill-opacity="0" onmouseover="this.setAttribute(\'fill-opacity\',0.06)" '
                     f'onmouseout="this.setAttribute(\'fill-opacity\',0)"><title>{html.escape(text)}</title></rect>')
    legend = " ".join(f'<span style="color:{c}">&#9679; {html.escape(l)}</span>' for _, c, l in series)
    return _wrap(title, height, parts, legend)


def _tick_log(day, choice):
    """Saved price changes of the day: ATM rows, or the rows of one fixed strike (oldest first)."""
    ticks = load_ticks(day)
    if choice == FOLLOW_ATM:
        ticks = ticks[ticks["mode"] == "ATM"]
    else:
        ticks = ticks[(ticks["mode"] == "FIXED") & (ticks["strike"] == float(choice.replace(",", "")))]
    return [{"time": f"{t:%H:%M:%S}", "strike": k, "ce": c, "pe": p}
            for t, k, c, p in zip(ticks["time"], ticks["strike"], ticks["ce"], ticks["pe"])]


def _with_iv(frame):
    """Copy of the saved 5-minute readings with ce_iv, pe_iv, iv (average of the two) and iv_change (vs the
    previous reading). Worked out from the saved prices, so every past day has it too."""
    frame = frame.copy()
    pairs = [_iv.reading_ivs(r) for r in frame.to_dict("records")]
    frame["ce_iv"] = [p[0] for p in pairs]
    frame["pe_iv"] = [p[1] for p in pairs]
    frame["iv"] = [(a + b) / 2 if a is not None and b is not None else (a if a is not None else b)
                   for a, b in pairs]
    frame["iv_change"] = frame["iv"].astype(float).diff()
    return frame


def _iv_table(frame, max_height=340):
    """Table of the IV readings, newest first: time, spot, strike, CE IV, PE IV, average, change."""
    th = "padding:5px 8px;border:1px solid #dde5f0;font-size:11px;background:#f1f5f9;position:sticky;top:0;text-align:right;"
    td = "padding:4px 8px;border:1px solid #eef2f7;font-size:12px;text-align:right;"
    head = "".join(f'<th style="{th}">{h}</th>' for h in
                   ("Time", "NIFTY spot", "ATM strike", "CE IV %", "PE IV %", "Average IV %", "Change"))
    body = []
    for _, r in frame.iloc[::-1].iterrows():
        change = r["iv_change"]
        colour = GREEN if pd.notna(change) and change > 0 else RED if pd.notna(change) and change < 0 else "#64748b"
        shown = "-" if pd.isna(change) else f"{change:+.2f}"
        body.append(
            f'<tr><td style="{td}text-align:left">{r["Time"]:%H:%M}</td><td style="{td}">{_num(r["spot"])}</td>'
            f'<td style="{td}">{r["strike"]:,.0f}</td>'
            f'<td style="{td}color:{GREEN}"><b>{_dash(r["ce_iv"])}</b></td>'
            f'<td style="{td}color:{RED}"><b>{_dash(r["pe_iv"])}</b></td>'
            f'<td style="{td}color:{PURPLE}"><b>{_dash(r["iv"])}</b></td>'
            f'<td style="{td}color:{colour}">{shown}</td></tr>')
    return (f'<div style="max-height:{max_height}px;overflow:auto;border:1px solid #dde5f0;border-radius:6px;'
            f'background:#fff"><table style="border-collapse:collapse;width:100%;font-family:sans-serif;margin:0">'
            f'<thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>')


def _iv_section(frame):
    """History details only: NIFTY implied volatility at every saved 5-minute reading of the chosen day."""
    data = _with_iv(frame)
    st.markdown("**Implied volatility · every 5 minutes**")
    if data["iv"].dropna().empty:
        st.caption("No IV could be worked out for this day (prices at or below intrinsic value, or no time left).")
        return
    first, last = data.dropna(subset=["iv"]).iloc[0], data.dropna(subset=["iv"]).iloc[-1]
    low, high = data["iv"].min(), data["iv"].max()
    st.caption(f"Average IV: first {first['iv']:.2f}% at {first['Time']:%H:%M} · last {last['iv']:.2f}% at "
               f"{last['Time']:%H:%M} · low {low:.2f}% · high {high:.2f}%. Worked out from each saved CE/PE price "
               "(Black-76, forward from spot).")
    chart, table = st.columns([1, 1])
    chart.markdown(_lines(data, [("ce_iv", GREEN, "CE IV"), ("pe_iv", RED, "PE IV"), ("iv", PURPLE, "Average")],
                          "NIFTY implied volatility (%)", 190), unsafe_allow_html=True)
    table.markdown(_iv_table(data), unsafe_allow_html=True)
    st.download_button("Download IV history (CSV)", key="syn_iv_csv", file_name="nifty_iv_history.csv",
                       mime="text/csv",
                       data=data[["recorded_at", "spot", "strike", "ce", "pe", "ce_iv", "pe_iv", "iv"]]
                       .rename(columns={"iv": "average_iv"}).to_csv(index=False))


_DRIVERS = (("time", "Time passing"), ("spot", "Spot moved"), ("repricing", "Option prices repriced"))
_FLAT = 0.05      # IV points: a smaller total move is shown as "flat"


def _iv_changes(frame):
    """One dict per pair of consecutive saved readings: what moved, and why the average IV changed."""
    rows, readings = [], frame.to_dict("records")
    for before, after in zip(readings, readings[1:]):
        why = _iv.explain_change(before, after)
        if why is None:
            continue
        rolled = why["time"] is None
        effects = {k: why[k] for k, _ in _DRIVERS} if not rolled else {}
        if rolled:
            driver = "ATM strike moved"
        elif abs(why["total"]) < _FLAT:
            driver = "Flat"
        else:
            key = max(effects, key=lambda k: abs(effects[k]))
            driver = dict(_DRIVERS)[key] + (" ↑" if effects[key] > 0 else " ↓")
        rows.append({
            "time": after["Time"], "recorded_at": after["recorded_at"], "spot": after["spot"],
            "spot_change": after["spot"] - before["spot"], "strike": after["strike"],
            "ce_change": after["ce"] - before["ce"] if not rolled else None,
            "pe_change": after["pe"] - before["pe"] if not rolled else None,
            "iv": why["iv_after"], "iv_change": why["total"],
            "time_effect": why["time"], "spot_effect": why["spot"], "repricing_effect": why["repricing"],
            "driver": driver})
    return rows


def _signed(value, digits=2, limit=_FLAT):
    """Coloured +/- number; grey when it is (nearly) zero or missing."""
    if value is None or pd.isna(value):
        return '<span style="color:#94a3b8">-</span>'
    colour = GREEN if value >= limit else RED if value <= -limit else "#64748b"
    value = 0.0 if abs(value) < 0.5 * 10 ** -digits else value      # never show "-0.00"
    return f'<span style="color:{colour}">{value:+.{digits}f}</span>'


def _iv_change_table(rows, max_height=360):
    th = "padding:5px 8px;border:1px solid #dde5f0;font-size:11px;background:#f1f5f9;position:sticky;top:0;text-align:right;"
    td = "padding:4px 8px;border:1px solid #eef2f7;font-size:12px;text-align:right;"
    heads = ("Time", "NIFTY", "Δ spot", "ATM", "Δ CE price", "Δ PE price", "IV %", "Δ IV",
             "Time passing", "Spot moved", "Repriced", "Main driver")
    head = "".join(f'<th style="{th}">{h}</th>' for h in heads)
    body = "".join(
        f'<tr><td style="{td}text-align:left">{r["time"]:%H:%M}</td><td style="{td}">{_num(r["spot"])}</td>'
        f'<td style="{td}">{_signed(r["spot_change"], 1, 0.5)}</td><td style="{td}">{r["strike"]:,.0f}</td>'
        f'<td style="{td}">{_signed(r["ce_change"], 1, 0.5)}</td><td style="{td}">{_signed(r["pe_change"], 1, 0.5)}</td>'
        f'<td style="{td}color:{PURPLE}"><b>{r["iv"]:.2f}</b></td><td style="{td}"><b>{_signed(r["iv_change"])}</b></td>'
        f'<td style="{td}">{_signed(r["time_effect"])}</td><td style="{td}">{_signed(r["spot_effect"])}</td>'
        f'<td style="{td}">{_signed(r["repricing_effect"])}</td>'
        f'<td style="{td}text-align:left;font-weight:600">{html.escape(r["driver"])}</td></tr>'
        for r in rows[::-1])
    return (f'<div style="max-height:{max_height}px;overflow:auto;border:1px solid #dde5f0;border-radius:6px;'
            f'background:#fff;margin-bottom:12px"><table style="border-collapse:collapse;width:100%;font-family:sans-serif;margin:0">'
            f'<thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>')


def _iv_change_section(frame, history):
    """History details only: what changed the IV between saved 5-minute readings, with a split of each move
    into time passing, spot moving and the option prices being repriced."""
    st.markdown("**IV changes · what moved the volatility**")
    rows = _iv_changes(frame)
    if not rows:
        st.caption("Needs at least two saved readings with a usable IV.")
        return
    same = [r for r in rows if r["time_effect"] is not None]
    rolled = sum(r["iv_change"] for r in rows if r["time_effect"] is None)
    total = sum(r["iv_change"] for r in rows)
    parts = {k: sum(r[f"{k}_effect"] for r in same) for k, _ in _DRIVERS}
    st.caption(
        f"Day move {total:+.2f} IV points over {len(rows)} steps = time passing {parts['time']:+.2f} · spot moving "
        f"{parts['spot']:+.2f} · option prices repriced {parts['repricing']:+.2f} · ATM strike changes {rolled:+.2f} "
        f"({len(rows) - len(same)} steps). Each step is split by recalculating the IV with only the clock, then "
        "the spot, then the prices changed. \"Repriced\" is the part the market itself decided.")
    st.markdown(_iv_change_table(rows), unsafe_allow_html=True)
    every = []
    for day, part in history[history["mode"] == "ATM"].groupby(history["Time"].dt.date):
        every += _iv_changes(part.reset_index(drop=True))
    export = pd.DataFrame(every).drop(columns=["time"]) if every else pd.DataFrame()
    st.download_button("Download IV changes, all days (CSV)", key="syn_iv_change_csv",
                       file_name="nifty_iv_changes.csv", mime="text/csv", data=export.to_csv(index=False))


def _history():
    history = load_history()
    st.markdown("**History · every 5 minutes, 09:15 – 15:30**")
    if history.empty:
        st.info("No readings saved yet. They are saved every 5 minutes between 09:15 and 15:30 while this "
                "dashboard is open. To keep collecting with it closed, run "
                "`python .\\Option_chain\\synthetic_future.py` in a terminal.")
        log = _tick_log(datetime.now(INDIA_TIME).date(), FOLLOW_ATM)
        if log:
            st.caption(f"{len(log)} ATM price changes saved today.")
            st.markdown(_calc_table(_calc_rows(log[-400:])[::-1], 340), unsafe_allow_html=True)
        return

    days = sorted(history["Time"].dt.date.unique(), reverse=True)
    pick_day, pick_strike, note = st.columns([1, 1, 4])
    day = pick_day.selectbox("Day", days, format_func=lambda d: f"{d:%a %d %b %Y}", key="syn_day")
    day_rows = history[history["Time"].dt.date == day]
    fixed_strikes = sorted(day_rows.loc[day_rows["mode"] == "FIXED", "strike"].unique())
    options = [FOLLOW_ATM] + [f"{int(s):,}" for s in fixed_strikes]
    choice = pick_strike.selectbox("Strike", options, key="syn_hist_strike")
    frame = day_rows[day_rows["mode"] == "ATM"] if choice == FOLLOW_ATM else \
        day_rows[(day_rows["mode"] == "FIXED") & (day_rows["strike"] == float(choice.replace(",", "")))]
    frame = frame.reset_index(drop=True)
    if frame.empty:
        st.info("No readings for this choice.")
        return
    note.caption(f"{len(frame)} readings · first {frame['Time'].iloc[0]:%H:%M}, last {frame['Time'].iloc[-1]:%H:%M} IST. "
                 "Intrinsic = CE − PE on the ITM leg; extrinsic = premium − intrinsic.")

    c1, c2, c3 = st.columns(3)
    c1.markdown(_lines(frame, [("spot", BLUE, "Spot"), ("synthetic", ORANGE, "Synthetic future")],
                       "Spot vs synthetic future"), unsafe_allow_html=True)
    c2.markdown(_lines(frame, [("ce_extrinsic", GREEN, "CE ext"), ("pe_extrinsic", RED, "PE ext"),
                               ("total_extrinsic", PURPLE, "Total")],
                       "Extrinsic (time) value melting"), unsafe_allow_html=True)
    c3.markdown(_lines(frame, [("ce", GREEN, "CE"), ("pe", RED, "PE"), ("straddle", PURPLE, "Straddle")],
                       "Option prices at the strike"), unsafe_allow_html=True)

    _iv_section(frame)
    _iv_change_section(frame, history)

    view = st.radio("Calculation history", ["Every 5 minutes (saved all day)", "Every price change (saved all day)"],
                    horizontal=True, key="syn_view")
    if view.startswith("Every 5"):
        rows = [{"time": f"{t:%H:%M}", "strike": k, "ce": c, "pe": p}
                for t, k, c, p in zip(frame["Time"], frame["strike"], frame["ce"], frame["pe"])]
        st.markdown(_calc_table(_calc_rows(rows)[::-1], 340), unsafe_allow_html=True)
    else:
        log = _tick_log(day, choice)
        st.caption(f"{len(log)} price changes saved on {day:%d %b} (every change, kept all day on disk; "
                   "each new day starts a new file). Showing the latest 400.")
        if log:
            st.markdown(_calc_table(_calc_rows(log[-400:])[::-1], 340), unsafe_allow_html=True)
    st.download_button("Download 5-minute history (CSV)", data=history.drop(columns=["Time"]).to_csv(index=False),
                       file_name="nifty_synthetic_future_history.csv", mime="text/csv")


# ---------------- tab ----------------
def _use_atm():
    last = st.session_state.get("syn_last_spot")
    if last:
        st.session_state.syn_strike = atm_strike(last)


def _controls(expiries):
    e_col, s_col, b_col, _ = st.columns([1, 1.2, 0.8, 3])
    e_col.selectbox("Weekly expiry", expiries, format_func=lambda d: f"{d:%a %d %b %Y}", key="syn_expiry")
    st.session_state.setdefault("syn_strike", 0)
    s_col.number_input("Also monitor a fixed strike (0 = none)", min_value=0, step=STRIKE_STEP,
                       key="syn_strike")
    b_col.button("Use current ATM", on_click=_use_atm)
    st.caption("ATM always follows the spot and is always recorded. A fixed strike is recorded next to it, "
               "so you can watch how its time value melts all day.")
    if not in_market_hours(datetime.now(INDIA_TIME).replace(tzinfo=None)):
        st.caption("Market is closed: prices show the last quotes and nothing is saved until 09:15.")


def render_synthetic_tab(client):
    mtime = _core.SCRIP_MASTER_PATH.stat().st_mtime if _core.SCRIP_MASTER_PATH.exists() else 0
    try:
        contracts = _contracts(str(_core.SCRIP_MASTER_PATH), mtime)
    except Exception as error:
        st.error(f"Could not read scrip_master.csv: {error}")
        return
    expiries = upcoming_expiries(contracts)
    if not expiries:
        st.error("No upcoming NIFTY expiry in scrip_master.csv. Run "
                 "`python Cache/cachefile.py --refresh-cache` to download the latest contracts.")
        return

    st.markdown(
        "<style>div[class*='st-key-synthetic'] [data-testid='stSelectbox'] label p,"
        "div[class*='st-key-synthetic'] label p{font-size:.75rem}</style>", unsafe_allow_html=True)
    with st.container(key="synthetic"):
        if hasattr(st, "fragment"):
            # Controls live in a fragment so using them reruns only this panel; a full rerun
            # would make Streamlit jump back to the first ("Live") tab.
            st.fragment(_controls)(expiries)
            st.fragment(run_every=LIVE_REFRESH_SECONDS)(_live)(client, contracts)
            render_cum_intrinsic()  # cumulative intrinsic, refreshed every second
            st.fragment(run_every=5)(_history)()
        else:  # old Streamlit: one pass per rerun
            _controls(expiries)
            _live(client, contracts)
            render_cum_intrinsic()
            _history()


def render_synthetic_summary():
    """Display-only copy of the live synthetic card + cumulative BUY strip (for the Live page).

    It reads the rows the monitor tab already fetched each second, so it adds no extra price
    requests. The expiry / fixed strike are changed on the monitor tab."""
    def run():
        if st.session_state.get("syn_error"):
            st.warning(st.session_state.syn_error)
        rows = st.session_state.get("syn_rows")
        if rows:
            st.markdown(_live_card(rows), unsafe_allow_html=True)
        else:
            st.info("Waiting for prices...")
    if hasattr(st, "fragment"):
        st.fragment(run_every=LIVE_REFRESH_SECONDS)(run)()
    else:
        run()
    render_cum_intrinsic()
