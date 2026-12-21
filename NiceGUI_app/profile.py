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
    values, ce_prices, pe_prices = {}, {}, {}
    for row in chain or []:
        ce, pe = (row.get("ce") or {}).get("ltp"), (row.get("pe") or {}).get("ltp")
        if ce is not None and pe is not None:
            values[float(row["strike"])] = round(float(ce) - float(pe), 2)
            ce_prices[float(row["strike"])], pe_prices[float(row["strike"])] = float(ce), float(pe)
    if not values:
        return None
    return {"time": clock, "spot": spot, "synthetic": synthetic, "values": values, "ce_price": ce_prices, "pe_price": pe_prices}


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
    cell = "padding:0 5px;text-align:right;color:#fff;font-size:11px;line-height:14px;white-space:nowrap;"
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
        return (f'<td colspan="{span}" style="padding:1px 4px;color:#fff;font-size:10px;font-weight:700;text-align:center;'
                f'background:{color}">{text}</td>')

    titles = (("CE Chg 1m", "#2e7d32"), ("CE Intr", "#2e7d32"), ("Strike", "#546e7a"), ("PE Intr", "#c62828"), ("PE Chg 1m", "#c62828"))
    rows = ["<tr>" + "".join(head(t, c) for t, c in titles) + "</tr>"]
    for strike in strikes:
        net = last["values"][strike]
        ce_now, pe_now = max(net, 0.0), max(-net, 0.0)
        before = (old or {}).get("values", {}).get(strike)
        ce_before = max(before, 0.0) if before is not None else None
        pe_before = max(-before, 0.0) if before is not None else None
        if strike == atm:
            mark = lambda text: f'<td style="{cell}background:#f0a868;color:#111">{text}</td>'
            ce_cells = (mark(f"{ce_now - ce_before:+,.2f}" if ce_before is not None else ""), mark(f"{ce_now:,.2f}" if ce_now else "-"))
            pe_cells = (mark(f"{pe_now:,.2f}" if pe_now else "-"), mark(f"{pe_now - pe_before:+,.2f}" if pe_before is not None else ""))
            mid = f'<td style="{cell}background:#f0a868;color:#111;font-weight:700;text-align:center">{strike:,.0f}</td>'
            rows.append("<tr>" + "".join(ce_cells) + mid + "".join(pe_cells) + "</tr>")
            continue
        ce_high = highs["ce"].get(strike, 0.0)
        pe_high = highs["pe"].get(strike, 0.0)
        rows.append("<tr>"
                    + (change(ce_now, ce_before) if ce_now else box("", dim))
                    + intrinsic(ce_now, "ce")
                    + f'<td style="{cell}background:#78909c;font-weight:700;text-align:center">{strike:,.0f}</td>'
                    + intrinsic(pe_now, "pe")
                    + (change(pe_now, pe_before) if pe_now else box("", dim))
                    + "</tr>")
    return ('<table style="border-collapse:collapse;width:100%;max-width:330px;table-layout:fixed;border:1px solid #fff">' + "".join(rows) + "</table>")


# ---------------- the race: deep in-the-money intrinsic (CE vs PE) and deep out-of-the-money price (CE vs PE) ----------------
RACE_OFFSET = 500        # "deep" in the money: this many points inside ATM
OTM_OFFSET = 200         # out of the money: this many points outside ATM (500 points out is a Rs 2-4 option that hardly moves)
RACE_LOOKBACK = 300      # seconds: how far back the race is measured
RACE_MIN_LEAD = 4.0      # points: below this lead nobody is winning, no signal (in the money)
OTM_MIN_LEAD = 1.0       # out of the money prices are small, so a smaller lead already counts


def _seconds(sample):
    h, m, s = (int(x) for x in sample["time"].split(":"))
    return h * 3600 + m * 60 + s


