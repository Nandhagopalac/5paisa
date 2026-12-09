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


def glance(rows, ranges, view):
    """The ATM numbers for a narrow (split-screen) window: one CALL | PUT table with large text instead of the wide
    CALL / STRIKE / PUT table and the 10-column range table. Same numbers and colours as the full card."""
    from html import escape as esc
    r = rows[0]
    calc = view._calc_rows([{"time": "ATM", "strike": r["strike"], "ce": r["ce"], "pe": r["pe"], "spot": r["spot"]}],
                           expiry=r["expiry"])[0]
    entry = (ranges or {}).get(float(r["strike"])) or {}
    now = {"ce": calc["ce_intrinsic"], "pe": calc["pe_intrinsic"]}
    g, rd, bl, pu = view.GREEN, view.RED, view.BLUE, view.PURPLE
    tiles = "".join([
        view._cell("NIFTY spot", view._num(r["spot"])),
        view._cell("ATM strike", f'{r["atm"]:,}'),
        view._cell("Synthetic − spot", view._signed(r["basis"]), "premium" if r["basis"] >= 0 else "discount", view._tone(r["basis"])),
        view._cell("Synthetic future", view._num(r["synthetic"]), "", view.ORANGE),
    ])

    def chip(text, look):
        return (f'<span style="display:inline-block;border-radius:4px;padding:0 8px;font-size:12px;font-weight:700;{look}">'
                f'{esc(text)}</span>')

    def when(leg, key):
        point = entry.get(leg)
        if not point:
            return "-"
        value, at = point[key]
        return f'<b>{value:,.2f}</b> <span style="font-size:11px;color:#64748b">{esc(at)}</span>'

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

    def line(label, ce, pe, strong=False):
        td = "padding:4px 8px;border:1px solid #e3e8f0;font-size:15px;text-align:right;font-variant-numeric:tabular-nums;"
        return (f'<tr><td style="{td}text-align:left;color:#475569;font-size:13px">{label}</td>'
                f'<td style="{td}background:#f0fdf4">{ce}</td><td style="{td}background:#fef2f2">{pe}</td></tr>')

    th = "padding:4px 8px;border:1px solid #d5dce8;font-size:13px;"
    iv = lambda v: f'<b style="color:{pu}">{view._dash(v)}</b>'
    body = "".join([
        line("State", calc["ce_state"], calc["pe_state"]),
        line("Premium", f'<b>{calc["ce"]:,.2f}</b>', f'<b>{calc["pe"]:,.2f}</b>'),
        line("Intrinsic", f'<b style="color:{bl}">{calc["ce_intrinsic"]:,.2f}</b>' if calc["ce_intrinsic"] else "-",
             f'<b style="color:{bl}">{calc["pe_intrinsic"]:,.2f}</b>' if calc["pe_intrinsic"] else "-"),
        line("Extrinsic", f'{calc["ce_extrinsic"]:,.2f}', f'{calc["pe_extrinsic"]:,.2f}'),
        line("IV %", iv(calc.get("ce_iv")), iv(calc.get("pe_iv"))),
        line("Today MIN", when("ce", "min"), when("pe", "min")),
        line("Today MAX", when("ce", "max"), when("pe", "max")),
        line("Median", median("ce"), median("pe")),
        line("Now", status("ce"), status("pe")),
    ])
    return ('<div style="background:#fff;border:1px solid #dde5f0;border-radius:8px;padding:8px 10px">'
            f'<div style="display:flex;gap:8px 20px;flex-wrap:wrap">{tiles}</div><div style="height:6px"></div>'
            '<table style="border-collapse:collapse;width:100%;margin:0;font-family:sans-serif"><thead><tr>'
            f'<th style="{th}background:#fff"></th><th style="{th}background:#f0fdf4;color:{g}">CALL</th>'
            f'<th style="{th}background:#fef2f2;color:{rd}">PUT</th></tr></thead><tbody>{body}</tbody></table>'
            f'<div style="font-size:11px;color:#64748b;margin-top:4px">Strike {r["strike"]:,.0f} · expiry {esc(r["expiry"])}</div></div>')
