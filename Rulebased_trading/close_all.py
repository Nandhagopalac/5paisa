"""Watch positions and pending orders; press ANY key to cancel pending/AMO orders and close all positions.

    python -m Rulebased_trading.close_all              # LIVE: no confirmation
    python -m Rulebased_trading.close_all --practice   # shows what it would send; sends and cancels nothing

On a key press:
  1. reads the positions and the order book again (never trades on the old screen)
  2. cancels every pending F&O order, AMO included, even when nothing is open (plus pending orders on
     any open contract). An order without an exchange order id cannot be cancelled here: it is reported
  3. if anything was pending, reads positions and orders again (an order may just have filled)
  4. sends all closing market orders at the same time
  5. keeps watching, so you can see what is really still open
Only contracts with a non-zero net quantity are closed. Every key press acts at once; a contract whose closing order was
just sent (and did not fail) is not sold a second time while the positions list catches up.
"""
import argparse
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import requests

# your existing login and close-order code is reused from Order/market, which is not changed
sys.path.append(str(Path(__file__).resolve().parents[1] / "Order" / "market"))
import Close_position as base  # noqa: E402

POLL_SECONDS = 0.5         # how often positions are read
BOOK_SECONDS = 2.0         # how often the order book is read for the screen
KEY_POLL_SECONDS = 0.002   # how often the keyboard is checked
STALE_SECONDS = 3.0        # screen warns when the last good read is older than this
COOLDOWN_SECONDS = 10.0    # a contract just closed is not sold again unless its closing order failed: positions may lag
FAILED_WORDS = ("reject", "cancel", "expire")
RECENT = {}                # scrip code -> {"at": time, "quantity": net quantity that was closed, "remote": our order id}
READ_TIMEOUT, SEND_TIMEOUT = 4, 10
DONE_WORDS = ("cancel", "reject", "fully executed", "complete", "expire")


class Broker:
    """The few 5paisa calls needed, with time limits and one connection per thread."""

    def __init__(self):
        client, self.key, self.token = base.authenticated_client()
        self.client_code = client.client_code
        self.headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.token}",
                        "5Paisa-API-Uid": client.APIUID}
        self.routes = {"positions": client.POSITIONS_ROUTE, "orders": client.ORDER_BOOK_ROUTE,
                       "cancel": client.ORDER_CANCEL_ROUTE, "place": base.URL}
        self.local = threading.local()

    def _post(self, route, body, timeout):
        if not hasattr(self.local, "session"):
            self.local.session = requests.Session()
        response = self.local.session.post(self.routes[route], headers=self.headers, timeout=timeout,
                                           json={"head": {"key": self.key}, "body": body})
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict) or not isinstance(result.get("body"), dict):
            raise RuntimeError(f"unexpected {route} response")
        return result.get("head") or {}, result["body"]

    def _list(self, route, key):
        _, body = self._post(route, {"ClientCode": self.client_code}, READ_TIMEOUT)
        rows = body.get(key)
        if not isinstance(rows, list):  # never read an error as "nothing open"
            raise RuntimeError(body.get("Message") or f"no {key} in the response")
        return rows

    def positions(self):
        return base.open_positions(self._list("positions", "NetPositionDetail"))

    def orders(self):
        return self._list("orders", "OrderBookDetail")

    def cancel(self, order_id):
        _, body = self._post("cancel", {"ClientCode": self.client_code, "ExchOrderID": order_id}, SEND_TIMEOUT)
        return str(body.get("Status")) in ("0", "200"), str(body.get("Message") or "")

    def place(self, order):
        head, body = self._post("place", order, SEND_TIMEOUT)
        ok = head.get("status") == "0" and body.get("Status") == 0
        return ok, str(body.get("Message") or head.get("statusDescription") or "")


def is_amo(order):
    flag = str(order.get("AfterHours") or order.get("AHPlaced") or "").strip().upper()
    return flag in ("Y", "YES", "TRUE", "1") or "amo" in str(order.get("OrderStatus") or "").lower()


