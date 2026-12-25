"""The BSE tab: the 30 SENSEX stocks grouped by sector, live, with Sensex weights.

Prices are not asked for again: all 30 companies are also in the NIFTY 50 feed the dashboard already follows (same company, NSE
scrip code), so this tab only re-weights and re-groups the stock rows of the engine's latest snapshot. Weights come from
sensex_weights.csv in the project folder (edit that file to change them)."""
import csv
import time
from datetime import datetime
from html import escape
from pathlib import Path

from nicegui import ui

from NiceGUI_app import legacy
from Option_chain import nifty_sectors as sectors

WEIGHTS_PATH = Path(__file__).resolve().parents[1] / "sensex_weights.csv"
ALIASES = {"TATAMOTORS": "TMPV"}   # the dashboard may still use the old symbol


def load_weights(path=None):
    """({symbol: weight %}, note). Lines starting with # are comments; 'as_of:' / 'source:' in them become the note."""
    path = Path(path or WEIGHTS_PATH)
    weights, note = {}, ""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return weights, "sensex_weights.csv not found"
    for line in lines:
        if line.startswith("#"):
            if "as_of:" in line:
                note = line.lstrip("# ").strip()
    body = [line for line in lines if line.strip() and not line.startswith("#")]
    for row in csv.DictReader(body):
        try:
            weights[row["Symbol"].strip()] = float(row["Weight"])
        except (KeyError, TypeError, ValueError):
            continue
    return weights, note


def sensex_rows(stocks, weights):
    """The Sensex stocks out of the engine's stock rows, with their Sensex weight and impact (weight x change / 100)."""
    out = []
    for r in stocks or []:
        symbol = ALIASES.get(r["sym"], r["sym"])
        if symbol in weights:
            w = weights[symbol]
            out.append({"sym": symbol, "wt": w, "ltp": r["ltp"], "pct": r["pct"], "imp": w * r["pct"] / 100})
    out.sort(key=lambda r: (-r["wt"], r["sym"]))
    return out


def sector_card(rows, sector_map):
    """Sector summary beside the table: sector, total weight, weighted change, contribution to the Sensex move (pp)."""
    groups = sectors.group_by_sector(rows, sector_map)
    body = ""
    for g in groups:
        pct = g["pct"]
        cls = legacy.tone_class(pct or 0)
        color = {"up": "#059669", "dn": "#dc2626"}.get(cls, "#64748b")
        name = sectors.SHORT_NAMES.get(g["name"], g["name"])
        shown = f"{pct:+.2f}%" if pct is not None else "-"
        body += (f'<div class="t5" style="white-space:nowrap"><span class="nm" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis">{escape(name)} <span style="color:#94a3b8">{g["wt"]:.1f}%</span></span>'
                 f'<span class="v" style="color:{color}">{shown}&nbsp;&nbsp;{g["imp"]:+.3f}</span></div>')
    return f'<div class="card"><h4>SECTORS (weight · Chg% · impact pp)</h4>{body}</div>'


def page_html(rows, market, source, note, now=None):
    now = now or datetime.now()
    is_open, status = market
    gainers = sum(1 for r in rows if r["pct"] > 0)
    losers = sum(1 for r in rows if r["pct"] < 0)
    net = sum(r["imp"] for r in rows)
    bar = ('<div class="topbar"><span class="title">🏛️ BSE SENSEX 30</span>'
           + legacy.chip("Market", status, "green" if is_open else "amber")
           + legacy.chip("Data", source, "green" if source.startswith("Live") else "amber")
           + legacy.chip("Time", now.strftime("%H:%M:%S"))
           + legacy.chip("Stocks", f"{len(rows)}/30")
           + legacy.chip("▲", gainers, "green") + legacy.chip("▼", losers, "red") + legacy.chip("●", len(rows) - gainers - losers)
           + legacy.chip("Sensex move (est.)", f"{net:+.3f} pp", "green" if net > 0 else "red" if net < 0 else "") + '</div>')
    side = '<div class="side">' + sector_card(rows, sectors.load_sectors()) + (
        f'<div class="card"><h4>ABOUT THE WEIGHTS</h4><div style="font-size:11px;color:#475569">{escape(note) or "no note"}.<br>'
        'Estimate: Sensex move = sum of weight x change. Edit sensex_weights.csv to use BSE\'s own numbers. '
        'Prices are the NSE prices of the same 30 companies.</div></div>') + '</div>'
    return bar + '<div class="wrap">' + legacy.render_tables_html(rows) + side + '</div>'


def build_bse(engine, active):
    view = ui.html('<div class="card">Waiting for stock prices...</div>').classes("w-full")
    state = {"version": None, "shown": 0.0}

    def refresh():
        if not active():
            return
        snap = engine.snapshot()
        if snap["version"] == state["version"] and time.monotonic() - state["shown"] < 5:
            return
        state["version"], state["shown"] = snap["version"], time.monotonic()
        weights, note = load_weights()
        rows = sensex_rows(snap.get("stocks"), weights)
        if not rows:
            view.set_content('<div class="card">Waiting for stock prices...</div>')
            return
        source = ("Saved " + snap["stocks_asof"]) if snap.get("stocks_asof") else "Live (NSE prices of the same 30 companies)"
        view.set_content(page_html(rows, snap.get("market") or (False, "-"), source, note))

    ui.timer(0.5, refresh)
