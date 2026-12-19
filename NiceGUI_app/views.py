"""HTML blocks of the page. Same markup and colours as the Streamlit Live tab (see legacy.py)."""
from datetime import datetime
from html import escape

from NiceGUI_app import legacy


def nifty_block(all_rows, history, market, source, listed_total, now=None):
    """Top bar, the sector-grouped stock tables and the three side cards (what Streamlit's live_view('left') draws).
    Returns (html, top5, net_impact, history)."""
    rows = [r for r in all_rows if r["sym"] not in legacy.TABLE_ONLY]
    gainers = sum(1 for r in rows if r["pct"] > 0)
    losers = sum(1 for r in rows if r["pct"] < 0)
    unch = len(rows) - gainers - losers
    now = now or datetime.now()
    top5 = [r for r in rows if r["wt"] is not None][:5]
    history = [h for h in history + [{"Time": now, **{r["sym"]: r["imp"] for r in top5 if r["imp"] is not None}}]
               if (now - h["Time"]).total_seconds() <= 300][-300:]
    import pandas as pd
    chart_df = pd.DataFrame(history).set_index("Time")
    symbols = [r["sym"] for r in top5 if r["imp"] is not None]
    net = sum(r["imp"] or 0 for r in top5)
    is_open, status = market
    bias_tone = "green" if net > 0 else "red" if net < 0 else ""
    bar = ('<div class="topbar"><span class="title">📊 NIFTY 50</span>'
           + legacy.chip("Market", status, "green" if is_open else "amber")
           + legacy.chip("Data", source, "green" if source.startswith("Live") else "amber")
           + legacy.chip("Time", now.strftime("%H:%M:%S"))
           + legacy.chip("Stocks", f"{len(rows)}/{listed_total}")
           + legacy.chip("▲", gainers, "green") + legacy.chip("▼", losers, "red") + legacy.chip("●", unch)
           + legacy.chip("Top-5 impact", f"{net:+.3f} pp", bias_tone)
           + f'<span class="chip" title="{escape(legacy.NOTES_TEXT, quote=True)}">ℹ Notes</span></div>')
    t5_rows = []
    for i, r in enumerate(top5):
        cls = legacy.tone_class(r["pct"])
        color = {"up": "#059669", "dn": "#dc2626"}.get(cls, "#64748b")
        imp = f'{r["imp"]:+.3f}' if r["imp"] is not None else "-"
        t5_rows.append(f'<div class="t5"><span class="dot" style="background:{legacy.PALETTE[i % len(legacy.PALETTE)]}"></span>'
                       f'<span class="nm">{escape(r["sym"])}</span>'
                       f'<span class="v" style="color:{color}">{r["pct"]:+.2f}%&nbsp;&nbsp;{imp}</span></div>')
    total = max(len(rows), 1)
    breadth = (f'<div class="breadth"><div class="g" style="width:{gainers / total * 100:.1f}%"></div>'
               f'<div class="u" style="width:{unch / total * 100:.1f}%"></div>'
               f'<div class="r" style="width:{losers / total * 100:.1f}%"></div></div>'
               f'<div class="legend2"><span>▲ {gainers}</span><span>● {unch}</span><span>▼ {losers}</span></div>')
    chart = legacy.render_chart_svg(chart_df, symbols) if symbols else ""
    side = ('<div class="side">'
            f'<div class="card"><h4>TOP 5 BY WEIGHT · IMPACT, LAST 5 MIN (pp)</h4>{chart}</div>'
            f'<div class="card"><h4>TOP 5 NOW (Chg%  Imp)</h4>{"".join(t5_rows)}</div>'
            f'<div class="card"><h4>MARKET BREADTH</h4>{breadth}</div></div>')
    return bar + '<div class="wrap">' + legacy.render_tables_html(all_rows) + side + '</div>', top5, net, history


def nse_card(data, error):
    """The NSE equity derivatives card (same markup as Streamlit's render_derivatives_volume)."""
    if data is None:
        return f'<div class="card">{escape(error) if error else "Loading NSE volume data..."}</div>'
    totals, row_counts, timestamp, market_status = data
    call, put = totals["Call"], totals["Put"]
    difference = abs(call - put)
    leader = "CE" if call > put else "PE" if put > call else "Equal"
    biggest = max(call, put, 1)
    bars = ""
    for label, volume, color in (("CE", call, "#16a36a"), ("PE", put, "#e34b4b")):
        bars += ('<div style="display:grid;grid-template-columns:30px minmax(80px,1fr) 115px;align-items:center;'
                 f'gap:8px;margin:5px 0;font-size:11px"><b>{label}</b>'
                 '<div style="height:12px;background:#e2e8f0;border-radius:6px;overflow:hidden">'
                 f'<div style="width:{volume / biggest * 100:.2f}%;height:100%;background:{color};border-radius:6px"></div></div>'
                 f'<span style="text-align:right;font-variant-numeric:tabular-nums">{legacy.format_indian(volume)}</span></div>')
    status_text = market_status.get("marketStatusMessage", "") if isinstance(market_status, dict) else ""
    result = f"{leader} leads by {legacy.format_indian(difference)} contracts" if difference else "CE and PE volumes are equal"
    return ('<div class="card"><h4>NSE EQUITY DERIVATIVES · TOP 20 CONTRACTS</h4>' + bars +
            f'<div style="font-size:11px;color:#475569;margin-top:7px">{result} · {row_counts["Call"]} CE / {row_counts["Put"]} PE rows</div>'
            f'<div style="font-size:10px;color:#64748b;margin-top:3px">As of {escape(str(timestamp or "unknown"))} IST · '
            f'{escape(str(status_text))} · refreshes every {legacy.DERIVATIVES_REFRESH_SECONDS} seconds'
            + (f'<br><span style="color:#b45309">{escape(error)}</span>' if error else "") + '</div></div>')