def _legs(sample, k_ce, k_pe, otm):
    """(CE value, PE value) of one sample: in the money = intrinsic (synthetic future minus strike, from CE - PE), out of the money
    = the option price itself. None when the strike is missing."""
    if otm:
        ce, pe = (sample.get("ce_price") or {}).get(k_ce), (sample.get("pe_price") or {}).get(k_pe)
        return (ce, pe) if ce is not None and pe is not None else None
    values = sample["values"]
    if k_ce not in values or k_pe not in values:
        return None
    return max(values[k_ce], 0.0), max(-values[k_pe], 0.0)


def race(samples, offset=None, lookback=RACE_LOOKBACK, min_lead=None, otm=False):
    """Who is winning, CE or PE? In the money (default): the CE strike ATM - offset and the PE strike ATM + offset, intrinsic value
    now against `lookback` seconds ago. Out of the money (otm=True): the CE strike ATM + offset and the PE strike ATM - offset, the
    option price now against `lookback` seconds ago. gain = now - then; lead = CE gain - PE gain.
    Returns None without data; 'verdict' is 'CE', 'PE' or '' (level: no signal)."""
    if min_lead is None:
        min_lead = OTM_MIN_LEAD if otm else RACE_MIN_LEAD
    if offset is None:
        offset = OTM_OFFSET if otm else RACE_OFFSET
    items = list(samples)
    if not items:
        return None
    last = items[-1]
    # out of the money: the strikes follow the SYNTHETIC FUTURE (they step up and down with it); in the money: the spot
    centre = (last.get("synthetic") if otm else None) or last.get("spot")
    atm = min(last["values"], key=lambda k: abs(k - (centre or k)))
    k_ce, k_pe = (atm + offset, atm - offset) if otm else (atm - offset, atm + offset)
    now = _legs(last, k_ce, k_pe, otm)
    if now is None:
        return None
    now_ce, now_pe = now
    target = _seconds(last) - lookback
    ref, ref_legs = None, None
    for sample in items[:-1]:
        legs = _legs(sample, k_ce, k_pe, otm)
        if _seconds(sample) >= target and legs is not None:
            ref, ref_legs = sample, legs
            break
    covered = (_seconds(last) - _seconds(ref)) if ref else 0
    out = {"k_ce": k_ce, "k_pe": k_pe, "now_ce": now_ce, "now_pe": now_pe, "seconds": covered, "lookback": lookback,
           "min_lead": min_lead, "ref_ce": None, "ref_pe": None, "gain_ce": 0.0, "gain_pe": 0.0, "lead": 0.0, "verdict": "",
           "ready": covered >= 20, "otm": otm}
    if ref:
        out["ref_ce"], out["ref_pe"] = ref_legs
        out["gain_ce"], out["gain_pe"] = now_ce - out["ref_ce"], now_pe - out["ref_pe"]
        out["lead"] = out["gain_ce"] - out["gain_pe"]
        if out["ready"] and abs(out["lead"]) >= min_lead:
            out["verdict"] = "CE" if out["lead"] > 0 else "PE"
    return out


