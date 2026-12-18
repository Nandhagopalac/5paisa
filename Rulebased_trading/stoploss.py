"""Stop-loss watcher: every long option position gets a stop-loss LIMIT sell order, placed as soon as the BUY has filled.

    python -m Rulebased_trading.stoploss              # LIVE: sends and cancels real orders (only while sl_enabled is yes)
    python -m Rulebased_trading.stoploss --practice   # prints what it would send; sends and cancels nothing

For a BUY filled at 260 with sl_points 20 and sl_gap 2: trigger 240, limit price 238 (a SELL stop-loss limit order).
Every cycle (about 1 s) it reads the order book and the positions and does three things:
  1. FAST PATH  a BUY order that filled after this program started gets its stop at once, priced on that order's own fill
                price (the entry value is kept per order id in data/history/stoploss_state.json)
  2. VERIFY     any open long position whose quantity is not covered by pending SELL orders gets a stop for the shortfall
                (price from the position's average buy rate) - this also protects entries made by hand or by script
  3. CLEAN UP   a stop THIS program placed that is still pending after its position is gone is cancelled, so it can never
                open a short position by itself
Only inside market hours, only while sl_enabled is yes (read from entry_rules.csv on every cycle). A stop that cannot be
placed is shown loudly and retried a few times; nothing is ever sold at market by this program.
"""
import argparse
import json
import sys
import time
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from Rulebased_trading import config

ROOT = Path(__file__).resolve().parents[1]
STATE_PATH = ROOT / "data" / "history" / "stoploss_state.json"
CYCLE_SECONDS = 1.0       # 5paisa answers slowly (timeouts) when asked several times a second
FAIL_PAUSE_SECONDS = 3.0  # after a failed read, give the API a moment before asking again
RETRY_SECONDS = 5.0
MAX_TRIES = 3
HEARTBEAT_SECONDS = 30.0
RECENT_SECONDS = 10.0          # a stop sent a moment ago counts as cover while the order book catches up
PREFIX = "sl"                  # RemoteOrderID prefix of the stops this program places
TICK = Decimal("0.05")
DONE_WORDS = ("cancel", "reject", "fully executed", "complete", "expire")
FAILED_WORDS = ("reject", "cancel", "expire")


def _number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _tick(value):
    return (Decimal(str(value)) / TICK).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * TICK


def plan(entry, points, gap):
    """(trigger, limit price) for a long entry, on the 0.05 tick; (None, reason) when no sensible stop exists."""
    if not entry or entry <= 0:
        return None, "entry price unknown"
    trigger = _tick(Decimal(str(entry)) - points)
    price = trigger - gap
    if price < TICK:
        return None, f"entry {entry} is too low for a {points} point stop"
    return (float(trigger), float(price)), ""


def side(order):
    return str(order.get("BuySell") or "").strip().upper()[:1]


def is_fno(order):
    return str(order.get("ExchType") or "").upper() == "D"


def is_final(order):
    return any(word in str(order.get("OrderStatus") or "").lower() for word in DONE_WORDS)


def key_of(order):
    return str(order.get("BrokerOrderId") or order.get("BrokerOrderID") or order.get("ExchOrderID") or "").strip()


def filled_buy(order):
    """(traded quantity, average price) of a BUY F&O order that has (partly) executed, else (0, 0)."""
    if side(order) != "B" or not is_fno(order):
        return 0, 0.0
    status = str(order.get("OrderStatus") or "").lower()
    if "executed" not in status and "complete" not in status:
        return 0, 0.0
    quantity = int(_number(order.get("TradedQty")) or _number(order.get("Qty")))
    price = _number(order.get("AvgRate")) or _number(order.get("AveragePrice")) or _number(order.get("Rate"))
    return quantity, price


def pending_sells(book, scrip, others_only=False):
    """Quantity of SELL orders on this contract that can still execute (any kind: they all cover the position).
    others_only leaves out the stops this program placed."""
    total = 0
    for order in book:
        if others_only and str(order.get("RemoteOrderID") or "").startswith(PREFIX):
            continue
        if side(order) == "S" and str(order.get("ScripCode")) == str(scrip) and not is_final(order):
            total += int(_number(order.get("PendingQty"), _number(order.get("Qty"))))
    return total


