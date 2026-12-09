"""Tab: second-by-second history of the cumulative-intrinsic BUY / NO BUY signals (CE and PE)."""
import html
from datetime import datetime

import pandas as pd
import streamlit as st

from Option_chain import signal_cache
from Option_chain import synthetic_future_cum_intrinsic as ci
from Option_chain.synthetic_future import INDIA_TIME

GREEN, RED = "#16a36a", "#e34b4b"


def available_days():
    """Days that have a signal log, newest first."""
    prefix, suffix = "nifty_intrinsic_signals_", ".csv"
    names = [p.name for p in ci.STATE_DIR.glob(prefix + "*" + suffix)] if ci.STATE_DIR.is_dir() else []
    return sorted((n[len(prefix):-len(suffix)] for n in names), reverse=True)


def load_log(day):
    path = ci.log_path(day)
    if not path.is_file() or path.stat().st_size == 0:
        return pd.DataFrame(columns=ci.LOG_COLUMNS)
    return pd.read_csv(path, on_bad_lines="skip")


def summarize(frame):
    """BUY counts for CE and PE and per-half-hour breakdown."""
    if frame.empty:
        return {"seconds": 0, "ce_buys": 0, "pe_buys": 0, "both": 0, "by_slot": pd.DataFrame()}
    ce, pe = frame["ce_signal"] == "BUY", frame["pe_signal"] == "BUY"
    slot = frame["time"].str[:2] + ":" + (frame["time"].str[3:5].astype(int) // 30 * 30).astype(str).str.zfill(2)
    by_slot = pd.DataFrame({"Half-hour from": slot, "CALL BUY": ce.astype(int), "PUT BUY": pe.astype(int),
                            "Seconds": 1}).groupby("Half-hour from", as_index=False).sum()
    return {"seconds": len(frame), "ce_buys": int(ce.sum()), "pe_buys": int(pe.sum()),
            "both": int((ce & pe).sum()), "by_slot": by_slot}


def apply_rule(frame):
    """Signals recalculated for the whole day (oldest first) with the CURRENT rule, so rows saved before a
    rule change do not keep their old BUY. Only what is shown changes: the log file is not rewritten."""
    ci.refresh_settings()
    frame = frame.copy()
    trend, trends = ci.NO_TREND, []
    for strike in (frame["strike"] if "strike" in frame else [None] * len(frame)):
        trend = ci.next_trend(trend, strike)
        trends.append(trend)
    for leg in ("ce", "pe"):
        window, signals = [], []
        for value, trend in zip(pd.to_numeric(frame[f"{leg}_intrinsic"], errors="coerce").fillna(0.0), trends):
            allowed = ci.strike_ok(leg.upper(), trend)
            signals.append(ci.signal(window, value) if allowed else "NO BUY")
            window = ci.next_window(window, value, allowed)
        frame[f"{leg}_signal"] = pd.Series(signals, index=frame.index, dtype=object)
    return frame


def shown_rows(frame):
    """Rows for the on-screen table, filtered BEFORE the row limit. The log itself keeps every second."""
    if ci.SHOW_NO_BUY or frame.empty:
        return frame
    return frame[(frame["ce_signal"] == "BUY") | (frame["pe_signal"] == "BUY")]


def _table(frame):
    th = "padding:2px 4px;border:1px solid #d5dce8;font-size:9px;color:#334155;white-space:nowrap;background:#f8fafc;"
    td = "padding:1px 4px;border:1px solid #e3e8f0;font-size:10px;text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums;"
    heads = ["Time", "NIFTY", "Strike", "CE", "PE", "CE intrinsic", "PE intrinsic", "CE signal", "PE signal",
             "Cum CE", "Cum PE"]
    body = []

    def sig(value, leg):
        if value == "BUY":
            return f'<td style="{td}background:{GREEN};color:#fff;font-weight:800;text-align:center">✔ {leg} BUY</td>'
        return f'<td style="{td}color:#94a3b8;text-align:center">{"NO BUY" if ci.SHOW_NO_BUY else ""}</td>'

    def num(value):
        try:
            return f"{float(value):,.2f}"
        except (TypeError, ValueError):
            return "-"
    for r in frame.itertuples():
        body.append(
            f'<tr><td style="{td}text-align:left">{html.escape(str(r.time))}</td><td class="hs" style="{td}">{num(r.spot)}</td>'
            f'<td style="{td}">{num(r.strike).replace(".00", "")}</td><td style="{td}">{num(r.ce)}</td>'
            f'<td style="{td}">{num(r.pe)}</td><td style="{td}">{num(r.ce_intrinsic)}</td>'
            f'<td style="{td}">{num(r.pe_intrinsic)}</td>{sig(r.ce_signal, 'CE')}{sig(r.pe_signal, 'PE')}'
            f'<td class="hs" style="{td}">{num(r.cum_ce)}</td><td class="hs" style="{td}">{num(r.cum_pe)}</td></tr>')
    def header(h):
        if h in ("Cum CE", "Cum PE", "NIFTY"):
            return f'<th class="hs" style="{th}">{h}</th>'
        if h == "CE signal":   # only the two signal headers are coloured: CE green, bold
            return f'<th style="{th}background:#dcfce7;color:#15803d;font-weight:800;font-size:10px">{h}</th>'
        if h == "PE signal":   # PE red, bold
            return f'<th style="{th}background:#fee2e2;color:#b91c1c;font-weight:800;font-size:10px">{h}</th>'
        return f'<th style="{th}">{h}</th>'
    head = "".join(header(h) for h in heads)
    return ('<style>@media (max-width:700px){.hs{display:none}}</style>'
            '<div style="max-height:420px;overflow:auto;border:1px solid #dde5f0;border-radius:6px;background:#fff">'
            '<table style="border-collapse:collapse;width:100%;font-family:sans-serif">'
            f'<thead style="position:sticky;top:0;z-index:1"><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table></div>')


def _metrics(summary):
    def cell(label, value, color="#0f172a", sub=""):
        return (f'<div style="min-width:0"><div style="font-size:9px;color:#64748b">{html.escape(label)}</div>'
                f'<div style="font-size:18px;font-weight:700;color:{color}">{value}</div>'
                f'<div style="font-size:10px;color:#64748b">{html.escape(sub)}</div></div>')
    n = summary["seconds"] or 1
    return ('<div style="background:#fff;border:1px solid #dde5f0;border-radius:8px;padding:8px 12px">'
            '<div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:8px 14px">'
            + cell("CALL (CE) BUY signals", f'{summary["ce_buys"]:,}', GREEN, f'{summary["ce_buys"] / n:.1%} of seconds')
            + cell("PUT (PE) BUY signals", f'{summary["pe_buys"]:,}', RED, f'{summary["pe_buys"] / n:.1%} of seconds')
            + cell("Both BUY together", f'{summary["both"]:,}')
            + cell("Seconds recorded", f'{summary["seconds"]:,}') + '</div></div>')


def _body():
    days = available_days()
    today = datetime.now(INDIA_TIME).date().isoformat()
    if today not in days:
        days = [today] + days
    day = st.selectbox("Day", days, key="sig_day")
    cache = signal_cache.get(day)
    if not cache.count:
        st.info("No signals recorded for this day yet. Seconds are recorded while the "
                "'Synthetic future & strike monitor' tab is open (09:15 – 15:30).")
        return
    summary = cache.summary()
    st.markdown(_metrics(summary), unsafe_allow_html=True)
    if not summary["by_slot"].empty:
        st.markdown("**BUY signals per half-hour**")
        st.dataframe(summary["by_slot"], hide_index=True, use_container_width=True)
    st.markdown("**Second by second (newest first)**")
    rows = st.selectbox("Rows shown", [300, 1000, 5000, "All"], key="sig_rows")
    shown = cache.newest(None if rows == "All" else int(rows), buy_only=not ci.SHOW_NO_BUY)
    st.markdown(_table(shown), unsafe_allow_html=True)
    # the file is read only when asked for (not rebuilt every 2 seconds)
    if st.session_state.get("sig_csv_day") == day:
        st.download_button("Download day as CSV (signals as recorded)", load_log(day).to_csv(index=False),
                           f"intrinsic_signals_{day}.csv", "text/csv", key="sig_csv_download")
    elif st.button("Prepare CSV download", key="sig_csv_prepare"):
        st.session_state["sig_csv_day"] = day
        st.rerun(scope="fragment") if hasattr(st, "fragment") else st.rerun()
    entries = "BUY entries (NO BUY values are skipped)" if ci.REFERENCE_ROWS == "BUY" else "entries"
    st.caption(f"BUY = this second's intrinsic value is higher than each of the last {ci.LOOKBACK} {entries}. CE and PE "
               f"are judged separately; zeros are skipped, and the first {ci.LOOKBACK} non-zero values only fill the list. "
               + (" No CE BUY after the strike steps down, no PE BUY after it steps up." if ci.STRIKE_TREND else "")
               + " It is a simple rule, not a prediction or advice.")


def render_signal_history_tab():
    if hasattr(st, "fragment"):
        st.fragment(run_every=2)(_body)()
    else:
        _body()


def _second_by_second():
    today = datetime.now(INDIA_TIME).date().isoformat()
    cache = signal_cache.get(today)
    st.markdown('<div style="font-size:12px;font-weight:700;color:#334155">'
                'Second by second (newest first)</div>', unsafe_allow_html=True)
    if not cache.count:
        st.info("No signals recorded today yet. Seconds are recorded while the dashboard is running "
                "(09:15 – 15:30).")
        return
    rows = st.selectbox("Rows shown", [300, 1000, 5000, "All"], key="live_sig_rows",
                        label_visibility="collapsed")
    shown = cache.newest(None if rows == "All" else int(rows), buy_only=not ci.SHOW_NO_BUY)
    st.markdown(_table(shown), unsafe_allow_html=True)


def render_second_by_second():
    """Only today's second-by-second table (used on the Live page)."""
    if hasattr(st, "fragment"):
        st.fragment(run_every=2)(_second_by_second)()
    else:
        _second_by_second()
