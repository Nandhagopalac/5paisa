"""Stop loss, trailing stop and profit target for the BSE Sensex options bought on Zerodha Kite. It runs inside the BSE trader
window (kite/bse/auto.py starts it) and reads its settings from the Trading Rules page (blue box) on EVERY cycle, so a change there
is used within a second. Everything is in option-price points.

Every cycle (about 1 s, and at once after the trader sends an entry) for every long SENSEX option position:
  1. PROTECT   no stop yet -> a SELL stop-loss LIMIT order is placed: trigger = entry - sl_points, limit = trigger - sl_gap.
               It rests at the exchange, so it still works if this PC or the internet stops.
  2. TRAIL     with trailing on, once the price is trail_start points above the entry the trigger follows the highest price up
               (always trail_points behind it) and is MODIFIED at the exchange. It never moves down.
  3. TARGET    the option is target_points above the entry: stop cancelled, position sold at market.
  4. GAP       the price stays below the stop's limit for exit_seconds (the stop cannot fill): stop cancelled, sold at market.
  5. CLEAN UP  a stop of ours with no position behind it is cancelled, so it can never open a short position.
Only the orders it placed itself (tag "bsesl") are changed. Positions from other products or other instruments are never touched.
A stop that cannot be placed is retried 3 times and then shown loudly. A market sell is sent once and never retried; an unclear
answer says CHECK the Kite order book. Nothing happens while "Stop loss" is OFF on the Trading Rules page."""
import threading
import time
from datetime import datetime, timedelta, timezone

from kite import client
from NiceGUI_app import bse_rules

INDIA = timezone(timedelta(hours=5, minutes=30))
TAG = "bsesl"
FINAL = ("COMPLETE", "CANCELLED", "REJECTED")
TICK = 0.05
MAX_TRIES = 3
CYCLE_SECONDS = 1.0


def tick(value):
    return round(round(float(value) / TICK) * TICK, 2)


def number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def stop_levels(entry, high, cfg):
    """(trigger, limit) of the stop for this entry and highest price so far."""
    trigger = entry - cfg["sl_points"]
    if cfg["use_trail"] and high - entry >= cfg["trail_start"]:
        trigger = max(trigger, high - cfg["trail_points"])
    trigger = max(tick(trigger), TICK)
    return trigger, max(tick(trigger - cfg["sl_gap"]), TICK)


def is_open(order):
    return str(order.get("status", "")).upper() not in FINAL


def is_ours(order):
    return order.get("tag") == TAG or TAG in (order.get("tags") or [])


def pending_qty(order):
    return int(number(order.get("pending_quantity", order.get("quantity"))))