def our_pending_stops(book):
    return [o for o in book if str(o.get("RemoteOrderID") or "").startswith(PREFIX) and side(o) == "S" and not is_final(o)]


def body_for(scrip, quantity, trigger, price, intraday, remote):
    return {"Exchange": "N", "ExchangeType": "D", "ScripCode": str(scrip), "Price": f"{price:.2f}",
            "StopLossPrice": f"{trigger:.2f}", "OrderType": "Sell", "Qty": int(quantity), "DisQty": "0",
            "IsIntraday": bool(intraday), "isMTF": False, "iOrderValidity": "0", "AHPlaced": "N",
            "RemoteOrderID": remote, "AlgoID": "0"}


def new_state(day):
    return {"day": day, "known": [], "done": {}, "sent": {}, "started": False}


def load_state(path=STATE_PATH, day=None):
    day = day or datetime.now().date().isoformat()
    try:
        state = json.loads(Path(path).read_text(encoding="utf-8"))
        if state.get("day") == day:
            return state
    except (OSError, ValueError):
        pass
    return new_state(day)


def save_state(state, path=STATE_PATH):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    temp.replace(path)


def _sent_ok(state, key, book, now):
    """"cover": a stop for this key was sent and is alive or too recent to judge; "retry": it failed; "" never sent."""
    record = state["sent"].get(key)
    if not record:
        return ""
    mine = [o for o in book if str(o.get("RemoteOrderID") or "") == record["remote"]]
    if mine:
        failed = any(word in str(mine[0].get("OrderStatus") or "").lower() for word in FAILED_WORDS)
        return "retry" if failed else "cover"
    return "cover" if now - record["at"] <= RECENT_SECONDS else "retry"


def decide(book, positions, state, cfg, now=None, stamp=None):
    """The actions for this cycle: ("place", key, scrip, qty, entry, intraday, why) / ("cancel", exch id, text) / ("warn", text).
    positions is a list of (position dict, net quantity). Pure: it only reads its arguments and updates state."""
    now = time.monotonic() if now is None else now
    stamp = int(time.time() * 1000) if stamp is None else stamp
    actions = []
    if not state["started"]:   # orders already filled at start-up are handled by the position check, never the fast path
        state["known"] = [key_of(o) for o in book if filled_buy(o)[0] and key_of(o)]
        state["started"] = True

    def want(key, scrip, quantity, entry, intraday, why):
        record = state["sent"].get(key)
        tries = record["tries"] if record else 0
        if record and now - record["at"] < RETRY_SECONDS:
            return
        if tries >= MAX_TRIES:
            if not record.get("warned"):
                record["warned"] = True
                actions.append(("warn", f"!! NO STOP-LOSS for {scrip} qty {quantity} after {tries} tries - PLACE IT BY HAND"))
            return
        remote = f"{PREFIX}{stamp}{len(state['sent'])}"
        state["sent"][key] = {"at": now, "remote": remote, "tries": tries + 1, "qty": int(quantity), "scrip": str(scrip),
                              "entry": entry, "warned": bool(record and record.get("warned"))}
        actions.append(("place", key, scrip, quantity, entry, intraday, why, remote))

    net_by_scrip = {str(p["ScripCode"]): quantity for p, quantity in positions}
    # 1. fast path: BUY orders that filled after start-up
    for order in book:
        quantity, entry = filled_buy(order)
        key = key_of(order)
        if not quantity or not key or key in state["known"] or key in state["done"]:
            continue
        scrip = str(order.get("ScripCode"))
        status = _sent_ok(state, f"order{key}", book, now)
        if status == "cover":
            if any(str(o.get("RemoteOrderID") or "") == state["sent"][f"order{key}"]["remote"] for o in book):
                state["done"][key] = state["sent"][f"order{key}"]["remote"]
            continue
        if pending_sells(book, scrip, others_only=True) >= quantity and not status:
            state["done"][key] = "already covered"
            continue
        want(f"order{key}", scrip, quantity, entry, str(order.get("DelvIntra") or "").upper().startswith("I"), f"BUY #{key} filled at {entry}")
    # 2. verify every open long position
    for position, net in positions:
        if net <= 0:
            continue
        scrip = str(position["ScripCode"])
        recent = sum(r["qty"] for k, r in state["sent"].items() if r["scrip"] == scrip
                     and _sent_ok(state, k, book, now) == "cover" and now - r["at"] <= RECENT_SECONDS)
        short = net - pending_sells(book, scrip) - recent
        if short > 0:
            entry = _number(position.get("BuyAvgRate")) or _number(position.get("AvgRate"))
            want(f"position{scrip}", scrip, short, entry, str(position.get("OrderFor") or "").upper() == "I",
                 f"position {position.get('ScripName') or scrip} has {short} of {net} not covered")
    # 3. clean up our own stops that outlived their position
    for order in our_pending_stops(book):
        scrip = str(order.get("ScripCode"))
        if net_by_scrip.get(scrip, 0) <= 0:
            exch = str(order.get("ExchOrderID") or "").strip()
            if exch and exch != "0":
                actions.append(("cancel", exch, f"stop {order.get('ScripName') or scrip} has no position any more"))
    return actions


