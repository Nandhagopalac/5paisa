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
