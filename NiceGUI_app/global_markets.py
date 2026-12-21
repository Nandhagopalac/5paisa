"""Global market view: the world's main indices, commodities and currencies at a glance (refreshed every 30 s, not tick by tick).

Prices come from Yahoo Finance's public chart service (no login, no key). It is an unofficial free service: quotes can be delayed
by some minutes for some exchanges, and it can be slow or refuse a request - then the row shows '-' and the last good value is
kept. Nothing here is used by the traders; it is information for you."""
import html
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import requests

INDIA = timezone(timedelta(hours=5, minutes=30))
URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval=1d&range=1d"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; market-dashboard)"}
LIVE_WITHIN_SECONDS = 15 * 60      # outside a known trading session a last trade older than this is shown as closed
FRESH_SECONDS = 120                # inside the session: a last trade up to this old is "live", older = "delayed" (Yahoo delays many indices ~15 min)
SESSIONS = {}                      # symbol -> (regular session start, end) as UTC timestamps, from Yahoo's currentTradingPeriod

GROUPS = [
    ("US", [("S&P 500", "^GSPC"), ("Dow Jones", "^DJI"), ("Nasdaq", "^IXIC"), ("S&P futures", "ES=F"), ("VIX (fear)", "^VIX")]),
    ("Asia", [("Nikkei 225", "^N225"), ("Korea KOSPI", "^KS11"), ("Hang Seng", "^HSI"), ("Shanghai", "000001.SS"), ("Nifty 50", "^NSEI")]),
    ("Europe & Canada", [("Germany DAX", "^GDAXI"), ("UK FTSE", "^FTSE"), ("France CAC", "^FCHI"), ("Euro Stoxx 50", "^STOXX50E"),
                         ("Canada TSX", "^GSPTSE")]),
    ("Commodities", [("Crude oil WTI", "CL=F"), ("Brent crude", "BZ=F"), ("Gold", "GC=F"), ("Silver", "SI=F"), ("Natural gas", "NG=F")]),
    ("Currency & rates", [("USD / INR", "INR=X"), ("Dollar index", "DX-Y.NYB"), ("EUR / USD", "EURUSD=X"), ("US 10Y yield", "^TNX")]),
]
EQUITY_SYMBOLS = {s for g, items in GROUPS if g in ("US", "Asia", "Europe & Canada") for _, s in items if s not in ("^VIX", "ES=F")}


def parse(payload):
    """(price, previous close, last trade time as a UTC timestamp) from one chart answer, or None."""
    try:
        meta = payload["chart"]["result"][0]["meta"]
        price = float(meta["regularMarketPrice"])
        previous = meta.get("chartPreviousClose", meta.get("previousClose"))
        return price, (float(previous) if previous else None), int(meta.get("regularMarketTime") or 0)
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def parse_session(payload):
    """(start, end) of today's regular trading session as UTC timestamps, or None."""
    try:
        regular = payload["chart"]["result"][0]["meta"]["currentTradingPeriod"]["regular"]
        return int(regular["start"]), int(regular["end"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None


def fetch_one(symbol, session=requests):
    answer = session.get(URL.format(symbol=symbol), headers=HEADERS, timeout=6)
    answer.raise_for_status()
    payload = answer.json()
    found = parse_session(payload)
    if found:
        SESSIONS[symbol] = found
    return parse(payload)


def fetch_all(previous=None, session=requests):
    """{symbol: (price, previous close, trade time)} for every symbol; a failed one keeps its value from `previous`."""
    symbols = [s for _, items in GROUPS for _, s in items]
    result = dict(previous or {})

    def one(symbol):
        try:
            return symbol, fetch_one(symbol, session)
        except Exception:   # slow / refused / bad answer: keep the old value
            return symbol, None

    with ThreadPoolExecutor(max_workers=8) as pool:
        for symbol, value in pool.map(one, symbols):
            if value:
                result[symbol] = value
    return result


def status_html(age, stamp, session, now_ts):
    """live = the last trade is fresh; delayed = the market is in session but the quote is older (Yahoo delays many indices);
    closed = outside the session."""
    if age is None:
        return ""
    in_session = bool(session) and session[0] <= now_ts <= session[1]
    if age <= FRESH_SECONDS or (not session and age <= LIVE_WITHIN_SECONDS):
        return '<span style="color:#16a34a">● live</span>'
    if in_session:
        return f'<span style="color:#d97706">● delayed {max(1, round(age / 60))} min</span>'
    return f'<span style="color:#94a3b8">closed {datetime.fromtimestamp(stamp, INDIA):%a %H:%M}</span>'


def _row(name, symbol, quotes, now):
    quote = quotes.get(symbol)
    if not quote:
        return f'<tr><td style="padding:2px 10px 2px 0">{html.escape(name)}</td><td colspan="3" style="color:#94a3b8">-</td></tr>'
    price, previous, stamp = quote
    change = (price - previous) if previous else None
    pct = (change / previous * 100) if previous else None
    color = "#16a34a" if (change or 0) > 0 else "#dc2626" if (change or 0) < 0 else "#64748b"
    age = now.timestamp() - stamp if stamp else None
    status = status_html(age, stamp, SESSIONS.get(symbol), now.timestamp())
    decimals = 4 if price < 10 and symbol.endswith("=X") else 2
    arrow = "▲" if (change or 0) > 0 else "▼" if (change or 0) < 0 else ""
    move = f'<span style="color:{color};font-weight:700">{arrow} {change:+,.{decimals}f} ({pct:+.2f}%)</span>' if change is not None else "-"
    cell = "padding:2px 10px 2px 0;white-space:nowrap"
    return (f'<tr><td style="{cell};font-weight:600">{html.escape(name)}</td><td style="{cell};text-align:right">{price:,.{decimals}f}</td>'
            f'<td style="{cell}">{move}</td><td style="{cell};font-size:11px">{status}</td></tr>')


def tone_line(quotes):
    """One sentence about global equities: how many of the main indices are up or down on the day."""
    up = down = 0
    for symbol in EQUITY_SYMBOLS:
        quote = quotes.get(symbol)
        if quote and quote[1]:
            if quote[0] > quote[1]:
                up += 1
            elif quote[0] < quote[1]:
                down += 1
    if not up + down:
        return "waiting for prices..."
    word = "positive" if up > down * 1.5 else "negative" if down > up * 1.5 else "mixed"
    return f'Global equities: <b style="color:#16a34a">{up} up</b> · <b style="color:#dc2626">{down} down</b> → <b>{word}</b> tone'


def render(quotes, now=None):
    """The whole view as HTML: a tone line, then one small table per group."""
    now = now or datetime.now(timezone.utc)
    blocks = []
    for title, items in GROUPS:
        rows = "".join(_row(name, symbol, quotes, now) for name, symbol in items)
        blocks.append(f'<div class="card" style="flex:1 1 330px;min-width:0;padding:8px 12px"><div style="font-size:12px;font-weight:800;'
                      f'color:#334155;margin-bottom:3px">{title}</div><table style="border-collapse:collapse;font-size:13px">{rows}</table></div>')
    return (f'<div style="font-size:13px;margin:2px 0 6px">{tone_line(quotes)}</div>'
            f'<div style="display:flex;flex-wrap:wrap;gap:10px;align-items:flex-start">{"".join(blocks)}</div>')