def pending_orders(book):
    """Orders that can still execute."""
    result = []
    for order in book:
        status = str(order.get("OrderStatus") or "").lower()
        if any(word in status for word in DONE_WORDS):
            continue
        try:
            quantity = float(order.get("PendingQty") or 0)
        except (TypeError, ValueError):
            quantity = 1  # unknown: treat as pending
        if quantity > 0 or is_amo(order):
            result.append(order)
    return result


def targets(book, positions):
    """Pending orders a key press cancels: all F&O orders, and any order on an open contract."""
    codes = {str(p["ScripCode"]) for p, _ in positions}
    return [o for o in pending_orders(book)
            if str(o.get("ExchType") or "").upper() == "D" or str(o.get("ScripCode")) in codes]


def order_id(order):
    value = str(order.get("ExchOrderID") or order.get("ExchangeOrderID") or "").strip()
    return "" if value == "0" else value


def label(order):
    side = {"B": "BUY", "S": "SELL"}.get(str(order.get("BuySell") or "").upper(), order.get("BuySell") or "")
    return (f"{order.get('ScripName') or order.get('ScripCode')} {side} qty {order.get('Qty') or order.get('PendingQty')}"
            f" [{order.get('OrderStatus') or '?'}]{' AMO' if is_amo(order) else ''}")


def broker_id(order):
    return order.get("BrokerOrderId") or order.get("BrokerOrderID") or "-"


def read_both(broker):
    """(positions, order book or None, order book problem). Raises if positions cannot be read."""
    with ThreadPoolExecutor(2) as pool:
        positions, book = pool.submit(broker.positions), pool.submit(broker.orders)
        try:
            orders, problem = book.result(), ""
        except Exception as error:  # noqa: BLE001
            orders, problem = None, str(error)
        return positions.result(), orders, problem


def read_retry(broker, tries=3):
    for attempt in range(tries):
        try:
            return broker.positions()
        except Exception:  # noqa: BLE001  (reading is safe to repeat)
            if attempt == tries - 1:
                raise
            time.sleep(0.2)


def closing_state(scrip, quantity, book, recent, now=None):
    """"" when this contract may be closed now. Otherwise why not: a closing order for the same quantity was sent a moment
    ago and the positions list may not show it yet. Only a closing order that is rejected / cancelled / expired in the order
    book is sent again at once, so every key press acts but one position is never sold twice."""
    now = time.monotonic() if now is None else now
    last = recent.get(str(scrip))
    if not last or last["quantity"] != quantity or now - last["at"] > COOLDOWN_SECONDS:
        return ""
    if book is None:
        return "the order book cannot be read, so it is not known whether the closing order failed"
    mine = [o for o in book if str(o.get("RemoteOrderID") or "") == last["remote"]]
    if not mine:
        return "the closing order is not in the order book yet"
    status = str(mine[0].get("OrderStatus") or "").lower()
    if any(word in status for word in FAILED_WORDS):
        return ""
    return f"the closing order was sent and is '{mine[0].get('OrderStatus') or 'in progress'}' - the positions list has not caught up"