def race_html(r):
    """Two bars (deep CE, deep PE) with a tick where each stood `lookback` s ago, a tug-of-war gauge and the verdict."""
    if not r:
        return ""
    minutes = r["lookback"] / 60
    kind = "out-of-the-money price" if r.get("otm") else "in-the-money intrinsic"
    head = (f'<div style="font-size:12px;font-weight:700;color:#334155">Race · {"" if r.get("otm") else "deep "}{kind}: CE {r["k_ce"]:,.0f} vs PE '
            f'{r["k_pe"]:,.0f} · against {minutes:g} min ago</div>')
    if not r["ready"]:
        return (f'<div class="card" style="padding:8px 12px;flex:1 1 340px;min-width:0">{head}<div style="font-size:13px;color:#b45309;margin-top:4px">'
                f'collecting data: {r["seconds"]} of {r["lookback"]} s (a signal needs at least 20 s)</div></div>')
    values = [r["now_ce"], r["now_pe"], r["ref_ce"], r["ref_pe"]]
    low, high = min(values) - 8, max(values) + 8
    top, height = 16, 120

    def y(v):
        return top + (high - v) / (high - low) * height

    bars = ""
    for x, now, ref, color, name, gain in ((50, r["now_ce"], r["ref_ce"], "#16a34a", "CE", r["gain_ce"]),
                                           (190, r["now_pe"], r["ref_pe"], "#dc2626", "PE", r["gain_pe"])):
        arrow = "▲" if gain > 0.004 else "▼" if gain < -0.004 else "■"
        bars += (f'<rect x="{x}" y="{y(now):.1f}" width="46" height="{top + height - y(now):.1f}" rx="4" fill="{color}" opacity=".85"/>'
                 f'<line x1="{x - 6}" y1="{y(ref):.1f}" x2="{x + 52}" y2="{y(ref):.1f}" stroke="#0f172a" stroke-width="2" stroke-dasharray="4 3"/>'
                 f'<text x="{x + 23}" y="{top - 4}" text-anchor="middle" font-size="12" font-weight="800" fill="{color}">{name} {now:,.1f}</text>'
                 f'<text x="{x + 23}" y="{top + height + 16}" text-anchor="middle" font-size="12" font-weight="700" fill="{color}">'
                 f'{arrow} {gain:+,.1f}</text>')
    verdict = r["verdict"]
    pill, fill = ((f"BUY {verdict}", "#16a34a" if verdict == "CE" else "#dc2626") if verdict else ("NO SIGNAL", "#94a3b8"))
    reach = max(r["min_lead"] * 6, abs(r["lead"]))
    half = 120
    length = min(abs(r["lead"]) / reach, 1) * half
    gauge_x = 310 + half if r["lead"] >= 0 else 310 + half - length
    gauge_color = "#16a34a" if r["lead"] > 0 else "#dc2626"
    mid = 310 + half
    svg = (f'<svg viewBox="0 0 570 {top + height + 24}" style="width:100%;max-width:570px;display:block">{bars}'
           f'<text x="{mid}" y="{top + 8}" text-anchor="middle" font-size="11" fill="#64748b">who is winning (CE ← → PE)</text>'
           f'<rect x="310" y="{top + 16}" width="{half * 2}" height="16" rx="8" fill="#e2e8f0"/>'
           f'<rect x="{gauge_x if r["lead"] >= 0 else gauge_x:.1f}" y="{top + 16}" width="{length:.1f}" height="16" rx="8" fill="{gauge_color}"/>'
           f'<line x1="{mid}" y1="{top + 10}" x2="{mid}" y2="{top + 38}" stroke="#0f172a" stroke-width="2"/>'
           f'<text x="310" y="{top + 48}" font-size="11" fill="#dc2626">PE wins</text>'
           f'<text x="{mid * 2 - 310}" y="{top + 48}" text-anchor="end" font-size="11" fill="#16a34a">CE wins</text>'
           f'<rect x="{mid - 58}" y="{top + 62}" width="116" height="34" rx="8" fill="{fill}"/>'
           f'<text x="{mid}" y="{top + 85}" text-anchor="middle" font-size="18" font-weight="800" fill="#fff">{pill}</text>'
           f'<text x="{mid}" y="{top + 114}" text-anchor="middle" font-size="12" fill="#475569">lead {r["lead"]:+,.1f} pts '
           f'(signal at ±{r["min_lead"]:g})</text></svg>')
    return (f'<div class="card" style="padding:8px 12px;flex:1 1 340px;min-width:0">{head}{svg}'
            f'<div style="font-size:11px;color:#64748b">Bar = {"price" if r.get("otm") else "deep intrinsic"} now (zoomed scale) · dashed line = where it was {minutes:g} min ago · '
            f'covers {r["seconds"]} s · information only, no order is sent from this</div></div>')


def races_html(samples):
    """Both races side by side (they wrap under each other on a narrow screen): deep in the money, deep out of the money."""
    inside, outside = race_html(race(samples)), race_html(race(samples, otm=True))
    return f'<div style="display:flex;flex-wrap:wrap;gap:8px;width:100%">{inside}{outside}</div>' if inside or outside else ""
