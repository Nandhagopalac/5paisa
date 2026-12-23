"""CE vs PE traded volume of the NIFTY options near the money, from the 5paisa WebSocket ticks (TotalQty, about every 1.6 s).

A second box beside the NSE "Top 20 contracts" one (which stays as it is). Different data: NSE's box is the 20 most active
equity-derivative contracts, refreshed every 15 s from the NSE website; this one is the NIFTY strikes ATM +- 3 that the
dashboard already follows on the WebSocket (no extra subscription). Information only: no rule reads it."""
import collections
import time
from html import escape

from Option_chain import live_prices
from Option_chain import synthetic_future as sf

EACH_SIDE = 3
MAX_AGE = 15.0   # a strike's volume counts while its last tick is not older than this


def totals(contracts, expiry, atm, each_side=EACH_SIDE, now=None):
    """{'ce','pe' (contracts traded today), 'n_ce','n_pe' (strikes with a tick), 'strikes' (asked), 'age' (seconds since the newest tick)}."""
    now = time.monotonic() if now is None else now
    out = {"ce": 0.0, "pe": 0.0, "n_ce": 0, "n_pe": 0, "strikes": 0, "age": None, "by_code": {}}
    for k in range(-each_side, each_side + 1):
        codes = sf.option_codes(contracts, expiry, atm + sf.STRIKE_STEP * k)
        if codes is None:
            continue
        out["strikes"] += 1
        for kind, code in zip(("ce", "pe"), codes):
            found = live_prices._ticks.get(live_prices._key("D", code))
            if not found or now - found[0] > MAX_AGE:
                continue
            try:
                volume = float(found[1].get("TotalQty") or 0)
            except (TypeError, ValueError):
                continue
            if volume > 0:
                out["by_code"][code] = (kind, volume)
                out[kind] += volume
                out["n_" + kind] += 1
                age = now - found[0]
                out["age"] = age if out["age"] is None else min(out["age"], age)
    return out


_history = collections.deque()   # (time, CE share in %) once a second, the last 5 minutes
CHANGE_WINDOW = 60.0


_samples = collections.deque()   # (time, {code: (kind, day volume)}) about once a second, the last 2 minutes
_rolling = collections.deque()   # (time, CE traded in the last 60 s, PE traded in the last 60 s), the last 10 minutes
ROLL = 60.0


def sample(data, now=None):
    """Keep this reading (once a second) and the volume traded in the last 60 s by each side. Only strikes present in both
    readings are compared, so a strike that starts ticking, or the ATM window moving, never shows up as a jump."""
    now = time.monotonic() if now is None else now
    if not data or not data.get("by_code") or (_samples and now - _samples[-1][0] < 1.0):
        return
    _samples.append((now, data["by_code"]))
    while _samples and now - _samples[0][0] > ROLL + 60:
        _samples.popleft()
    older = [item for item in _samples if now - item[0] >= ROLL]
    if older:
        before = older[-1][1]
        delta = {"ce": 0.0, "pe": 0.0}
        for code, (kind, volume) in data["by_code"].items():
            if code in before:
                delta[kind] += max(volume - before[code][1], 0.0)
        _rolling.append((now, delta["ce"], delta["pe"]))
    while _rolling and now - _rolling[0][0] > 600:
        _rolling.popleft()


def latest(now=None, max_age=10.0):
    """{"ce", "pe"}: contracts traded in the last minute (the newest point of the chart), or None while there is none or it is
    older than max_age seconds. This is what the trading rule reads."""
    now = time.monotonic() if now is None else now
    if not _rolling or now - _rolling[-1][0] > max_age:
        return None
    return {"ce": _rolling[-1][1], "pe": _rolling[-1][2]}


