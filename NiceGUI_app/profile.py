"""Intrinsic value across strikes, over time (the 'where is the intrinsic, CE side or PE side' picture).

At every strike the dashboard's intrinsic value is CE premium - PE premium: positive = the CE side (green), negative = the
PE side (red). One sample = that number for each strike around the spot (+-500 points), taken every time the strike table
refreshes. build() turns the last minutes of samples into the data of a heat map: time left to right, strikes bottom (low)
to top (high), a colour per cell, and the path of the strike nearest to the synthetic future (where the colour flips)."""
from collections import deque

SAMPLES = 900          # the last 15 minutes of one-per-second samples are kept
COLUMNS = 240          # columns drawn (the newest ones)


def new_samples():
    return deque(maxlen=SAMPLES)


def make_sample(clock, spot, synthetic, chain):
    """chain = [{"strike", "ce": {"ltp"}, "pe": {"ltp"}}, ...] -> one sample, or None when no strike has both prices."""
    values = {}
    for row in chain or []:
        ce, pe = (row.get("ce") or {}).get("ltp"), (row.get("pe") or {}).get("ltp")
        if ce is not None and pe is not None:
            values[float(row["strike"])] = round(float(ce) - float(pe), 2)
    if not values:
        return None
    return {"time": clock, "spot": spot, "synthetic": synthetic, "values": values}


def build(samples, columns=COLUMNS):
    """Heat map data of the newest `columns` samples. Returns None when there is nothing to draw."""
    shown = list(samples)[-columns:]
    if not shown:
        return None
    strikes = sorted({k for s in shown for k in s["values"]})
    row_of = {k: i for i, k in enumerate(strikes)}
    cells, path, biggest = [], [], 1.0
    for x, sample in enumerate(shown):
        for strike, value in sample["values"].items():
            cells.append([x, row_of[strike], value])
            biggest = max(biggest, abs(value))
        synthetic = sample.get("synthetic")
        if synthetic is not None:
            nearest = min(strikes, key=lambda k: abs(k - synthetic))
            path.append([x, row_of[nearest]])
    return {"x": [s["time"] for s in shown], "y": [f"{k:,.0f}" for k in strikes], "cells": cells, "path": path,
            "limit": round(biggest, 2), "last": shown[-1]}


def side_line(last):
    """The one-line answer for the newest sample: which strikes lean CE, which lean PE, where it flips."""
    values = last["values"]
    ce = sorted(k for k, v in values.items() if v > 0)
    pe = sorted(k for k, v in values.items() if v < 0)
    parts = []
    if ce:
        parts.append(f'<b style="color:#16a34a">CE side</b> at strikes {ce[0]:,.0f} - {ce[-1]:,.0f}')
    if pe:
        parts.append(f'<b style="color:#dc2626">PE side</b> at strikes {pe[0]:,.0f} - {pe[-1]:,.0f}')
    flip = last.get("synthetic")
    tail = f' · flips near <b>{flip:,.2f}</b> (synthetic future)' if flip else ""
    spot = f' · spot {last["spot"]:,.2f}' if last.get("spot") else ""
    return " &nbsp;|&nbsp; ".join(parts) + tail + spot if parts else "no strike prices yet"


