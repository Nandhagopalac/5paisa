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
OPTION_MAX_AGE = 3.0   # option prices tick about every 1.6 s; accepted up to this age while the index is still ticking

_lock = threading.Lock()
_ticks = {}            # (ExchType, token) -> (time received, tick)
_counts = {"ws": 0, "rest": 0}
_futures = set()       # tokens of futures (price only is needed from them, so the WebSocket tick is enough)
_subscribed = set()    # (ExchType, token) already sent on the open connection
_full = {"reached": False}   # 5paisa said 'Scrip Limit Exceeded': no more late subscriptions on this connection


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


def alive(now=None):
    """True while the connection is delivering: the NIFTY index (about 10 ticks a second) is fresh."""
    return get("C", SPOT_ITEM["ScripCode"], now=now) is not None


def get_option(token, now=None):
    """An option price up to OPTION_MAX_AGE seconds old, but only while the connection is alive (a silent
    connection must never make an old option price look current)."""
    if not alive(now):
        return None
    return get("D", token, max_age=OPTION_MAX_AGE, now=now)


def subscribe(client, items):
    """Late subscription on the open connection. Only items not sent before are sent. Never raises.
    Returns how many new instruments were requested (0 when the connection is not running)."""
    if not alive() or _full["reached"]:
        return 0
    with _lock:
        new = [i for i in items if (str(i.get("ExchType")), int(i["ScripCode"])) not in _subscribed]
    if not new:
        return 0
    try:
        client.ws.send(json.dumps(client.Request_Feed("mf", "s", new)))
    except Exception:  # noqa: BLE001 - REST still works without the subscription
        return 0
    with _lock:
        _subscribed.update((str(i.get("ExchType")), int(i["ScripCode"])) for i in new)
    return len(new)


def subscribed_items():
    """Everything subscribed late on the open connection, as feed requests (to unsubscribe it when the program stops)."""
    with _lock:
        return [{"Exch": "N", "ExchType": kind, "ScripCode": code} for kind, code in _subscribed]


def is_future(token):
    try:
        return int(token) in _futures
    except (TypeError, ValueError):
        return False


def new_connection():
    """Call when a WebSocket connection opens (also after a reconnect): late subscriptions made on the old
    connection are gone, so they must be requested again."""
    with _lock:
        _subscribed.clear()
        _full["reached"] = False


def limit_reached():
    """5paisa refused a subscription (scrip limit): stop asking for more on this connection. What is subscribed keeps ticking;
    everything else comes from REST."""
    with _lock:
        _full["reached"] = True


def is_full():
    with _lock:
        return _full["reached"]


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
            _futures.add(int(future[1]))
    except Exception:  # noqa: BLE001 - the index alone is still useful
        pass
    return items
