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
