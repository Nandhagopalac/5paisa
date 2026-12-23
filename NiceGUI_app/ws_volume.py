"""CE vs PE traded volume of the NIFTY options near the money, from the 5paisa WebSocket ticks (TotalQty, about every 1.6 s).

A second box beside the NSE "Top 20 contracts" one (which stays as it is). Different data: NSE's box is the 20 most active
equity-derivative contracts, refreshed every 15 s from the NSE website; this one is the NIFTY strikes ATM +- 3 that the
dashboard already follows on the WebSocket (no extra subscription). Information only: no rule reads it."""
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


def card_html(data, atm=None):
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
    result = f"{leader} leads by {_indian(abs(call - put))} contracts" if call != put else "CE and PE volumes are equal"
    age = f" · newest tick {data['age']:.1f} s ago" if data["age"] is not None else ""
    return (f'<div class="card"><h4>{title}</h4>{bars}'
            f'<div style="font-size:11px;color:#475569;margin-top:7px">{result} · {data["n_ce"]} CE / {data["n_pe"]} PE strikes</div>'
            f'<div style="font-size:10px;color:#64748b;margin-top:3px">NIFTY strikes {escape(str(atm or "ATM"))} ± {EACH_SIDE} '
            f'· every tick (about 1.6 s){age} · information only</div></div>')