def glance(rows, ranges, view, speeds=None, live=True, stale="", history=None):
    """The Live card for a narrow (split-screen) window: every number of the full card (six tiles, one CALL | PUT table
    per monitored strike with premium / intrinsic / extrinsic / IV / future / today's MIN, MAX, median, status, how it is
    calculated, and the intrinsic range table of every strike), stacked so nothing is cut off or has to be zoomed."""
    import html as _html
    from html import escape as esc
    r = rows[0]
    shown = view._calc_rows([
        {"time": ("ATM " if x["mode"] == "ATM" else "Fixed ") + x["recorded_at"][11:], "strike": x["strike"],
         "ce": x["ce"], "pe": x["pe"], "spot": x["spot"]} for x in rows], expiry=r["expiry"])
    g, rd, bl, pu = view.GREEN, view.RED, view.BLUE, view.PURPLE
    leader = "CE" if r["atm_ce"] > r["atm_pe"] else "PE" if r["atm_pe"] > r["atm_ce"] else "Equal"
    lead = abs(r["atm_ce"] - r["atm_pe"])
    ce_iv, pe_iv = view._iv.strike_ivs(r["atm"], r["atm_ce"], r["atm_pe"], r["expiry"], spot=r["spot"])
    atm_iv = (ce_iv + pe_iv) / 2 if ce_iv and pe_iv else ce_iv or pe_iv
    tiles = "".join([
        view._cell("NIFTY spot", view._num(r["spot"])),
        view._cell("ATM strike", f'{r["atm"]:,}', f'CE {view._num(r["atm_ce"])} · PE {view._num(r["atm_pe"])}'),
        view._cell("Synthetic future (ATM)", view._num(r["synthetic"]),
                   f'{r["atm"]:,} {"+" if leader != "PE" else "−"} {view._num(lead)} ({leader} leads)', view.ORANGE),
        view._cell("Synthetic − spot", view._signed(r["basis"]), "premium over spot" if r["basis"] >= 0 else "discount to spot",
                   view._tone(r["basis"])),
        view._cell("Total extrinsic (ATM)", view._num(r["total_extrinsic"]), f'straddle {view._num(r["straddle"])}', pu),
        view._cell("ATM implied volatility", f'{view._num(atm_iv)}%' if atm_iv else "-",
                   f'CE {view._num(ce_iv)}% · PE {view._num(pe_iv)}%', "#0e7490"),
    ])
    day = datetime_date(r["recorded_at"])
    day_ranges = ranges or {}

    def chip(text, look):
        return (f'<span style="display:inline-block;border-radius:4px;padding:0 6px;font-size:11px;font-weight:700;{look}">'
                f'{esc(text)}</span>')

    td = "padding:2px 6px;border:1px solid #e3e8f0;font-size:12px;text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;"
    th = "padding:2px 6px;border:1px solid #d5dce8;font-size:11px;"
    blue = lambda v: f'<b style="color:{bl}">{v:,.2f}</b>' if v else "-"

    def line(label, ce, pe):
        return (f'<tr><td style="{td}text-align:left;color:#475569;font-size:10px">{label}</td>'
                f'<td style="{td}background:#f0fdf4">{ce}</td><td style="{td}background:#fef2f2">{pe}</td></tr>')

    def table(calc):
        entry = day_ranges.get(float(calc["strike"])) or {}
        now = {"ce": calc["ce_intrinsic"], "pe": calc["pe_intrinsic"]}

        def when(leg, key):
            point = entry.get(leg)
            if not point:
                return "-"
            value, at = point[key]
            return f'<b>{value:,.2f}</b> <span style="font-size:10px;color:#64748b">{esc(at)}</span>'

        def median(leg):
            result = view.median_status(entry.get(leg), now[leg])
            if not result:
                return "-"
            middle, text = result
            look = {"above median": "background:#bbf7d0;color:#166534", "below median": "background:#fde68a;color:#92400e"}.get(
                text, "background:#e2e8f0;color:#334155")
            return f"<b>{middle:,.2f}</b> " + (chip(text, look) if text else "")

        def status(leg):
            if not now[leg]:
                return "-"
            text = view.range_status(entry.get(leg), now[leg])
            look = {"near maximum": "background:#0b6b3a;color:#fff", "above min": "background:#bbf7d0;color:#166534",
                    "near min": "background:#dc2626;color:#fff", "at minimum": "background:#dc2626;color:#fff"}.get(text, "color:#64748b")
            return chip(text, look)

        iv = lambda v: f'<b style="color:{pu}">{view._dash(v)}</b>'
        future = f'<b style="color:{g}">{calc["future"]:,.2f}</b>'
        body = "".join([
            line("FUTURE", future if calc["ce_state"] != "OTM" else "-", future if calc["pe_state"] != "OTM" else "-"),
            line("Premium", f'<b>{calc["ce"]:,.2f}</b>', f'<b>{calc["pe"]:,.2f}</b>'),
            line("Intrinsic", blue(calc["ce_intrinsic"]), blue(calc["pe_intrinsic"])),
            line("Extrinsic", f'{calc["ce_extrinsic"]:,.2f}', f'{calc["pe_extrinsic"]:,.2f}'),
            line("IV %", iv(calc.get("ce_iv")), iv(calc.get("pe_iv"))),
            line("Today MIN", when("ce", "min"), when("pe", "min")),
            line("Today MAX", when("ce", "max"), when("pe", "max")),
            line("Median", median("ce"), median("pe")),
            line("Now", status("ce"), status("pe")),
        ])
        return (f'<table style="border-collapse:collapse;width:100%;margin:6px 0 0;font-family:sans-serif"><thead><tr>'
                f'<th style="{th}background:#fff;font-size:10px;color:#64748b">{esc(calc["time"])} · Strike {calc["strike"]:,.0f}</th>'
                f'<th style="{th}background:#f0fdf4;color:{g}">CALL {calc["ce_state"]}</th>'
                f'<th style="{th}background:#fef2f2;color:{rd}">PUT {calc["pe_state"]}</th></tr></thead><tbody>{body}</tbody></table>'
                f'<div style="font-size:10px;color:#64748b;margin:1px 0 0">{esc(calc["how"])}</div>')

    range_table = range_strip(shown[0], day_ranges.get(float(r["strike"])), speeds or {}, view, live, stale, history, ranges)
    return ('<div style="background:#fff;border:1px solid #dde5f0;border-radius:8px;padding:6px 8px">'
            f'<div style="display:flex;gap:6px 16px;flex-wrap:wrap">{tiles}</div>'
            + "".join(table(c) for c in shown)
            + f'<div style="overflow-x:auto;max-width:100%">{range_table}</div>'
            + '<div style="font-size:10px;color:#64748b;margin-top:6px">ATM always follows the spot. Intrinsic = CE − PE on the ITM '
              'leg (the leg with the higher premium); extrinsic = premium − intrinsic. '
              f'Expiry {esc(r["expiry"])} · saved every {view.SLOT_MINUTES} min between 09:15 and 15:30.</div></div>')