def run_actions(actions, broker, cfg, state, practice, say=print):
    """Send what decide() asked for. Returns the number of orders placed."""
    placed = 0
    for action in actions:
        if action[0] == "warn":
            say(action[1])
        elif action[0] == "cancel":
            _, exch, why = action
            if practice:
                say(f"PRACTICE: would cancel #{exch} ({why})")
                continue
            try:
                ok, message = broker.cancel(exch)
            except Exception as error:  # noqa: BLE001
                ok, message = False, str(error)
            say(f"Cancel #{exch} ({why}): {'requested' if ok else 'FAILED ' + message}")
        else:
            _, key, scrip, quantity, entry, intraday, why, remote = action
            result, reason = plan(entry, cfg.sl_points, cfg.sl_gap)
            if result is None:
                state["sent"][key]["tries"] = MAX_TRIES
                say(f"!! NO STOP-LOSS for {scrip} qty {quantity}: {reason} - PLACE IT BY HAND")
                continue
            trigger, price = result
            body = body_for(scrip, quantity, trigger, price, intraday, remote)
            text = f"STOP {scrip} SELL qty {quantity}: trigger {trigger:.2f}, limit {price:.2f} ({why})"
            if practice:
                say(f"PRACTICE: would place {text}")
                continue
            started = time.perf_counter()
            try:
                ok, message = broker.place(body)
            except Exception as error:  # noqa: BLE001  (it may have reached the exchange: the book check decides, no blind resend)
                say(f"{text}\n    -> UNCLEAR ({error}); the order book is checked before any retry")
                continue
            ms = (time.perf_counter() - started) * 1000
            if ok:
                placed += 1
                say(f"{text}\n    -> ACCEPTED in {ms:.0f} ms")
            else:
                say(f"{text}\n    -> REJECTED: {message}")
    return placed


def status_text(book, positions, cfg):
    """What the watcher sees right now, in a few plain words (printed when it changes and as a heartbeat)."""
    longs = [(p, net) for p, net in positions if net > 0]
    if not longs:
        return "No open long position - nothing to protect"
    parts = []
    for position, net in longs:
        covered = pending_sells(book, position["ScripCode"])
        name = position.get("ScripName") or position["ScripCode"]
        if covered >= net:
            parts.append(f"{name} long {net}: stop-loss pending ({covered}) OK")
        else:
            parts.append(f"{name} long {net}: stop-loss {covered} of {net} - NOT FULLY COVERED")
    return " | ".join(parts)


def in_hours(moment):
    from Option_chain import synthetic_future as core
    return core.in_market_hours(moment)


def make_broker():
    """Logs in with the saved token only; never asks for a login (a 24/7 window must not wait for typing)."""
    from Rulebased_trading import close_all
    close_all.base.CONFIG  # noqa: B018  (imported for its side effect: sys.path)
    import configparser
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(close_all.base.CONFIG)
    token = parser["5paise_login"].get("access_token", "").strip() if parser.has_section("5paise_login") else ""
    if not close_all.base.token_valid(token):
        raise RuntimeError("the saved login token is missing or expired - log in once (for example start the NiceGUI app or "
                           "Order/market/Place_marketorder.py), then this window carries on by itself")
    return close_all.Broker()


