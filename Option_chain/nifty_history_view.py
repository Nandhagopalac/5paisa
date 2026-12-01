"""NIFTY daily history (5paisa daily candles) and "is NIFTY above ...?" checks, for the History details tab.

Levels always come from days BEFORE the day being checked. "Above" means strictly greater.
"""
import html
import time
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

from Option_chain import nifty_monthly_returns
from Option_chain.nifty_ohlc_panel import market_closed
from Option_chain.synthetic_future import INDIA_TIME, SPOT_REQUEST

HISTORY_DAYS = 400        # calendar days of daily candles to request
RELOAD_SECONDS = 600      # refresh the daily candles every 10 minutes
RETRY_SECONDS = 60        # after a failed request
GREEN, RED, GREY = "#16a36a", "#e34b4b", "#64748b"


def clean_daily(frame):
    """5paisa candles -> one row per date, oldest first: date, open, high, low, close."""
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        raise ValueError("5paisa returned no daily candles")
    out = pd.DataFrame({"date": pd.to_datetime(frame["Datetime"].astype(str).str[:10]).dt.date})
    for name in ("open", "high", "low", "close"):
        out[name] = pd.to_numeric(frame[name.title()], errors="coerce").values
    out = out.dropna()
    out = out[(out[["open", "high", "low", "close"]] > 0).all(axis=1)]
    if out.empty:
        raise ValueError("5paisa daily candles had no usable prices")
    return out.drop_duplicates("date", keep="last").sort_values("date").reset_index(drop=True)


def fetch_daily(client, today):
    return clean_daily(client.historical_data(SPOT_REQUEST["Exch"], SPOT_REQUEST["ExchType"],
                                              SPOT_REQUEST["ScripCode"], "1d",
                                              f"{today - timedelta(days=HISTORY_DAYS)}", f"{today}"))


def _week(day):
    return day - timedelta(days=day.weekday())      # the Monday of that week


def levels(daily, day):
    """[(name, price level or None, date it was made or None)] using only days before `day`."""
    past = daily[daily["date"] < day]
    month_start = day.replace(day=1)
    last_month = (month_start - timedelta(days=1)).replace(day=1)

    def high(rows):
        if rows.empty:
            return None, None
        top = rows.loc[rows["high"].idxmax()]
        return float(top["high"]), top["date"]

    previous = past.iloc[-1] if not past.empty else None
    weeks = past["date"].map(_week)
    months = past["date"].map(lambda d: d.replace(day=1))
    # a month whose first days are older than the downloaded data would give a wrong (too low) high
    complete = not daily.empty and daily["date"].iloc[0] <= last_month + timedelta(days=6)
    return [
        ("Yesterday close", *((float(previous["close"]), previous["date"]) if previous is not None else (None, None))),
        ("Yesterday high", *((float(previous["high"]), previous["date"]) if previous is not None else (None, None))),
        ("Last week high", *high(past[weeks == _week(day) - timedelta(days=7)])),
        ("This week high (before today)", *high(past[weeks == _week(day)])),
        ("Last month high", *(high(past[months == last_month]) if complete else (None, None))),
        ("This month high (before today)", *high(past[months == month_start])),
    ]


def reference_point(daily, spot, now):
    """(day being checked, current price, text) or None.

    On weekends and before 09:15 there is no session today, so the last completed day is checked.
    """
    if market_closed(now):
        done = daily[daily["date"] < now.date()]
        if done.empty:
            return None
        last = done.iloc[-1]
        return last["date"], float(last["close"]), f"close of {last['date']:%d %b %Y} (no session now)"
    if not spot:
        return None
    return now.date(), float(spot), f"latest NIFTY quote, shown {now:%d %b %Y %H:%M:%S}"


