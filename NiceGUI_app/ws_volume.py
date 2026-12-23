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
    out = {"ce": 0.0, "pe": 0.0, "n_ce": 0, "n_pe": 0, "strikes": 0, "age": None}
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
                out[kind] += volume
                out["n_" + kind] += 1
                age = now - found[0]
                out["age"] = age if out["age"] is None else min(out["age"], age)
    return out


_history = collections.deque()   # (time, CE share in %) once a second, the last 5 minutes
CHANGE_WINDOW = 60.0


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


def card_html(data, atm=None, change=None):
    title = "NIFTY OPTIONS · VOLUME · 5PAISA WEBSOCKET"
    if not data or (data["n_ce"] + data["n_pe"] == 0):
        return (f'<div class="card"><h4>{title}</h4><div style="font-size:11px;color:#64748b">Waiting for WebSocket volume ticks '
                '(they start when the WebSocket is connected in market hours).</div></div>')
    call, put = data["ce"], data["pe"]
    leader = "CE" if call > put else "PE" if put > call else "Equal"
    biggest = max(call, put, 1)
    bars = ""
    for label, volume, color in (("CE", call, "#16a36a"), ("PE", put, "#e34b4b")):
        bars += ('<div style="display:grid;grid-template-columns:30px minmax(80px,1fr) 115px;align-items:center;'
                 f'gap:8px;margin:5px 0;font-size:11px"><b>{label}</b>'
                 '<div style="height:12px;background:#e2e8f0;border-radius:6px;overflow:hidden">'
                 f'<div style="width:{volume / biggest * 100:.2f}%;height:100%;background:{color};border-radius:6px"></div></div>'
                 f'<span style="text-align:right;font-variant-numeric:tabular-nums">{_indian(volume)}</span></div>')
    ce_pct = share(data)
    wins = {"CE": ("CE WINS", "#16a36a", ce_pct), "PE": ("PE WINS", "#e34b4b", 100 - ce_pct)}.get(leader)
    result = (f'<b style="color:{wins[1]};font-size:13px">{wins[0]} {wins[2]:.1f}%</b>'
              f' · CE {ce_pct:.1f}% / PE {100 - ce_pct:.1f}% · lead {_indian(abs(call - put))}') if wins else "CE and PE volumes are equal (50.0%)"
    if change is None:
        result += ' · <span style="color:#94a3b8">change: measuring ...</span>'
    else:
        points, seconds = change
        if abs(points) < 0.005:
            result += f' · <span style="color:#64748b">■ no change in {seconds:.0f} s</span>'
        else:
            up = points > 0   # CE share rising = CE gaining
            result += (f' · <b style="color:{"#16a36a" if up else "#e34b4b"}">{"▲ CE gaining" if up else "▼ PE gaining"} '
                       f'{abs(points):.2f} pt in {seconds:.0f} s</b>')
    age = f" · newest tick {data['age']:.1f} s ago" if data["age"] is not None else ""
    return (f'<div class="card"><h4>{title}</h4>{bars}'
            f'<div style="font-size:11px;color:#475569;margin-top:7px">{result}</div>'
            f'<div style="font-size:10px;color:#64748b;margin-top:3px">NIFTY strikes {escape(str(atm or "ATM"))} ± {EACH_SIDE} '
            f'({data["n_ce"]} CE / {data["n_pe"]} PE ticking){age} · information only</div></div>')