def close_all(broker, practice=False, say=print, recent=None):
    """Close every open position. Returns the number of closing orders sent."""
    started = time.perf_counter()
    try:
        positions, book, book_problem = read_both(broker)
    except Exception as error:  # noqa: BLE001
        say(f"NOT CLOSED: could not read positions ({error}). Use the 5paisa app NOW.")
        return 0
    waiting = targets(book or [], positions)
    if not positions and not waiting:
        if book is None:
            say(f"No open position, but the order book is not readable ({book_problem}). "
                "Check pending and AMO orders in the 5paisa app.")
        else:
            say("No open position and no pending F&O order. Nothing was sent or cancelled.")
        return 0
    warnings = []
    if book is None:
        warnings.append(f"Order book not readable ({book_problem}): pending orders were NOT cancelled. "
                        "Check and cancel them in the 5paisa app.")
    if practice:
        for order in waiting:
            if order_id(order):
                say(f"PRACTICE: would cancel {label(order)} #{order_id(order)}")
            else:
                say(f"PRACTICE: CANNOT cancel here (no exchange order id): {label(order)} "
                    f"- broker order id {broker_id(order)}")
        for position, quantity in positions:
            say(f"PRACTICE: would send MARKET close: {base.describe(position, quantity)}")
        return 0

    if waiting:
        for order in waiting:  # one at a time; each takes one short request
            identifier = order_id(order)
            if not identifier:
                say(f"NOT CANCELLED: {label(order)} has no exchange order id (broker order id "
                    f"{broker_id(order)}). CANCEL IT IN THE 5PAISA APP.")
                continue
            try:
                ok, message = broker.cancel(identifier)
            except Exception as error:  # noqa: BLE001
                ok, message = False, str(error)
            say(f"Cancel {label(order)} #{identifier}: {'requested' if ok else 'FAILED ' + message}")
        before = positions
        try:
            positions = read_retry(broker)  # an order may have filled while we were cancelling
        except Exception as error:  # noqa: BLE001
            say(f"NOT CLOSED: could not re-read positions after cancelling ({error}).\n"
                "!! Your stop orders may now be cancelled. CLOSE IN THE 5PAISA APP NOW.")
            return 0
        try:
            left = targets(broker.orders(), before + positions)
            if left:
                warnings.append(f"{len(left)} order(s) STILL PENDING. Cancel them in the 5paisa app now: "
                                "they could execute later and open a position.\n   "
                                + "\n   ".join(label(order) for order in left))
            else:
                say("Checked: no pending F&O order is left.")
        except Exception as error:  # noqa: BLE001
            warnings.append(f"Could not confirm the cancellations ({error}). Check pending orders in the app.")
        if not positions:
            say("No open position. No closing order was sent.")
            for warning in warnings:
                say(f"!! {warning}")
            return 0

    recent = RECENT if recent is None else recent
    stamp = int(time.time() * 1000)
    jobs = []
    for index, (position, quantity) in enumerate(positions):
        wait = closing_state(position["ScripCode"], quantity, book, recent)
        if wait:
            say(f"{base.describe(position, quantity)}\n    -> NOT sent again: {wait}.")
            continue
        order = base.close_order_body(position, quantity)
        order["RemoteOrderID"] = f"ca{stamp}{index}"
        recent[str(position["ScripCode"])] = {"at": time.monotonic(), "quantity": quantity, "remote": order["RemoteOrderID"]}
        jobs.append((base.describe(position, quantity), order))
    if not jobs:
        return 0
    handed_over = (time.perf_counter() - started) * 1000

    def send(job):
        try:
            ok, message = broker.place(job[1])
            return job[0], "ACCEPTED" if ok else f"REJECTED: {message}"
        except Exception as error:  # noqa: BLE001  (may still have reached the exchange: no retry)
            return job[0], f"UNCLEAR ({error}) - check the order book before pressing again"

    with ThreadPoolExecutor(min(len(jobs), 10)) as pool:
        for name, outcome in pool.map(send, jobs):
            say(f"{name}\n    -> {outcome}")
    say(f"Sending started {handed_over:.0f} ms after the key; all replies after "
        f"{(time.perf_counter() - started) * 1000:.0f} ms. ACCEPTED is not the same as filled.")
    for warning in warnings:
        say(f"!! {warning}")
    return len(jobs)