def datetime_date(recorded_at):
    return str(recorded_at)[:10]


MIN_RANGE_POINTS = 5.0     # a day's range narrower than this says "range too small" instead of a score
SPEED_MIN_SECONDS = 20     # speed needs at least this much history


def score_of(now, point):
    """0-100 position of an intrinsic value in a strike's range (0 low, 50 median, 100 high; the live value counts as part of
    the range). None when there is no intrinsic value or the range is still too small."""
    if not now:
        return None
    low = min([point["min"][0]] if point else [now])
    high = max([point["max"][0]] if point else [now])
    low, high = min(low, now), max(high, now)
    width = high - low
    return None if width < MIN_RANGE_POINTS else (now - low) / width * 100


HISTORY_SHOWN = 5   # finished strikes kept on screen per leg


def _stint_row(title, sub, at_in, at_out, live=False, labels=None):
    """One stay at a strike: a bar scaled to that stay's own low..high, a ring where the value entered the strike and a circle
    where it left (for the strike now: the live value), joined by a dashed line. labels = (low, median, high) shown under the bar."""
    track = "position:relative;height:14px;border-radius:7px;background:linear-gradient(90deg,#fecaca 0 50%,#bbf7d0 50% 100%)"
    mid = '<div style="position:absolute;left:50%;top:-3px;bottom:-3px;width:2px;background:#64748b"></div>'
    line = ""
    if at_in is not None and at_out is not None:
        line = (f'<div style="position:absolute;top:6px;left:{min(at_in, at_out):.1f}%;width:{abs(at_out - at_in):.1f}%;'
                'border-top:2px dashed #475569"></div>')
    ring = (f'<div style="position:absolute;top:-2px;left:{at_in:.1f}%;width:18px;height:18px;margin-left:-9px;box-sizing:border-box;'
            'border-radius:50%;border:2px solid #334155;background:#fff;font-size:9px;font-weight:700;display:flex;align-items:center;'
            f'justify-content:center">in</div>') if at_in is not None else ""
    if at_out is None:
        end = '<div style="position:absolute;right:6px;top:-2px;font-size:11px;color:#94a3b8">–</div>'
    else:
        tone = "#dc2626" if live and at_out < 35 else "#d97706" if live and at_out < 65 else "#16a34a" if live else "#64748b"
        size = 22 if live else 20
        end = (f'<div style="position:absolute;top:{-4 if live else -3}px;left:{at_out:.1f}%;width:{size}px;height:{size}px;margin-left:-{size // 2}px;'
               f'border-radius:50%;background:{tone};color:#fff;font-size:10px;font-weight:700;display:flex;align-items:center;'
               f'justify-content:center">{at_out:.0f}</div>')
    caption = ""
    if labels:
        low, median, high = labels
        caption = ('<div style="position:relative;height:13px;margin-top:3px;font-size:10px;color:#64748b;white-space:nowrap">'
                   f'<span style="position:absolute;left:0">low {low:,.2f}</span>'
                   f'<span style="position:absolute;left:50%;transform:translateX(-50%)">median {median:,.2f}</span>'
                   f'<span style="position:absolute;right:0">high {high:,.2f}</span></div>')
    return ('<div style="display:grid;grid-template-columns:130px 1fr;gap:10px;align-items:start;padding:3px 0">'
            f'<div><div style="font-weight:700;font-size:12px">{title}</div><div style="font-size:10px;color:#64748b">{sub}</div></div>'
            f'<div style="padding:4px 12px 0 12px"><div style="{track}">{mid}{line}{ring}{end}</div>{caption}</div></div>')