def chart_html(now=None):
    """Two lines (CE green, PE red): contracts traded in the last minute, over the last 10 minutes."""
    now = time.monotonic() if now is None else now
    rows = [r for r in _rolling if now - r[0] <= 600]
    title = '<div style="font-size:11px;font-weight:700;color:#334155">Traded in the last minute · live</div>'
    if len(rows) < 3:
        return (title + '<div style="font-size:11px;color:#64748b;margin-top:8px">The chart starts about a minute after the '
                'dashboard has volume ticks.</div>')
    width, height, left, right, top, bottom = 400, 118, 4, 70, 8, 16
    top_value = max(max(r[1], r[2]) for r in rows) * 1.1 or 1.0
    span = max(now - rows[0][0], 60.0)

    def point(r, k):
        x = left + (width - left - right) * (1 - (now - r[0]) / span)
        y = top + (height - top - bottom) * (1 - r[k] / top_value)
        return f"{x:.1f},{y:.1f}"
    lines = "".join(f'<polyline fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round" points="{" ".join(point(r, k) for r in rows)}"/>'
                    for k, color in ((1, "#16a36a"), (2, "#e34b4b")))
    last = rows[-1]

    def y_of(k):
        return float(point(last, k).split(",")[1])

    ys = {1: y_of(1), 2: y_of(2)}
    if abs(ys[1] - ys[2]) < 11:   # the two end labels would overlap: push the lower one down
        lower = 1 if ys[1] >= ys[2] else 2
        ys[lower] = max(ys[1], ys[2]) + (11 - abs(ys[1] - ys[2]))
    labels = "".join(f'<text x="{width - right + 4}" y="{ys[k] + 3:.1f}" font-size="10" font-weight="700" fill="{color}">'
                     f'{name} {_short(last[k])}</text>' for k, color, name in ((1, "#16a36a", "CE"), (2, "#e34b4b", "PE")))
    grid = (f'<line x1="{left}" y1="{height - bottom}" x2="{width - right}" y2="{height - bottom}" stroke="#cbd5e1"/>'
            f'<text x="{left}" y="{height - 3}" font-size="9" fill="#94a3b8">{span / 60:.0f} min ago</text>'
            f'<text x="{width - right - 18}" y="{height - 3}" font-size="9" fill="#94a3b8">now</text>'
            f'<text x="{left}" y="{top + 8}" font-size="9" fill="#94a3b8">{_short(top_value)}</text>')
    return (title + f'<svg viewBox="0 0 {width} {height}" style="width:100%;height:auto;display:block;margin-top:4px">{grid}{lines}{labels}</svg>')


def _short(value):
    value = float(value)
    return f"{value / 1e5:.1f}L" if value >= 1e5 else f"{value / 1e3:.1f}k" if value >= 1e3 else f"{value:.0f}"


def share(data):
    """CE share of the CE + PE volume in percent, or None when there is no volume."""
    total = (data["ce"] + data["pe"]) if data else 0
    return data["ce"] / total * 100 if total else None


def track(data, now=None):
    """Remember the CE share (at most once a second) and return its change in percentage points over the last minute:
    (points, seconds covered) or None while less than 15 s of history exists."""
    now = time.monotonic() if now is None else now
    current = share(data)
    if current is None:
        return None
    if not _history or now - _history[-1][0] >= 1.0:
        _history.append((now, current))
    while _history and now - _history[0][0] > 300:
        _history.popleft()
    older = [item for item in _history if now - item[0] >= CHANGE_WINDOW]
    base = older[-1] if older else _history[0]
    seconds = now - base[0]
    return (current - base[1], seconds) if seconds >= 15 else None