class Watcher(threading.Thread):
    """Reads positions in the background so the keyboard is never waiting for the internet."""

    def __init__(self, broker):
        super().__init__(daemon=True)
        self.broker, self.positions, self.error, self.read_at = broker, None, "", 0.0
        self.book, self.book_error = None, ""

    def watch_orders(self):
        while True:
            try:
                self.book, self.book_error = self.broker.orders(), ""
            except Exception as error:  # noqa: BLE001
                self.book, self.book_error = None, str(error)
            time.sleep(BOOK_SECONDS)

    def run(self):
        threading.Thread(target=self.watch_orders, daemon=True).start()
        while True:
            started = time.monotonic()
            try:
                self.positions, self.error, self.read_at = self.broker.positions(), "", time.monotonic()
            except Exception as error:  # noqa: BLE001
                self.error = str(error)
            time.sleep(max(0.0, POLL_SECONDS - (time.monotonic() - started)))


def screen_text(positions, error, age, book=None, book_error=""):
    """What the watcher shows (without the clock, so it is redrawn only when something changes)."""
    if positions is None:
        return f"Waiting for positions... {error}"
    lines = []
    if error or age > STALE_SECONDS:
        lines.append(f"!! OLD DATA - last good read is more than {STALE_SECONDS:.0f}s old. {error}")
    if not positions:
        lines.append("No open position.")
    for position, quantity in positions:
        profit = position.get("MTOM")
        extra = f" | LTP {position.get('LTP', '-')}" + (f" | MTM {profit}" if profit not in (None, "") else "")
        lines.append(base.describe(position, quantity) + extra)
    waiting = targets(book or [], positions)
    for order in waiting:
        note = "" if order_id(order) else "  (no exchange id: cancel it in the 5paisa app)"
        lines.append(f"PENDING: {label(order)}{note}")
    if book_error:
        lines.append(f"!! Pending and AMO orders unknown: {book_error}")
    elif book is None:
        lines.append("Reading pending orders...")
    elif not waiting:
        lines.append("No pending F&O order.")
    if positions or waiting:
        lines.append(f">>> {len(positions)} OPEN, {len(waiting)} PENDING - press ANY key to cancel "
                     "pending orders and close ALL at market <<<")
    return "\n".join(lines)


def read_key(console):
    """True if any key was pressed; empties the buffer."""
    pressed = False
    while console.kbhit():
        console.getwch()
        pressed = True
    return pressed


def run(broker, console, practice):
    watcher = Watcher(broker)
    watcher.start()
    shown = None
    read_key(console)  # forget keys typed during start-up
    while True:
        if read_key(console):
            print(f"\n--- key pressed {datetime.now():%H:%M:%S} ---")
            close_all(broker, practice)
            read_key(console)  # presses made while closing are thrown away
            shown = None
            time.sleep(0.2)    # a held key repeats at most a few times a second, and each press re-reads everything
        age = time.monotonic() - watcher.read_at
        text = screen_text(watcher.positions, watcher.error, age, watcher.book, watcher.book_error)
        if text != shown:
            shown = text
            print(f"\n[{datetime.now():%H:%M:%S}]\n{text}")
        time.sleep(KEY_POLL_SECONDS)


def single_instance():
    """Only one live closer at a time, so two windows cannot both close the same position."""
    import msvcrt
    path = base.PROJECT_ROOT / "data" / "history" / "close_all.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+")
    try:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        raise SystemExit("Another close-all window is already running.")
    return handle  # keep it open


def main():
    parser = argparse.ArgumentParser(description="Press any key to close all open positions.")
    parser.add_argument("--practice", action="store_true", help="send and cancel nothing")
    args = parser.parse_args()
    import msvcrt
    lock = None if args.practice else single_instance()
    try:
        broker = Broker()
        print("CLOSE ALL · " + ("PRACTICE (nothing is sent or cancelled)" if args.practice else
                                "LIVE - ANY KEY sends real market orders, no confirmation"))
        print("Reads positions every 0.5s. Ctrl+C stops. Do not click inside this window (it can pause).")
        run(broker, msvcrt, args.practice)
    except KeyboardInterrupt:
        print("\nStopped. Nothing is being watched now.")
    except Exception as error:  # noqa: BLE001
        raise SystemExit(f"Cannot start or continue: {error}")
    finally:
        if lock:
            lock.close()


if __name__ == "__main__":
    main()
