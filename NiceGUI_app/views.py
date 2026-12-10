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


def glance(rows, ranges, view, speeds=None, live=True, stale=""):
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

    range_table = range_strip(shown[0], day_ranges.get(float(r["strike"])), speeds or {}, view, live, stale)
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


def range_strip(calc, entry, speeds, view, live=True, stale=""):
    """Where the CE / PE intrinsic value is inside today's range at the current strike, as a bar and one line.
    Score 0 = today's low, 50 = the median (middle of low and high), 100 = today's high. The live value counts as part of the range."""
    from html import escape as esc
    basis = f"the last recorded day ({stale})" if stale else "today"
    if not live:
        return ('<div style="font-size:12px;color:#64748b;margin:8px 0">Intrinsic position (score, points to median, speed) '
                'is shown during market hours, 09:15 – 15:30.</div>')
    out = [f'<div style="font-size:11px;font-weight:700;color:#14213d;margin:8px 0 2px">Intrinsic position today · strike '
           f'{calc["strike"]:,.0f}<span style="font-weight:400;color:#64748b"> · 0 = low · 50 = median (|) · 100 = high of {basis}</span></div>']
    for leg, name, color in (("ce", "CE", view.GREEN), ("pe", "PE", view.RED)):
        now = calc[f"{leg}_intrinsic"]
        point = (entry or {}).get(leg)
        row = f'<div style="display:grid;grid-template-columns:34px 1fr;gap:2px 10px;align-items:center;padding:5px 0;border-top:1px solid #eef2f7">' \
              f'<div style="font-weight:700;font-size:13px;color:{color}">{name}</div>'
        if not now:
            out.append(row + '<div style="font-size:13px;color:#64748b">no intrinsic now (out of the money)</div></div>')
            continue
        low = min([point["min"][0]] if point else [now] + [now])
        high = max([point["max"][0]] if point else [now] + [now])
        low, high = min(low, now), max(high, now)
        width = high - low
        if width < MIN_RANGE_POINTS:
            out.append(row + f'<div style="font-size:13px;color:#64748b">range too small yet ({width:.1f} pts) · now {now:,.2f}</div></div>')
            continue
        score = (now - low) / width * 100
        median = (low + high) / 2
        dot = "#dc2626" if score < 35 else "#d97706" if score < 65 else "#16a34a"
        speed = speeds.get(leg)
        if now < median:
            left = (median - now) / (median - low) * 100 if median > low else 0
            gap = f"Still <b>{left:.0f}%</b> to reach median <span style=\"color:#64748b\">({median - now:,.1f} pts)</span>"
            target, remaining = "median", median - now
        else:
            left = (high - now) / (high - median) * 100 if high > median else 0
            gap = (f"Crossed median · still <b>{left:.0f}%</b> to reach today's high <span style=\"color:#64748b\">"
                   f"({high - now:,.1f} pts)</span>") if high > now else "At today's high"
            target, remaining = "today's high", high - now
        toward = speed is not None and speed > 0
        eta = remaining / speed if toward and speed and remaining > 0 else None
        tip = (f"{name} intrinsic now {now:,.2f}. Range {basis}: low {low:,.2f}, median {median:,.2f}, high {high:,.2f}. "
               f"Score {score:.0f} = position in that range (0 low, 50 median, 100 high). "
               f"Below the median: % still to go = (median - now) / (median - low). Above it: (high - now) / (high - median). "
               f"Next target: {target}, {remaining:,.1f} pts away."
               + (f" Speed {speed:+.1f} pts/min over about the last minute." if speed is not None else ""))
        if speed is None:
            move = ""
        else:
            up = speed > 0.05
            down = speed < -0.05
            word = f"▲ rising {speed:+.1f}/min" if up else f"▼ falling {speed:+.1f}/min" if down else "● flat"
            col = "#16a34a" if up else "#dc2626" if down else "#64748b"
            move = f' · <span style="color:{col};font-weight:700">{word}</span>'
            if eta and eta < 120:
                move += f' · about {max(eta, 1):.0f} min'
        out.append(row.replace('<div style="display:grid', f'<div title="{esc(tip, quote=True)}" style="display:grid', 1) +
                   '<div><div style="position:relative;height:14px;border-radius:7px;background:linear-gradient(90deg,#fecaca 0 50%,#bbf7d0 50% 100%)">'
                   '<div style="position:absolute;left:50%;top:-3px;bottom:-3px;width:2px;background:#64748b"></div>'
                   f'<div style="position:absolute;top:-4px;left:{score:.1f}%;width:22px;height:22px;margin-left:-11px;border-radius:50%;'
                   f'background:{dot};color:#fff;font-size:11px;font-weight:700;display:flex;align-items:center;justify-content:center;'
                   f'box-shadow:0 1px 3px rgba(0,0,0,.3)">{score:.0f}</div></div>'
                   f'<div style="display:flex;justify-content:space-between;font-size:10px;color:#64748b;margin-top:2px">'
                   f'<span>low {low:,.2f}</span><span>median {median:,.2f}</span><span>high {high:,.2f}</span></div></div>'
                   f'<div style="grid-column:2;font-size:13px"><b style="font-size:15px">{score:.0f}</b> · {gap}{move}</div></div>')
    return "".join(out)


RANGE_START = '<div style="font-size:11px;font-weight:700;color:#14213d;margin:8px 0 3px">Intrinsic range today'
RANGE_END = '<div style="font-size:10px;color:#64748b;margin-top:10px">ATM always follows'


def with_strip(card_html, strip):
    """The Streamlit card with its intrinsic range table replaced by the strip."""
    a, b = card_html.find(RANGE_START), card_html.find(RANGE_END)
    return card_html if a < 0 or b < a else card_html[:a] + strip + card_html[b:]