def _link(x_from, x_to, label=""):
    """The jump between two strikes as a right-angle connector: up from where the older strike was LEFT (bottom, x_to) across to where
    the newer strike was ENTERED (top, x_from), with an arrow into the new strike and the two values written on the line."""
    if x_from is None or x_to is None:
        return '<div style="height:16px"></div>'
    line = "#0ea5e9"
    left, right = min(x_from, x_to), max(x_from, x_to)
    mid = (x_from + x_to) / 2
    parts = [f'<div style="position:absolute;left:{x_to:.1f}%;top:15px;bottom:0;border-left:2px solid {line}"></div>',      # up from the old strike
             f'<div style="position:absolute;left:{left:.1f}%;width:{right - left:.1f}%;top:14px;border-top:2px solid {line}"></div>',
             f'<div style="position:absolute;left:{x_from:.1f}%;top:0;height:16px;border-left:2px solid {line}"></div>',    # into the new one
             f'<div style="position:absolute;left:{x_from:.1f}%;top:-3px;margin-left:-5px;color:{line};font-size:11px;line-height:11px">▲</div>']
    if label:
        parts.append(f'<div style="position:absolute;left:{mid:.1f}%;top:-1px;transform:translateX(-50%);padding:0 6px;background:#f8fafc;'
                     f'color:#0369a1;font-size:11px;font-weight:700;white-space:nowrap;border-radius:8px">{label}</div>')
    return ('<div style="display:grid;grid-template-columns:130px 1fr;gap:10px"><div></div>'
            f'<div style="padding:0 12px"><div style="position:relative;height:30px">{"".join(parts)}</div></div></div>')


def _period(stay, leg, now_value=None):
    """(low, high) of one stay at a strike for one leg, or None when the leg had no intrinsic value in it."""
    low, high = stay.get(f"{leg}_min"), stay.get(f"{leg}_max")
    values = [v for v in (low, high, now_value) if v]
    return (min(values), max(values)) if values else None


def _where(value, period):
    """0-100 place of a value inside a stay's own low..high (50 when the stay never moved)."""
    if not value or period is None:
        return None
    low, high = period
    return 50.0 if high - low <= 0 else (value - low) / (high - low) * 100


def history_html(leg, current, stints, ranges=None):
    """Every stay at a strike, newest first, linked one to the next. Each bar is scaled to its OWN low..high (labelled low / median /
    high), the ring is where the value entered the strike, the dark circle where it left, and a blue line joins the point where the
    ATM left one strike to the point where it entered the next."""
    if not stints:
        return ""
    now_value = current.get(f"{leg}_now")
    top_period = _period(current, leg, now_value)
    if top_period is None and not any(_period(x, leg) for x in list(stints)[:HISTORY_SHOWN]):
        return ""
    def labels(period):
        return None if period is None else (period[0], (period[0] + period[1]) / 2, period[1])
    top_in = _where(current.get(f"{leg}_in"), top_period)
    out = ['<div style="margin:6px 0 2px;padding:4px 6px;background:#f8fafc;border-radius:6px">']
    out.append(_stint_row(f'{current["strike"]:,.0f} · now', f'since {current["t_in"]}', top_in,
                          _where(now_value, top_period), live=True, labels=labels(top_period)))
    above_in, above_value = top_in, current.get(f"{leg}_in")
    for stint in list(stints)[:HISTORY_SHOWN]:
        period = _period(stint, leg)
        s_in, s_out = _where(stint.get(f"{leg}_in"), period), _where(stint.get(f"{leg}_out"), period)
        jump = ""
        if above_value and stint.get(f"{leg}_out"):
            jump = f'left {stint[f"{leg}_out"]:,.1f} → in {above_value:,.1f} ({above_value - stint[f"{leg}_out"]:+,.1f})'
        out.append(_link(above_in, s_out, jump))
        arrow = "▲" if stint["to"] > stint["strike"] else "▼"
        values = False
        if stint.get(f"{leg}_in") and stint.get(f"{leg}_out"):
            values = True
        out.append(_stint_row(f'{stint["strike"]:,.0f} {arrow} left', f'{stint["t_in"]} → {stint["t_out"]}' + (f'<br>in {stint[f"{leg}_in"]:,.1f} · left {stint[f"{leg}_out"]:,.1f}' if values else ''), s_in, s_out,
                              labels=labels(period)))
        above_in, above_value = s_in, stint.get(f"{leg}_in")
    out.append("</div>")
    return "".join(out)


