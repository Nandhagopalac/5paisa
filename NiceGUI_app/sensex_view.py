"""The Sensex page content (no web framework here, so the engine can feed it and tests can run anywhere).

Prices are not asked for again: all 30 companies are also in the NIFTY 50 feed the dashboard already follows (same company, NSE
scrip code), so this only re-weights and re-groups the stock rows of the engine. Weights come from sensex_weights.csv in the project
folder (rewritten once a day by sensex_update.py, or edit it yourself)."""
import collections
import csv
import time
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

from NiceGUI_app import legacy
from Option_chain import nifty_sectors as sectors

WEIGHTS_PATH = Path(__file__).resolve().parents[1] / "sensex_weights.csv"
ALIASES = {"TATAMOTORS": "TMPV"}   # the dashboard may still use the old symbol
HISTORY_SECONDS = 300
_history = collections.deque()      # (time, {symbol: impact pp}) about once a second, the last 5 minutes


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


_SECTORS = {"at": -999.0, "map": {}}


def sector_map():
    """{symbol: sector}, read again at most once a minute."""
    if time.monotonic() - _SECTORS["at"] > 60:
        _SECTORS["map"], _SECTORS["at"] = sectors.load_sectors(), time.monotonic()
    return _SECTORS["map"]


def sensex_rows(stocks, weights):
    """The Sensex stocks out of the engine's stock rows, with their Sensex weight, sector and impact (weight x change / 100)."""
    out = []
    groups = sector_map()
    for r in stocks or []:
        symbol = ALIASES.get(r["sym"], r["sym"])
        if symbol in weights:
            w = weights[symbol]
            out.append({"sym": symbol, "wt": w, "ltp": r["ltp"], "pct": r["pct"], "imp": w * r["pct"] / 100,
                    "sector": groups.get(symbol)})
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
        body += (f'<div class="t5" style="font-size:10.5px"><span class="nm">{escape(name)} <span style="color:#94a3b8">{g["wt"]:.1f}%</span></span>'
                 f'<span class="v" style="color:{color}">{shown}&nbsp;&nbsp;{g["imp"]:+.3f}</span></div>')
    return f'<div class="card"><h4>SECTORS (weight · Chg% · impact pp)</h4>{body}</div>'


FEED_PATH = WEIGHTS_PATH.parent / "data" / "history" / "live_bse.json"


def write_feed(rows, stamp, path=None):
    """The file the BSE trader reads (written whole, then renamed, so it is never half written)."""
    import json
    import os
    path = Path(path or FEED_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"ts": stamp, "market_open": True,
                               "rows": [{k: r[k] for k in ("sym", "wt", "ltp", "pct", "imp", "sector")} for r in rows]}), encoding="utf-8")
    os.replace(tmp, path)


def write_status(note, stamp, path=None):
    """No prices to give: write WHY into the same file, so the BSE trader window can say it (it never gets prices from here)."""
    import json
    import os
    path = Path(path or FEED_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"ts": stamp, "market_open": False, "rows": [], "note": note}), encoding="utf-8")
    os.replace(tmp, path)


def sample(stocks, now=None):
    """Keep the impact of every Sensex stock (once a second) for the 5-minute chart. Called by the engine on every price cycle."""
    now = time.monotonic() if now is None else now
    if _history and now - _history[-1][0] < 1.0:
        return
    rows = sensex_rows(stocks, load_weights()[0])
    if not rows:
        return
    _history.append((now, {r["sym"]: r["imp"] for r in rows}))
    while _history and now - _history[0][0] > HISTORY_SECONDS:
        _history.popleft()


def side_cards(rows, now=None):
    """The three cards of the Live tab, for the Sensex: TOP 5 BY WEIGHT impact chart, TOP 5 NOW and MARKET BREADTH."""
    import pandas as pd
    now = time.monotonic() if now is None else now
    top5 = rows[:5]
    symbols = [r["sym"] for r in top5]
    stamp = datetime.now()
    points = [(stamp - timedelta(seconds=now - t), {s: v.get(s) for s in symbols})
              for t, v in _history if now - t <= HISTORY_SECONDS]
    chart = ""
    if len(points) >= 2:
        frame = pd.DataFrame([{"Time": t, **v} for t, v in points]).set_index("Time")
        chart = legacy.render_chart_svg(frame, symbols)
    t5 = ""
    for i, r in enumerate(top5):
        color = {"up": "#059669", "dn": "#dc2626"}.get(legacy.tone_class(r["pct"]), "#64748b")
        t5 += (f'<div class="t5"><span class="dot" style="background:{legacy.PALETTE[i % len(legacy.PALETTE)]}"></span>'
               f'<span class="nm">{escape(r["sym"])}</span><span class="v" style="color:{color}">{r["pct"]:+.2f}%&nbsp;&nbsp;{r["imp"]:+.3f}</span></div>')
    gainers = sum(1 for r in rows if r["pct"] > 0)
    losers = sum(1 for r in rows if r["pct"] < 0)
    unch = len(rows) - gainers - losers
    total = max(len(rows), 1)
    breadth = (f'<div class="breadth"><div class="g" style="width:{gainers / total * 100:.1f}%"></div>'
               f'<div class="u" style="width:{unch / total * 100:.1f}%"></div>'
               f'<div class="r" style="width:{losers / total * 100:.1f}%"></div></div>'
               f'<div class="legend2"><span>▲ {gainers}</span><span>● {unch}</span><span>▼ {losers}</span></div>')
    chart = chart or '<i style="font-size:11px;color:#64748b">the chart fills in as prices arrive</i>'
    return (f'<div class="card"><h4>TOP 5 BY WEIGHT · IMPACT, LAST 5 MIN (pp)</h4>{chart}</div>'
            f'<div class="card"><h4>TOP 5 NOW (Chg%  Imp)</h4>{t5}</div>'
            f'<div class="card"><h4>MARKET BREADTH</h4>{breadth}</div>')


def weights_cards(rows, note):
    """Sector summary and the note about the weights (shown on the History tab)."""
    return ('<div style="max-width:640px">' + sector_card(rows, sectors.load_sectors())
            + f'<div class="card"><h4>ABOUT THE WEIGHTS</h4><div style="font-size:11px;color:#475569">{escape(note) or "no note"}.<br>'
            'Estimate: Sensex move = sum of weight x change. Edit sensex_weights.csv to use BSE\'s own numbers. '
            'Prices are the NSE prices of the same 30 companies.</div></div></div>')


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
    side = '<div class="side">' + side_cards(rows) + '</div>'
    return bar + '<div class="wrap">' + legacy.render_tables_html(rows) + side + '</div>'


