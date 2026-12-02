"""NIFTY spot Open / High / Low / Current table, shown beside the synthetic future table.

The values come from the NIFTY index quote the synthetic table already fetches every second
(OpenRate, High, Low, LastRate). If 5paisa leaves open / high / low empty or inconsistent,
they are rebuilt from the session's 1-minute candles. On weekends and before 09:15 the
candles of the last trading session are shown, labelled with its date.
"""
import time
from datetime import datetime, timedelta

import pandas as pd

from Option_chain.synthetic_future import INDIA_TIME, SPOT_REQUEST

AVG_RANGE = 200       # average daily NIFTY movement, in points (change it here)
CANDLE_SECONDS = 60   # at most one candle request per minute (fallback only)
LOOKBACK_DAYS = 10    # how far back to look for the last session when the market is closed

GREY, GREEN, RED, BLUE, ORANGE = "#787a87", "#089981", "#c4322f", "#311698", "#eeaa70"


def _number(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def from_quote(quote):
    """(open, high, low, current) from a market-feed tick, or None if unusable."""
    quote = quote or {}
    o, h, l, c = (_number(quote.get(k)) for k in ("OpenRate", "High", "Low", "LastRate"))
    if min(o, h, l, c) <= 0 or h < l or not l <= o <= h:
        return None
    return o, max(h, c), min(l, c), c  # the last price can lead high / low briefly


def candle_ohlc(client, day, allow_earlier=False):
    """(session date, open, high, low) from 1-minute candles, or None.

    With allow_earlier, the latest session on or before `day` is used.
    """
    start = day - timedelta(days=LOOKBACK_DAYS) if allow_earlier else day
    frame = client.historical_data(SPOT_REQUEST["Exch"], SPOT_REQUEST["ExchType"],
                                   SPOT_REQUEST["ScripCode"], "1m", f"{start}", f"{day}")
    if not isinstance(frame, pd.DataFrame) or frame.empty:
        return None
    dates = frame["Datetime"].astype(str).str[:10]
    wanted = (dates >= f"{start}") & (dates <= f"{day}")
    if not wanted.any():
        return None
    session = dates[wanted].max()
    frame = frame[dates == session].sort_values("Datetime")
    return (session, float(frame["Open"].iloc[0]), float(frame["High"].max()),
            float(frame["Low"].min()))


def market_closed(now):
    """True on weekends and before 09:15, when there is no session for today."""
    return now.weekday() >= 5 or (now.hour, now.minute) < (9, 15)


def day_ohlc(client, quote, cache, now=None, clock=None):
    """(open, high, low, current, source) or None. `cache` is a dict kept between refreshes.

    When None is returned, cache["reason"] says why.
    """
    values = from_quote(quote)
    if values:
        return (*values, "5paisa quote")
    current = _number((quote or {}).get("LastRate"))
    if current <= 0:
        cache["reason"] = "No NIFTY spot price in the 5paisa quote."
        return None
    now = now or datetime.now(INDIA_TIME)
    clock = time.monotonic() if clock is None else clock
    day, closed = now.date(), market_closed(now)
    if cache.get("key") != (day, closed):
        cache.clear()
        cache["key"] = (day, closed)
    if "at" not in cache or clock - cache["at"] >= CANDLE_SECONDS:
        cache["at"] = clock
        try:
            candles = candle_ohlc(client, day, allow_earlier=closed)
            problem = "5paisa returned no 1-minute candles."
        except Exception as error:  # keep the last good candles
            candles, problem = None, f"Candle request failed ({type(error).__name__})."
        if candles:
            cache["candles"] = candles
        else:
            fields = ", ".join(f"{k}={(quote or {}).get(k)}" for k in ("OpenRate", "High", "Low"))
            cache["reason"] = f"Quote has {fields}. {problem}"
    if "candles" not in cache:
        return None
    session, o, h, l = cache["candles"]
    # keep any new high / low seen in the live price between candle requests
    h, l = max(h, current), min(l, current)
    cache["candles"] = (session, o, h, l)
    return o, h, l, current, f"1-minute candles of {datetime.fromisoformat(session):%d-%b-%Y}"


def calculate(o, h, l, c, avg=AVG_RANGE):
    """Return all derived values from the day's open, high, low and current."""
    day_range = h - l
    return {
        "move": c - o,                      # current vs open
        "up_from_open": h - o,
        "down_from_open": o - l,
        "from_high": c - h,                 # zero or negative
        "from_low": c - l,                  # zero or positive
        "range": day_range,
        "used_pct": day_range / avg * 100,
        "left": max(avg - day_range, 0),
        "extra": max(day_range - avg, 0),
        "position": (c - l) / day_range * 100 if day_range > 0 else None,
        "avg_upper": l + avg,               # level if range from day low = avg
        "avg_lower": h - avg,               # level if range from day high = avg
    }


def direction(points):
    points = round(points, 2)
    if points > 0:
        return f"▲ {points:,.2f} points UP", GREEN
    if points < 0:
        return f"▼ {abs(points):,.2f} points DOWN", RED
    return "No change", GREY


SOFT = {GREEN: ("#d1fae5", "#065f46"), RED: ("#fee2e2", "#991b1b"), ORANGE: ("#ffedd5", "#9a3412")}


def table_html(title, rows):
    """A card like the synthetic-future summary: label left, bold value right.

    rows: (label, value, colour[, style]). colour GREY = plain; GREEN / RED / ORANGE = a soft tint;
    style "solid" fills the whole line with the colour, "big" enlarges the value.
    """
    base = "padding:2px 7px;border-bottom:1px solid #e5e9f0;line-height:1.2;vertical-align:middle;"
    body = ""
    for row in rows:
        label, value, colour = row[:3]
        style = row[3] if len(row) > 3 else ""
        if style == "solid":
            label_css = f"{base}background:{colour};color:#fff;font-weight:600;font-size:10px;text-align:left;"
            value_css = f"{base}background:{colour};color:#fff;font-weight:700;font-size:11px;text-align:right;"
        else:
            background, ink = SOFT.get(colour, ("#ffffff", "#0f172a"))
            label_css = (f"{base}background:{background if colour in SOFT else '#f8fafc'};color:#475569;"
                         "font-size:10px;text-align:left;")
            value_css = (f"{base}background:{background};color:{ink};font-weight:700;text-align:right;"
                         f"font-size:{13 if style == 'big' else 11}px;font-variant-numeric:tabular-nums;")
        body += f'<tr><td style="{label_css}">{label}</td><td style="{value_css}">{value}</td></tr>'
    return (
        '<div style="border:1px solid #d5dce8;border-radius:6px;overflow:hidden;margin:0 0 8px 0;'
        'font-family:Arial,sans-serif">'
        f'<div style="background:{BLUE};color:#fff;padding:3px 7px;font-size:11px;font-weight:700;'
        f'text-align:center">{title}</div>'
        '<table style="width:100%;border-collapse:collapse;table-layout:fixed;margin:0">'
        f'<colgroup><col style="width:46%"><col style="width:54%"></colgroup>{body}</table></div>'
    )


def build_tables(o, h, l, c, avg=AVG_RANGE):
    d = calculate(o, h, l, c, avg)
    move_text, move_color = direction(d["move"])

    ohlc = [
        ("Open", f"{o:,.2f}", GREY),
        ("High", f"{h:,.2f} (+{d['up_from_open']:,.2f} from open)", GREEN),
        ("Low", f"{l:,.2f} ({0 - d['down_from_open']:+,.2f} from open)", RED),
        ("Current", f"{c:,.2f}", ORANGE, "big"),
        ("Current vs Open", move_text, move_color, "solid" if move_color != GREY else ""),
        ("Current from High", f"{d['from_high']:,.2f}", GREY),
        ("Current from Low", f"+{d['from_low']:,.2f}", GREY),
    ]

    if d["position"] is None:
        position = "No range yet"
    else:
        p = d["position"]
        zone = "Near LOW" if p <= 25 else "Near HIGH" if p >= 75 else "Middle"
        position = f"{p:.0f}% · {zone}"

    balance = (
        ("Above average by", f"{d['extra']:,.2f} points", ORANGE)
        if d["extra"] > 0
        else ("Left to reach average", f"{d['left']:,.2f} points", GREY)
    )
    movement = [
        ("Day range (High − Low)", f"{d['range']:,.2f} points", GREY),
        ("Average used", f"{d['used_pct']:.0f}% of {avg}",
         ORANGE if d["used_pct"] >= 100 else GREY),
        balance,
        ("Position (Low 0% → High 100%)", position, GREY),
        (f"Day Low + {avg}", f"{d['avg_upper']:,.2f}", GREY),
        (f"Day High − {avg}", f"{d['avg_lower']:,.2f}", GREY),
    ]
    return (table_html("NIFTY | Day OHLC", ohlc)
            + table_html(f"NIFTY | Movement vs {avg} points", movement))