def checks_html(current, rows, label):
    th = "padding:4px 10px;border:1px solid #d5dce8;font-size:11px;color:#334155;text-align:center;"
    td = "padding:4px 10px;border:1px solid #e3e8f0;font-size:12px;text-align:right;font-variant-numeric:tabular-nums;"
    body = ""
    for name, level, made in rows:
        if level is None:
            body += (f'<tr><td style="{td}text-align:left">NIFTY &gt; {html.escape(name)}</td>'
                     f'<td style="{td}text-align:center;color:{GREY}" colspan="4">no data for this period yet</td></tr>')
            continue
        gap = current - level
        colour, answer = (GREEN, "✔ YES") if gap > 0 else (RED, "✘ NO")
        body += (f'<tr><td style="{td}text-align:left">NIFTY &gt; {html.escape(name)}</td>'
                 f'<td style="{td}"><b>{level:,.2f}</b></td><td style="{td}color:{GREY}">{made:%a %d %b}</td>'
                 f'<td style="{td}color:{colour}">{gap:+,.2f}</td>'
                 f'<td style="{td}text-align:center;background:{colour};color:#fff;font-weight:700">{answer}</td></tr>')
    heads = "".join(f'<th style="{th}">{h}</th>' for h in ("Check", "Level", "Level date", "Points from level", "Above?"))
    return (f'<div style="font-size:12px;color:#334155;margin-bottom:4px">Current: <b style="font-size:16px">'
            f'{current:,.2f}</b> <span style="color:{GREY}">({html.escape(label)})</span></div>'
            '<div style="overflow-x:auto"><table style="border-collapse:collapse;font-family:sans-serif;background:#fff;'
            f'min-width:640px"><tr>{heads}</tr>{body}</table></div>')


def records(daily):
    """Daily records, newest first, with each day's CLOSE checked against the earlier levels."""
    names = {"Yesterday close": "Close > prev close", "Yesterday high": "Close > prev high",
             "Last week high": "Close > last week high", "Last month high": "Close > last month high"}
    out = []
    for row in daily.itertuples():
        found = {name: level for name, level, _ in levels(daily, row.date)}
        previous = found["Yesterday close"]
        line = {"Date": f"{row.date:%d-%b-%Y}", "Open": row.open, "High": row.high, "Low": row.low,
                "Close": row.close, "Change": None if previous is None else round(row.close - previous, 2)}
        for name, title in names.items():
            line[title] = "-" if found[name] is None else "YES" if row.close > found[name] else "NO"
        out.append(line)
    return pd.DataFrame(out[::-1])


def _body(client):
    st.markdown("**NIFTY 50 · daily history and breakout checks**")
    now = datetime.now(INDIA_TIME)
    cache = st.session_state.setdefault("nifty_daily", {})
    age = time.monotonic() - cache.get("tried", float("-inf"))
    wait = RETRY_SECONDS if cache.get("error") else RELOAD_SECONDS
    if cache.get("day") != now.date() or age >= wait:
        cache.update(day=now.date(), tried=time.monotonic())
        try:
            cache["data"], cache["error"] = fetch_daily(client, now.date()), ""
            cache["fetched"] = now.date()  # the day the candles in "data" were downloaded
        except Exception as error:  # keep the last good data; never break the page
            cache["error"] = f"Could not load daily history from 5paisa: {error}"
    if cache.get("error"):
        st.warning(cache["error"])
    daily = cache.get("data")
    if daily is None:
        return
    point = reference_point(daily, st.session_state.get("syn_last_spot"), now)
    if point is None:
        st.info("Waiting for the live NIFTY price...")
    else:
        day, current, label = point
        if day > daily["date"].iloc[-1] + timedelta(days=4):
            st.warning(f"Daily history ends on {daily['date'].iloc[-1]:%d %b %Y}: 'yesterday' may be out of date.")
        st.markdown(checks_html(current, levels(daily, day), label), unsafe_allow_html=True)
    try:
        nifty_monthly_returns.render(daily, cache.get("fetched", now.date()), now, point)
    except Exception as error:  # the rest of the history must still show
        st.warning(f"Monthly returns could not be shown: {error}")
    st.markdown("**Daily records**")
    table = records(daily)
    rows = st.selectbox("Days shown", [20, 60, 120, "All"], key="nifty_daily_rows")
    shown = table if rows == "All" else table.head(int(rows))
    prices = {c: "{:,.2f}" for c in ("Open", "High", "Low", "Close")} | {"Change": "{:+,.2f}"}
    st.dataframe(shown.style.format(prices, na_rep="-"), hide_index=True, use_container_width=True)
    st.download_button("Download NIFTY daily history (CSV)", table.to_csv(index=False),
                       file_name="nifty_daily_history.csv", mime="text/csv")
    st.caption("Source: 5paisa daily candles. Compare the latest rows with NSE's official data. In the table, "
               "each day's close is checked against levels from earlier days. Past levels, not advice.")


def render_nifty_history(client):
    if hasattr(st, "fragment"):
        st.fragment(run_every=5)(_body)(client)
    else:
        _body(client)