def _history_box(leg, html):
    """The earlier strikes of one leg, closed until clicked (the open/closed choice survives the live refresh)."""
    if not html:
        return ""
    return (f'<details data-keep="intr-{leg}" style="margin:2px 0 4px 44px"><summary style="cursor:pointer;font-size:12px;font-weight:600;'
            f'color:#0369a1">{leg.upper()} earlier strikes - click to open</summary>{html}</details>')


def _legs_html(calc, entry, view, hist=None):
    """The CE and PE bar of one strike. ring = {"ce": score, "pe": score}: where each leg stood when the ATM left this strike."""
    out = []
    for leg, name, color in (("ce", "CE", view.GREEN), ("pe", "PE", view.RED)):
        now = calc[f"{leg}_intrinsic"]
        point = (entry or {}).get(leg)
        row = f'<div style="display:grid;grid-template-columns:34px 1fr;gap:2px 10px;align-items:center;padding:5px 0;border-top:1px solid #eef2f7">' \
              f'<div style="font-weight:700;font-size:13px;color:{color}">{name}</div>'
        if not now:
            if hist:   # the table above already says "out of the money": no second line for it
                out.append(_history_box(leg, hist.get(leg, "")))
            continue
        low = min([point["min"][0]] if point else [now])
        high = max([point["max"][0]] if point else [now])
        low, high = min(low, now), max(high, now)
        width = high - low
        if width < MIN_RANGE_POINTS:
            if hist:   # the table above already says the range is still building
                out.append(_history_box(leg, hist.get(leg, "")))
            continue
        score = (now - low) / width * 100
        median = (low + high) / 2
        dot = "#dc2626" if score < 35 else "#d97706" if score < 65 else "#16a34a"
        if now < median:
            left = (median - now) / (median - low) * 100 if median > low else 0     # still to go to the median
        else:
            left = (high - now) / (high - median) * 100 if high > median else 0     # still to go to today's high
        ring_html = ""
        out.append(row +
                   '<div style="padding:26px 24px 0 12px"><div style="position:relative;height:14px;border-radius:7px;'   # side room: the bubble at 0% / 100% must not be cut off
                   'background:linear-gradient(90deg,#fecaca 0 50%,#bbf7d0 50% 100%)">'
                   '<div style="position:absolute;left:50%;top:-3px;bottom:-3px;width:2px;background:#64748b"></div>'
                   + ring_html +
                   f'<div style="position:absolute;top:-30px;left:{score:.1f}%;min-width:40px;height:22px;padding:0 5px;box-sizing:border-box;'
                   f'transform:translateX(-50%);border-radius:11px;background:#fff;border:2px solid {dot};color:{dot};font-size:12px;'
                   f'font-weight:700;display:flex;align-items:center;justify-content:center;box-shadow:0 1px 3px rgba(0,0,0,.25)">{left:.0f}%</div>'
                   f'<div style="position:absolute;top:-4px;left:{score:.1f}%;width:22px;height:22px;margin-left:-11px;border-radius:50%;'
                   f'background:{dot};color:#fff;font-size:11px;font-weight:700;display:flex;align-items:center;justify-content:center;'
                   f'box-shadow:0 1px 3px rgba(0,0,0,.3)">{score:.0f}</div></div>'
                   f'<div style="display:flex;justify-content:space-between;font-size:10px;color:#64748b;margin-top:2px">'
                   f'<span>low {low:,.2f}</span><span>median {median:,.2f}</span><span>high {high:,.2f}</span></div></div></div>')
        if hist:
            out.append(_history_box(leg, hist.get(leg, "")))
    return "".join(out)


def _verdict(score):
    return ("near today's LOW", "#dc2626") if score < 20 else ("below median", "#dc2626") if score < 45 else \
           ("around median", "#d97706") if score <= 55 else ("above median", "#16a34a") if score <= 80 else ("near today's HIGH", "#16a34a")