class StopWatcher:
    def __init__(self, kite, loader=bse_rules.load, say=print, practice=False, clock=time.monotonic):
        self.kite, self.loader, self.say, self.practice, self.clock = kite, loader, say, practice, clock
        self.state = {}            # tradingsymbol -> {"high", "below", "tries", "exited"}
        self.wake = threading.Event()
        self.last_line = ""
        self.supported = None      # None: not checked yet, True / False once checked

    def note(self, text):
        if text != self.last_line:
            self.last_line = text
            self.say(f"{datetime.now(INDIA):%H:%M:%S}  STOP  {text}")

    # --- one pass ----------------------------------------------------------------------------------------------------
    def cycle(self, now=None):
        now = now or datetime.now(INDIA)
        cfg = self.loader()
        if not cfg["sl_enabled"]:
            self.note("stop loss is OFF (Trading Rules page): nothing is placed or changed")
            return
        if not ("09:15" <= f"{now:%H:%M}" <= "15:30"):
            return
        if self.supported is None:
            problem = self.kite.check_stop_support()
            self.supported = problem is None
            if problem:
                self.say(f"\n!! STOP LOSS CANNOT WORK: {problem}\n!! No stop will be placed. Send this text to Claude.\n")
        if not self.supported:
            return
        try:
            positions = [p for p in self.kite.positions() if self._is_sensex_long(p)]
            orders = self.kite.orders()
        except client.KiteError as error:
            self.note(f"cannot read Kite ({error})")
            return
        held = {p["tradingsymbol"] for p in positions}
        for order in orders:      # clean up: a stop of ours with nothing to protect
            if is_open(order) and is_ours(order) and str(order.get("transaction_type")).upper() == "SELL" \
                    and order.get("tradingsymbol") not in held:
                self._cancel(order, "no position behind it any more")
        for symbol in [s for s in self.state if s not in held]:
            del self.state[symbol]
        for position in positions:
            self._protect(position, orders, cfg)
        if not positions:
            self.note("no BSE option position to protect")

    @staticmethod
    def _is_sensex_long(position):
        return (position.get("exchange") == "BFO" and str(position.get("tradingsymbol", "")).startswith("SENSEX")
                and int(number(position.get("quantity"))) > 0)

    def _protect(self, position, orders, cfg):
        symbol, product = position["tradingsymbol"], position.get("product") or "NRML"
        qty, entry = int(number(position["quantity"])), number(position["average_price"])
        st = self.state.setdefault(symbol, {"high": entry, "below": None, "tries": 0, "exited": None, "qty": qty})
        if st["qty"] != qty:      # more bought (or part sold): start the retries again
            st["qty"], st["tries"] = qty, 0
        try:
            ltp = self.kite.ltp(symbol, "BFO")
        except client.KiteError:
            ltp = number(position.get("last_price"))
        if not ltp:
            self.note(f"{symbol}: no price from Kite, waiting")
            return
        st["high"] = max(st["high"], ltp, entry)
        trigger, limit = stop_levels(entry, st["high"], cfg)
        sells = [o for o in orders if is_open(o) and o.get("tradingsymbol") == symbol
                 and str(o.get("transaction_type")).upper() == "SELL"]
        mine = [o for o in sells if is_ours(o)]
        head = f"{symbol} {qty} qty · in {entry:.2f} · now {ltp:.2f} ({ltp - entry:+.2f}) · high {st['high']:.2f}"
        if st["exited"] is not None and self.clock() - st["exited"] < 60:
            self.note(f"{head} · market sell sent, waiting for the position to close")
            return
        # target and gap exits first
        if cfg["target_points"] and ltp >= entry + cfg["target_points"]:
            return self._exit(symbol, product, mine, st, f"target +{cfg['target_points']} reached")
        if ltp <= limit:
            st["below"] = st["below"] if st["below"] is not None else self.clock()
            if cfg["exit_seconds"] and self.clock() - st["below"] >= cfg["exit_seconds"]:
                return self._exit(symbol, product, mine, st, f"price below the stop limit {limit:.2f} for {cfg['exit_seconds']} s")
        else:
            st["below"] = None
        # protect / trail
        if not mine:
            others = sum(pending_qty(o) for o in sells)
            if others >= qty:
                self.note(f"{head} · covered by a sell order that is not ours, left alone")
            elif ltp <= trigger + TICK:
                self.note(f"{head} · price is already at the stop {trigger:.2f}: waiting for the {cfg['exit_seconds']} s market exit")
            elif st["tries"] >= MAX_TRIES:
                self.note(f"!! {head} · STOP NOT PLACED after {MAX_TRIES} tries: PROTECT IT BY HAND")
            else:
                self._place(symbol, qty, trigger, limit, product, st, head)
            return
        covered = sum(pending_qty(o) for o in mine)
        if len(mine) > 1 or covered != qty:
            for order in mine:
                self._cancel(order, "its size does not match the position")
            if ltp > trigger + TICK:
                self._place(symbol, qty, trigger, limit, product, st, head)
            return
        order = mine[0]
        current = number(order.get("trigger_price"))
        # the stop only moves up with the price; but when YOU change a stop/trail setting on the page it follows the new
        # value (up or down). After a restart nothing is known about the old settings, so an existing stop is never lowered.
        key = tuple(cfg[k] for k in ("sl_points", "sl_gap", "use_trail", "trail_start", "trail_points"))
        changed = st.get("key") not in (None, key)
        st["key"] = key
        differs = abs(trigger - current) > 0.001 or abs(limit - number(order.get("price"))) > 0.001
        if (trigger > current + 0.001 or (changed and differs)) and trigger < ltp - TICK:
            self._modify(order, trigger, limit, head)
        else:
            self.note(f"{head} · stop {current:.2f} (limit {number(order.get('price')):.2f}) · target "
                      + (f"{entry + cfg['target_points']:.2f}" if cfg["target_points"] else "off"))

    # --- the only places that send something ---------------------------------------------------------------------------
    def _place(self, symbol, qty, trigger, limit, product, st, head):
        if self.practice:
            self.note(f"{head} · PRACTICE: would place SELL stop {qty} qty trigger {trigger:.2f} limit {limit:.2f}")
            return
        try:
            order_id = self.kite.place_order(symbol, qty, "SL", price=limit, trigger=trigger, side="SELL", tag=TAG,
                                             exchange="BFO", product=product)
            st["tries"] = 0
            self.note(f"{head} · STOP PLACED: SELL {qty} trigger {trigger:.2f} limit {limit:.2f} · id {order_id}")
        except client.KiteError as error:
            st["tries"] += 1
            self.note(f"!! {head} · stop NOT placed ({error}) · try {st['tries']}/{MAX_TRIES}")

    def _modify(self, order, trigger, limit, head):
        if self.practice:
            self.note(f"{head} · PRACTICE: would move the stop to {trigger:.2f} (limit {limit:.2f})")
            return
        try:
            self.kite.modify_stop(order.get("variety") or "regular", order["order_id"], trigger, limit)
            self.note(f"{head} · STOP MOVED UP to {trigger:.2f} (limit {limit:.2f})")
        except client.KiteError as error:
            self.note(f"!! {head} · stop NOT moved ({error})")

    def _cancel(self, order, why):
        if self.practice:
            self.note(f"PRACTICE: would cancel stop {order.get('order_id')} ({why})")
            return
        try:
            self.kite.cancel_order(order.get("variety") or "regular", order["order_id"])
            self.note(f"stop {order.get('order_id')} cancelled ({why})")
        except client.KiteError as error:
            self.note(f"stop {order.get('order_id')} not cancelled ({error})")

    def _exit(self, symbol, product, mine, st, why):
        """Cancel our stop, check the position is still there, sell what is left at market. Sent once, never retried."""
        st["exited"] = self.clock()
        if self.practice:
            self.note(f"{symbol}: PRACTICE: would sell at market ({why})")
            return
        for order in mine:
            try:
                self.kite.cancel_order(order.get("variety") or "regular", order["order_id"])
            except client.KiteError:
                pass      # it may just have triggered: the position check below decides
        try:
            left = sum(int(number(p.get("quantity"))) for p in self.kite.positions()
                       if p.get("tradingsymbol") == symbol and p.get("exchange") == "BFO")
        except client.KiteError as error:
            self.note(f"!! {symbol}: could not check the position before the market sell ({error}) · CHECK the Kite order book")
            return
        if left <= 0:
            self.note(f"{symbol}: position already closed ({why})")
            return
        try:
            order_id = self.kite.place_order(symbol, left, "MARKET", side="SELL", tag=TAG + "x", exchange="BFO", product=product)
            self.note(f"{symbol}: MARKET SELL {left} qty sent ({why}) · id {order_id}")
        except client.KiteError as error:
            self.note(f"!! {symbol}: MARKET SELL FAILED or unclear ({error}) · CHECK the Kite order book")

    # --- the loop ------------------------------------------------------------------------------------------------------
    def run_forever(self):
        while True:
            try:
                self.cycle()
            except Exception as error:  # noqa: BLE001 - one bad cycle must not stop the protection
                self.note(f"!! stop-loss cycle failed ({error}); trying again")
            self.wake.wait(CYCLE_SECONDS)
            self.wake.clear()

    def start(self):
        threading.Thread(target=self.run_forever, daemon=True, name="bse-stoploss").start()