def chart_options(data):
    """ECharts options: green = CE side, red = PE side, dark line = the strike nearest the synthetic future (the flip)."""
    limit = data["limit"]
    return {
        "animation": False,
        "grid": {"left": 62, "right": 14, "top": 8, "bottom": 28},
        "tooltip": {"position": "top", "confine": True},
        "xAxis": {"type": "category", "data": data["x"], "axisLabel": {"interval": max(len(data["x"]) // 6, 1), "fontSize": 11},
                  "splitArea": {"show": False}},
        "yAxis": {"type": "category", "data": data["y"], "axisLabel": {"fontSize": 11}},
        "visualMap": {"show": False, "min": -limit, "max": limit, "dimension": 2,
                      "inRange": {"color": ["#dc2626", "#fca5a5", "#ffffff", "#86efac", "#16a34a"]}},
        "series": [
            {"type": "heatmap", "data": data["cells"], "progressive": 0, "emphasis": {"disabled": True}},
            {"type": "line", "data": data["path"], "showSymbol": False, "silent": True,
             "lineStyle": {"color": "#0f172a", "width": 2}, "z": 5},
        ],
    }


def new_highs():
    return {"day": "", "ce": {}, "pe": {}}


def update_highs(highs, day, sample):
    """The highest CE / PE intrinsic value each strike has had today (reset when the date changes)."""
    if highs["day"] != day:
        highs.update(day=day, ce={}, pe={})
    for strike, net in sample["values"].items():
        for side, value in (("ce", max(net, 0.0)), ("pe", max(-net, 0.0))):
            if value > highs[side].get(strike, 0.0):
                highs[side][strike] = value


def _before(samples, seconds):
    """The newest sample at least `seconds` older than the last one (the oldest if the history is shorter than 20 s)."""
    items = list(samples)
    if len(items) < 2:
        return None
    last = items[-1]
    def at(s):
        h, m, sec = (int(x) for x in s["time"].split(":"))
        return h * 3600 + m * 60 + sec
    for sample in reversed(items[:-1]):
        if at(last) - at(sample) >= seconds:
            return sample
    return items[0] if at(last) - at(items[0]) >= 20 else None


def table_html(samples, highs, seconds=60):
    """The strike table of the intrinsic value, like the option-chain table but for intrinsic: CE side on the left, PE side on the
    right, the strike in the middle (highest strike on top, the ATM row orange). A strike below the future has CE intrinsic, a
    strike above it has PE intrinsic. 'Chg' = change against `seconds` ago (green = grew, red = shrank)."""
    items = list(samples)
    if not items:
        return ""
    last, old = items[-1], _before(samples, seconds)
    strikes = sorted(last["values"], reverse=True)
    atm = min(strikes, key=lambda k: abs(k - (last.get("spot") or k)))
    cell = "padding:3px 8px;text-align:right;color:#fff;font-size:13px;white-space:nowrap;"
    grey, green, red, dim = "#546e7a", "#2e7d32", "#c62828", "#78909c"

    def box(text, color):
        return f'<td style="{cell}background:{color}">{text}</td>'

    def intrinsic(value, side):
        return box(f"{value:,.2f}", green if side == "ce" else red) if value > 0 else box("-", dim)

    def change(now, before):
        if before is None:
            return box("", dim)
        d = now - before
        return box(f"{d:+,.2f}", green if d > 0.004 else red if d < -0.004 else dim)

    def head(text, color, span=1):
        return (f'<td colspan="{span}" style="padding:4px 8px;color:#fff;font-size:13px;font-weight:700;text-align:center;'
                f'background:{color}">{text}</td>')

    titles = (("CE High", "#4b5563"), ("CE Chg 1 min", "#4b5563"), ("CE Intrinsic", "#4b5563"), ("Strike", "#546e7a"),
              ("PE Intrinsic", "#4b5563"), ("PE Chg 1 min", "#4b5563"), ("PE High", "#4b5563"))
    rows = ["<tr>" + head("CALL (CE intrinsic)", "#1a1a99", 3) + head("", "#546e7a") + head("PUT (PE intrinsic)", "#1a1a99", 3) + "</tr>",
            "<tr>" + "".join(head(t, c) for t, c in titles) + "</tr>"]
    for strike in strikes:
        net = last["values"][strike]
        ce_now, pe_now = max(net, 0.0), max(-net, 0.0)
        before = (old or {}).get("values", {}).get(strike)
        ce_before = max(before, 0.0) if before is not None else None
        pe_before = max(-before, 0.0) if before is not None else None
        if strike == atm:
            mark = lambda text: f'<td style="{cell}background:#f0a868;color:#111">{text}</td>'
            ce_cells = (mark(f'{highs["ce"].get(strike, 0):,.2f}'), mark(f"{ce_now - ce_before:+,.2f}" if ce_before is not None else ""), mark(f"{ce_now:,.2f}" if ce_now else "-"))
            pe_cells = (mark(f"{pe_now:,.2f}" if pe_now else "-"), mark(f"{pe_now - pe_before:+,.2f}" if pe_before is not None else ""), mark(f'{highs["pe"].get(strike, 0):,.2f}'))
            mid = f'<td style="{cell}background:#f0a868;color:#111;font-weight:700;text-align:center">{strike:,.0f}</td>'
            rows.append("<tr>" + "".join(ce_cells) + mid + "".join(pe_cells) + "</tr>")
            continue
        ce_high = highs["ce"].get(strike, 0.0)
        pe_high = highs["pe"].get(strike, 0.0)
        rows.append("<tr>"
                    + box(f"{ce_high:,.2f}" if ce_high else "-", grey)
                    + (change(ce_now, ce_before) if ce_now else box("", dim))
                    + intrinsic(ce_now, "ce")
                    + f'<td style="{cell}background:#78909c;font-weight:700;text-align:center">{strike:,.0f}</td>'
                    + intrinsic(pe_now, "pe")
                    + (change(pe_now, pe_before) if pe_now else box("", dim))
                    + box(f"{pe_high:,.2f}" if pe_high else "-", grey)
                    + "</tr>")
    return ('<table style="border-collapse:collapse;width:100%;table-layout:fixed;border:1px solid #fff">' + "".join(rows) + "</table>")