def leaning_line(calc, entry):
    """The one-line answer: which leg has intrinsic value right now and where it stands in today's range."""
    ce, pe = calc["ce_intrinsic"], calc["pe_intrinsic"]
    if not ce and not pe:
        return '<div style="font-size:15px;font-weight:700;margin:4px 0;color:#64748b">Neither leg has intrinsic value now - no side is leading</div>'
    leg, name, color, value = ("ce", "CE", "#16a34a", ce) if ce >= pe else ("pe", "PE", "#dc2626", pe)
    point = (entry or {}).get(leg)
    low = min(([point["min"][0]] if point else [value]) + [value])
    high = max(([point["max"][0]] if point else [value]) + [value])
    where = ' · <span style="color:#b45309">no score yet (range still small)</span>'
    if high - low >= MIN_RANGE_POINTS:
        score = (value - low) / (high - low) * 100
        text, tone = _verdict(score)
        where = f' · <span style="color:{tone}">{score:.0f}/100 · {text}</span>'
    return (f'<div style="font-size:15px;font-weight:800;margin:4px 0"><span style="color:{color}">{name} leads</span>'
            f'<span style="font-weight:600;color:#334155"> · intrinsic {value:,.2f}{where}</span></div>')


def summary_table(calc, entry):
    """One compact table: where each leg stands in today's range, so the decision needs no reading of bars."""
    rows = []
    for leg, name, color in (("ce", "CE", "#16a34a"), ("pe", "PE", "#dc2626")):
        now = calc[f"{leg}_intrinsic"]
        point = (entry or {}).get(leg)
        if not now:
            rows.append(f'<tr><td style="color:{color};font-weight:700">{name}</td><td colspan="5" style="color:#94a3b8">out of the money - no intrinsic</td></tr>')
            continue
        low = min(([point["min"][0]] if point else [now]) + [now])
        high = max(([point["max"][0]] if point else [now]) + [now])
        if high - low < MIN_RANGE_POINTS:
            rows.append(f'<tr><td style="color:{color};font-weight:700">{name}</td><td>{now:,.2f}</td><td colspan="4" style="color:#b45309">waiting: range so far only {high - low:.1f} of {MIN_RANGE_POINTS:.0f} pts needed for a score</td></tr>')
            continue
        median, score = (low + high) / 2, (now - low) / (high - low) * 100
        text, tone = _verdict(score)
        rows.append(f'<tr><td style="color:{color};font-weight:700">{name}</td><td style="font-weight:700">{now:,.2f}</td><td>{low:,.2f}</td>'
                    f'<td>{median:,.2f}</td><td>{high:,.2f}</td><td><b style="color:{tone}">{score:.0f}</b> · <span style="color:{tone}">{text}</span></td></tr>')
    head = "".join(f'<th style="font-weight:600;color:#64748b">{h}</th>'
                   for h in ("", "Now", "Low", "Median", "High", "Score (0 low - 100 high)"))
    return ('<style>.intr td,.intr th{padding:2px 18px 2px 0;text-align:left}</style>'
            f'<table class="intr" style="border-collapse:collapse;font-size:12px;margin:4px 0 2px"><tr>{head}</tr>'
            + "".join(rows) + '</table>')


def _signal_badge(way, cx):
    """The little pop-up above the bar: green BUY when the intrinsic value is going up, red NO BUY when it is coming down."""
    if not way:    # no move in the last 5 minutes (market closed, or the app only just started): say so, in grey
        return (f'<g><rect x="{cx - 26}" y="3" width="52" height="22" rx="6" fill="#94a3b8"/>'
                f'<polygon points="{cx - 6},25 {cx + 6},25 {cx},32" fill="#94a3b8"/>'
                f'<text x="{cx}" y="18" text-anchor="middle" font-size="12" font-weight="800" fill="#fff">WAIT</text></g>')
    buy = way == "up"
    text, fill = ("BUY ▲", "#16a34a") if buy else ("NO BUY ▼", "#dc2626")
    w = 58 if buy else 74
    return (f'<g><rect x="{cx - w / 2}" y="3" width="{w}" height="22" rx="6" fill="{fill}"/>'
            f'<polygon points="{cx - 6},25 {cx + 6},25 {cx},32" fill="{fill}"/>'
            f'<text x="{cx}" y="18" text-anchor="middle" font-size="12" font-weight="800" fill="#fff">{text}</text></g>')


def direction(values):
    """'up', 'down' or '' : which way the value last moved - even by a penny. Flat now = the direction of the last real move."""
    if not values:
        return ""
    now = round(values[-1], 2)
    for earlier in reversed(values[:-1]):
        if round(earlier, 2) != now:
            return "up" if now > round(earlier, 2) else "down"
    return ""