def _indian(value):
    text = f"{int(round(value))}"
    if len(text) <= 3:
        return text
    head, tail = text[:-3], text[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ",".join(([head] if head else []) + groups + [tail])


def strength(gap):
    """Plain word for the gap between the CE and PE share (percentage points)."""
    return "Balanced" if gap < 1 else "Slight" if gap < 3 else "Clear" if gap < 8 else "Strong"


def card_html(data, atm=None, change=None, chart=""):
    title = "NIFTY OPTIONS · VOLUME · 5PAISA WEBSOCKET"
    if not data or (data["n_ce"] + data["n_pe"] == 0):
        return (f'<div class="card"><h4>{title}</h4><div style="font-size:11px;color:#64748b">Waiting for WebSocket volume ticks '
                '(they start when the WebSocket is connected in market hours).</div></div>')
    call, put = data["ce"], data["pe"]
    ce_pct = share(data)
    pe_pct = 100 - ce_pct
    gap = abs(ce_pct - pe_pct)
    leader = "CE" if ce_pct > 50 else "PE" if ce_pct < 50 else None
    word = strength(gap)
    color = "#64748b" if word == "Balanced" or not leader else ("#16a36a" if leader == "CE" else "#e34b4b")
    lean = {"CE": "leans UP (more call trading)", "PE": "leans DOWN (more put trading)"}.get(leader, "no clear lean")
    headline = (f'<b style="color:{color};font-size:14px">{word if word != "Balanced" else "Balanced"}'
                f'{" · " + leader + " ahead" if leader and word != "Balanced" else ""}</b>'
                f' <span style="color:#475569">· {lean}</span>')
    # the meter: CE left, PE right, zoomed to 40 - 60 % because the shares hardly ever leave that band
    position = min(max((pe_pct - 40) / 20 * 100, 0), 100)
    left, width = (50, position - 50) if position >= 50 else (position, 50 - position)
    meter = ('<div style="margin:8px 0 2px"><div style="position:relative;height:12px;background:#e2e8f0;border-radius:6px">'
             f'<div style="position:absolute;left:{left:.1f}%;width:{width:.1f}%;top:0;height:100%;background:{color};border-radius:6px"></div>'
             '<div style="position:absolute;left:50%;top:-3px;width:2px;height:18px;background:#334155"></div>'
             f'<div style="position:absolute;left:calc({position:.1f}% - 5px);top:-2px;width:10px;height:16px;border-radius:5px;background:{color};border:2px solid #fff"></div></div>'
             '<div style="display:flex;justify-content:space-between;font-size:10px;color:#64748b;margin-top:3px">'
             f'<span style="color:#16a36a;font-weight:700">◀ CE wins · {ce_pct:.1f}%</span><span>50 / 50</span>'
             f'<span style="color:#e34b4b;font-weight:700">{pe_pct:.1f}% · PE wins ▶</span></div></div>')
    if change is None:
        trend = '<span style="color:#94a3b8">last minute: measuring ...</span>'
    else:
        points, seconds = change
        # points = change of the CE share. If the leader's share grows the lead gets stronger, otherwise it shrinks.
        moving = "CE" if points > 0 else "PE"
        if abs(points) < 0.02:
            trend = f'<span style="color:#64748b">■ last {seconds:.0f} s: no real change</span>'
        elif leader and moving == leader:
            trend = f'<b style="color:{color}">{"▲" if leader == "CE" else "▼"} last {seconds:.0f} s: {leader} lead getting stronger</b>'
        elif leader:
            trend = f'<b style="color:#b45309">last {seconds:.0f} s: {leader} lead shrinking ({moving} catching up)</b>'
        else:
            trend = f'<b style="color:{"#16a36a" if moving == "CE" else "#e34b4b"}">last {seconds:.0f} s: {moving} gaining</b>'
    age = f" · newest tick {data['age']:.1f} s ago" if data["age"] is not None else ""
    left_half = (f'<div style="margin-top:4px;font-size:12px">{headline}</div>{meter}'
                 f'<div style="font-size:11px;margin-top:5px">{trend}</div>'
                 f'<div style="font-size:10px;color:#64748b;margin-top:3px">Volume today: CE {_indian(call)} · PE {_indian(put)}</div>')
    footer = (f'<div style="font-size:10px;color:#64748b;margin-top:6px">strikes {escape(str(atm or "ATM"))} ± {EACH_SIDE} '
              f'({data["n_ce"]} CE / {data["n_pe"]} PE ticking){age} · information only</div>')
    return (f'<div class="card"><h4>{title}</h4><div style="display:flex;flex-wrap:wrap;gap:18px;align-items:flex-start">'
            f'<div style="flex:1 1 240px;min-width:0">{left_half}</div>'
            f'<div style="flex:1 1 240px;min-width:0">{chart}</div></div>{footer}</div>')
