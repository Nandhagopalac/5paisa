"""Latest prices pushed by the dashboard's WebSocket, so REST need not be asked for them.

The dashboard already receives live ticks for its 50 stocks. It now also subscribes to the NIFTY index
(about 10 updates a second) and the near-month future, and every tick is kept here.
`synthetic_future.fetch_quotes` looks here first and asks REST only for what is missing or older than
MAX_AGE seconds, so a stopped or broken WebSocket silently falls back to REST.

Prices only: WebSocket ticks carry no open interest, so OI keeps coming from REST.
Keys are (ExchType, token) because a stock and a derivative can share a token number.
"""
import json
import threading
import time

SPOT_ITEM = {"Exch": "N", "ExchType": "C", "ScripCode": 999920000}   # NIFTY 50 index
MAX_AGE = 2.0          # seconds; an older WebSocket price is ignored and REST is asked instead

_lock = threading.Lock()
_ticks = {}            # (ExchType, token) -> (time received, tick)
_counts = {"ws": 0, "rest": 0}


def _key(exch_type, token):
    return str(exch_type or "C").upper(), int(token)


def store_message(message, now=None):
    """Keep every tick of one WebSocket message (JSON text, a dict or a list). Never raises.
    Returns how many ticks were stored."""
    now = time.monotonic() if now is None else now
    try:
        ticks = json.loads(message) if isinstance(message, (str, bytes, bytearray)) else message
        if isinstance(ticks, dict):
            ticks = [ticks]
        stored = 0
        with _lock:
            for tick in ticks if isinstance(ticks, list) else []:
                try:
                    _ticks[_key(tick.get("ExchType"), tick.get("Token"))] = (now, tick)
                    stored += 1
                except (AttributeError, TypeError, ValueError):
                    continue
        return stored
    except (ValueError, TypeError):
        return 0


def get(exch_type, token, max_age=MAX_AGE, now=None):
    """The newest tick for the instrument if it arrived within max_age seconds and has a price, else None."""
    now = time.monotonic() if now is None else now
    try:
        key = _key(exch_type, token)
    except (TypeError, ValueError):
        return None
    with _lock:
        found = _ticks.get(key)
    if not found or now - found[0] > max_age:
        return None
    return found[1] if float(found[1].get("LastRate") or 0) > 0 else None


def count(source, number=1):
    with _lock:
        _counts[source] += number


def stats():
    """{'ws': prices served from the WebSocket, 'rest': prices that needed REST} since the dashboard started."""
    with _lock:
        return dict(_counts)


def extra_items(futures=None):
    """Instruments to subscribe besides the stocks: the NIFTY index and the near-month future."""
    items = [dict(SPOT_ITEM)]
    try:
        from Option_chain import synthetic_future_panel as panel
        future = panel.near_future(futures if futures is not None else panel.load_futures())
        if future:
            items.append({"Exch": "N", "ExchType": "D", "ScripCode": int(future[1])})
    except Exception:  # noqa: BLE001 - the index alone is still useful
        pass
    return items