LOCK_PORT = 48123
_LOCK = []


def single_instance():
    """True if this is the only stop-loss watcher on this PC (a local port is the lock; it frees itself on exit).
    Two watchers could place two stops for one position."""
    import socket
    sock = socket.socket()
    try:
        sock.bind(("127.0.0.1", LOCK_PORT))
    except OSError:
        sock.close()
        return False
    _LOCK.append(sock)
    return True


def watch(practice=False, say=print, heartbeat=True):
    """The watcher loop (runs until the program is stopped). say prints one line."""
    state, broker, shown, last_login_try = load_state(), None, "", 0.0
    last_status, last_beat = None, 0.0
    shown_problem, last_problem_say = "", 0.0
    while True:
        moment = datetime.now()
        try:
            cfg = config.load_settings()
        except (OSError, ValueError) as error:
            line = f"{moment:%H:%M:%S} rules file unreadable ({error}) - doing nothing"
            cfg = None
        else:
            line = ""
        if cfg is not None and not cfg.sl_enabled:
            line = f"{moment:%H:%M:%S} stop-loss OFF (sl_enabled is no) - watching only"
        elif cfg is not None and not practice and not in_hours(moment):
            line = f"{moment:%H:%M:%S} market closed - waiting"
        if line:
            if line != shown:
                say(line)
                shown = line
            time.sleep(1.0)
            continue
        if broker is None:
            if time.monotonic() - last_login_try < 30:
                time.sleep(1.0)
                continue
            last_login_try = time.monotonic()
            try:
                broker = make_broker()
                say(f"{moment:%H:%M:%S} logged in with the saved token")
            except Exception as error:  # noqa: BLE001
                text = f"{moment:%H:%M:%S} !! cannot log in: {error}"
                if text != shown:
                    say(text)
                    shown = text
                continue
        try:
            from Rulebased_trading import close_all
            positions, book, problem = close_all.read_both(broker)
            if book is None:
                raise RuntimeError(f"order book not readable ({problem})")
            actions = decide(book, positions, state, cfg)
            run_actions(actions, broker, cfg, state, practice, say=say)
            if actions:
                save_state(state)
            shown = ""
            text = status_text(book, positions, cfg)
            beat = heartbeat and time.monotonic() - last_beat > HEARTBEAT_SECONDS
            if text != last_status or beat:
                tag = "" if text != last_status else " (still watching)"
                say(f"{moment:%H:%M:%S} WATCHING - {text}{tag}")
                last_status, last_beat = text, time.monotonic()
        except Exception as error:  # noqa: BLE001
            slow = "timed out" in str(error) or "Timeout" in str(error)
            problem = ("5paisa did not answer in time (slow connection or busy API) - will keep trying; "
                       if slow else f"read failed: {error} - ") + "stops are NOT being checked right now"
            # say it when it changes, then at most every 30 s (the time in the line must not make every line look "new")
            if problem != shown_problem or time.monotonic() - last_problem_say > HEARTBEAT_SECONDS:
                say(f"{moment:%H:%M:%S} !! {problem}")
                shown_problem, last_problem_say = problem, time.monotonic()
            shown = ""
            if "401" in str(error) or "nauthor" in str(error):
                broker = None
            time.sleep(FAIL_PAUSE_SECONDS)
            continue
        time.sleep(CYCLE_SECONDS)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--practice", action="store_true", help="print only; send and cancel nothing; ignores market hours")
    args = parser.parse_args(argv)
    if not single_instance():
        print("Another stop-loss watcher is already running on this PC (the Auto trader window runs one too).\n"
              "Close this window: two watchers could place two stops for one position.")
        return 1
    print(f"Stop-loss watcher · {'PRACTICE - sends nothing' if args.practice else 'LIVE - REAL STOP ORDERS'}")
    print("Reads entry_rules.csv every cycle: sl_enabled / sl_points / sl_gap. Ctrl+C to stop.\n")
    watch(args.practice)


if __name__ == "__main__":
    sys.exit(main())