def _leg_chart(leg, calc, entry, series):
    """One leg as a vertical bar (today's low at the bottom, high at the top, a line at the median, a dot where the intrinsic value
    is now) with the last minutes drawn beside it on the SAME scale: the line ends at the dot, so you see where it came from."""
    name, color = ("CE", "#16a34a") if leg == "ce" else ("PE", "#dc2626")
    now = calc[f"{leg}_intrinsic"]
    head = f'<div style="font-weight:800;font-size:15px;color:{color}">{name}'
    if not now:
        return (f'<div style="flex:1;min-width:300px">{head}</div><div style="height:44px;display:flex;align-items:center;color:#94a3b8;'
                f'font-size:13px">out of the money - no intrinsic value</div></div>')
    point = (entry or {}).get(leg)
    low = min(([point["min"][0]] if point else [now]) + [now])
    high = max(([point["max"][0]] if point else [now]) + [now])
    if high - low < MIN_RANGE_POINTS:
        return (f'<div style="flex:1;min-width:300px">{head} <span style="color:#0f172a">{now:,.2f}</span></div>'
                f'<div style="height:44px;display:flex;align-items:center;color:#b45309;font-size:13px">waiting: range so far only '
                f'{high - low:.1f} of {MIN_RANGE_POINTS:.0f} pts needed for a score</div></div>')
    median, score = (low + high) / 2, (now - low) / (high - low) * 100
    text, tone = _verdict(score)
    index = 2 if leg == "ce" else 3
    values = [row[index] for row in (series or [])]
    top, height, bar_x, bar_w, line_x, width = 40, 150, 74, 22, 120, 400
    way = direction(values)

    def y(value):
        return top + (high - min(max(value, low), high)) / (high - low) * height

    line = ""
    if len(values) >= 2:
        step = (width - 20 - line_x) / (len(values) - 1)
        points = " ".join(f"{line_x + i * step:.1f},{y(v):.1f}" for i, v in enumerate(values))
        line = (f'<polyline points="{points}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round"/>'
                f'<line x1="{bar_x + bar_w / 2 + 11}" y1="{y(now):.1f}" x2="{line_x + (len(values) - 1) * step:.1f}" y2="{y(now):.1f}" '
                f'stroke="{color}" stroke-width="1" stroke-dasharray="2 3" opacity=".6"/>'
                f'<circle cx="{line_x + (len(values) - 1) * step:.1f}" cy="{y(now):.1f}" r="3.5" fill="{color}"/>')
    mid = y(median)
    svg = (f'<svg viewBox="0 0 {width} {top * 2 + height}" style="width:100%;max-width:{width}px;display:block">'
           f'<defs><clipPath id="c{leg}"><rect x="{bar_x}" y="{top}" width="{bar_w}" height="{height}" rx="11"/></clipPath></defs>'
           f'<g clip-path="url(#c{leg})"><rect x="{bar_x}" y="{top}" width="{bar_w}" height="{mid - top:.1f}" fill="#bbf7d0"/>'
           f'<rect x="{bar_x}" y="{mid:.1f}" width="{bar_w}" height="{top + height - mid:.1f}" fill="#fecaca"/>'
           f'<rect x="{bar_x}" y="{y(now):.1f}" width="{bar_w}" height="{top + height - y(now):.1f}" fill="{color}" opacity=".55"/></g>'
           f'<line x1="{bar_x - 6}" y1="{mid:.1f}" x2="{width - 10}" y2="{mid:.1f}" stroke="#94a3b8" stroke-width="1" stroke-dasharray="4 4"/>'
           f'<text x="{bar_x - 8}" y="{mid + 4:.1f}" text-anchor="end" font-size="11" fill="#64748b">median {median:,.2f}</text>'
           f'<text x="{bar_x - 8}" y="{top + 8}" text-anchor="end" font-size="11" fill="#64748b">high {high:,.2f}</text>'
           f'<text x="{bar_x - 8}" y="{top + height}" text-anchor="end" font-size="11" fill="#64748b">low {low:,.2f}</text>'
           + line + _signal_badge(way, bar_x + bar_w / 2) +
           f'<circle cx="{bar_x + bar_w / 2}" cy="{y(now):.1f}" r="11" fill="{tone}" stroke="#fff" stroke-width="2"/>'
           f'<text x="{bar_x + bar_w / 2}" y="{y(now) + 4:.1f}" text-anchor="middle" font-size="11" font-weight="700" fill="#fff">{score:.0f}</text>'
           '</svg>')
    moves = []
    for label, seconds in (("1 min", 60), ("5 min", 300)):
        if series and len(series) > 1 and series[-1][0] - series[0][0] >= min(seconds, 20):
            past = next((r for r in series if series[-1][0] - r[0] <= seconds), series[0])
            change = now - past[index]
            arrow, tint = ("▲", color) if change > 0.004 else ("▼", "#64748b") if change < -0.004 else ("■", "#94a3b8")
            moves.append(f'<span style="margin-right:14px"><span style="color:{tint}">{arrow}</span> <b>{change:+,.2f}</b> '
                         f'<span style="color:#64748b">in {label}</span></span>')
    return (f'<div style="flex:1;min-width:300px">{head} <span style="color:#0f172a;font-size:20px">{now:,.2f}</span>'
            f'</div>{svg}'
            f'<div style="font-size:12px;margin:0 0 4px 8px">{"".join(moves) or "movement shows after 20 s of data"}</div></div>')


TRAIL_MAX = 5      # bars shown at most (the newest strikes of the path)


def update_trail(trail, strike):
    """The strikes the ATM has walked through. Going UP adds the new strike; going back DOWN (or back to a strike already in the
    path) removes everything after it, so the bars of a strike left behind disappear. Returns the new list."""
    trail = list(trail)
    if strike in trail:
        return trail[:trail.index(strike) + 1]
    trail.append(strike)
    return trail


def _trail_card(item, current):
    """One small card for one strike of the path: its CE and PE bar (today's range at that strike) with the dot where it is now."""
    cells = ""
    for leg, name, color, x in (("ce", "CE", "#16a34a", 14), ("pe", "PE", "#dc2626", 62)):
        now = item[leg]
        point = (item.get("range") or {}).get(leg)
        low = min(([point["min"][0]] if point else [now]) + [now])
        high = max(([point["max"][0]] if point else [now]) + [now])
        cells += f'<text x="{x + 10}" y="12" text-anchor="middle" font-size="10" font-weight="700" fill="{color}">{name}</text>'
        if not now:
            cells += f'<text x="{x + 10}" y="70" text-anchor="middle" font-size="10" fill="#94a3b8">-</text>'
            continue
        if high - low < MIN_RANGE_POINTS:
            cells += f'<text x="{x + 10}" y="70" text-anchor="middle" font-size="10" fill="#b45309">{now:,.1f}</text>'
            continue
        top, height = 18, 100
        score = (now - low) / (high - low) * 100
        y = top + (100 - score) / 100 * height
        mid = top + height / 2
        _, tone = _verdict(score)
        cells += (f'<rect x="{x}" y="{top}" width="20" height="{height / 2}" rx="4" fill="#bbf7d0"/>'
                  f'<rect x="{x}" y="{mid}" width="20" height="{height / 2}" rx="4" fill="#fecaca"/>'
                  f'<circle cx="{x + 10}" cy="{y:.1f}" r="8" fill="{tone}" stroke="#fff" stroke-width="1.5"/>'
                  f'<text x="{x + 10}" y="{y + 3.5:.1f}" text-anchor="middle" font-size="9" font-weight="700" fill="#fff">{score:.0f}</text>'
                  f'<text x="{x + 10}" y="{top + height + 12}" text-anchor="middle" font-size="10" fill="#0f172a">{now:,.1f}</text>')
    border = "2px solid #0ea5e9" if current else "1px solid #e2e8f0"
    return (f'<div style="border:{border};border-radius:8px;padding:2px 4px;background:#fff;text-align:center">'
            f'<div style="font-size:11px;font-weight:700;color:#0f172a">{item["strike"]:,.0f}{" · now" if current else ""}</div>'
            f'<svg viewBox="0 0 96 144" style="width:84px;height:126px;display:block">{cells}</svg></div>')


def trail_panel(trail):
    """The path of strikes as small bars, oldest left, newest (current) right; at most TRAIL_MAX."""
    if not trail or len(trail) < 2:
        return ""
    shown = trail[-TRAIL_MAX:]
    cards = "".join(_trail_card(item, i == len(shown) - 1) for i, item in enumerate(shown))
    return ('<div style="font-size:11px;font-weight:700;color:#334155;margin:8px 0 2px">Strikes the price walked through '
            '<span style="font-weight:400;color:#64748b">(a new strike up adds a bar, a step back down removes it)</span></div>'
            f'<div style="display:flex;flex-wrap:wrap;gap:6px">{cards}</div>')


def movement_panel(calc, entry, series):
    """CE on the left, PE on the right: each a vertical bar with its last-minutes movement beside it."""
    return ('<div style="display:flex;flex-wrap:wrap;gap:6px 36px;margin:6px 0 2px">'
            + _leg_chart("ce", calc, entry, series) + _leg_chart("pe", calc, entry, series) + '</div>')


def range_strip(calc, entry, speeds, view, live=True, stale="", history=None, ranges=None, series=None, trail=None):
    """Where the CE / PE intrinsic value is inside today's range at the current strike, as a bar with a % bubble.
    Score 0 = today's low, 50 = the median (middle of low and high), 100 = today's high. The live value counts as part of the range.
    history = {"current": {...}, "stints": [...]}: under each leg, one frozen bar per strike the ATM has passed through, newest first,
    linked one to the next (see history_html)."""
    basis_note = f" · range of {stale}" if stale else ""
    if not live:
        return ('<div style="font-size:12px;color:#64748b;margin:8px 0">Intrinsic position (score, points to median, speed) '
                'is shown during market hours, 09:15 – 15:30.</div>')
    return (f'<div style="font-size:11px;font-weight:700;color:#14213d;margin:8px 0 2px">Intrinsic position today · strike '
            f'{calc["strike"]:,.0f}<span style="font-weight:400;color:#64748b">{basis_note}</span></div>'
            + leaning_line(calc, entry) + movement_panel(calc, entry, series) + trail_panel(trail))


RANGE_START = '<div style="font-size:11px;font-weight:700;color:#14213d;margin:8px 0 3px">Intrinsic range today'
RANGE_END = '<div style="font-size:10px;color:#64748b;margin-top:10px">ATM always follows'


def with_strip(card_html, strip):
    """The Streamlit card with its intrinsic range table replaced by the strip."""
    a, b = card_html.find(RANGE_START), card_html.find(RANGE_END)
    return card_html if a < 0 or b < a else card_html[:a] + strip + card_html[b:]
