"""Stop loss, trailing stop and profit target for the BSE Sensex options you hold on Zerodha Kite. It runs inside the BSE trader
window (kite/bse/auto.py starts it) and reads its settings from the blue BSE box of the Trading Rules page (bse_rules.json) on EVERY
cycle, so a change there is used within a second. Everything is in option-price points: Stop loss ON, stop points, profit target
(0 = none), trailing ON.

Every cycle (about 1 s, and at once after the BSE trader sends an entry) for every long SENSEX option position:
  1. PROTECT   no stop yet -> a SELL stop-loss LIMIT order is placed: trigger = entry - stop points, limit = trigger - 2.
               It rests at the exchange, so it still works if this PC or the internet stops.
  2. TRAIL     with trailing ON the trigger follows the highest price up (always "stop points" behind it) and is MODIFIED at the
               exchange. It never moves down.
  3. TARGET    the option is "profit target" points above the entry: stop cancelled, position sold at market.
  4. GAP       the price stays below the stop's limit for 5 seconds (the stop cannot fill): stop cancelled, sold at market.
  5. CLEAN UP  a stop of ours with no position behind it is cancelled, so it can never open a short position.
Only the orders it placed itself (tag "kitesl") are changed. A stop that cannot be placed is retried 3 times and then shown loudly.
A market sell is sent once and never retried; an unclear answer says CHECK the Kite order book. Nothing happens while Stop loss is OFF.
(NIFTY is not covered: it needs its own stop rules.)"""
import re
import sys
import threading
import time
from datetime import datetime, timedelta, timezone

from pathlib import Path

from kite import client, console
from NiceGUI_app import bse_rules

INDIA = timezone(timedelta(hours=5, minutes=30))
TAG = "kitesl"
EXIT_SECONDS = 5          # price below the stop limit this long: sell at market
OPTION = re.compile(r"^SENSEX\d.*(CE|PE)$")
GAP_POINTS = 2             # the stop LIMIT price is this many points below the trigger
LOCK_FILE = Path(__file__).resolve().parents[1] / "data" / "history" / "kite_stoploss.lock"
LATCH = Path(__file__).resolve().parents[1] / "data" / "history" / "bse_max_loss_hit.json"   # written when the day's loss limit is hit
PROFIT_LATCH = LATCH.with_name("bse_max_profit_hit.json")                                      # ... or the day's profit target
_LOCK = []
FINAL = ("COMPLETE", "CANCELLED", "REJECTED")
TICK = 0.05
MAX_TRIES = 3
CYCLE_SECONDS = 1.0
LOSS_LOOP_SECONDS = 0.2   # between two looks at the day's loss (each look is one call to Kite)


def tick(value):
    return round(round(float(value) / TICK) * TICK, 2)


def number(value, default=0.0):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def load_settings():
    """The stop-loss part of the blue BSE box of the Trading Rules page, as a dict."""
    s = bse_rules.load()
    return {"sl_enabled": s["sl_enabled"], "sl_points": s["sl_points"], "sl_gap": GAP_POINTS, "sl_target": s["sl_target"],
            "sl_trail": s["sl_trail"], "max_loss": s["max_loss"], "max_profit": s["max_profit"]}


def position_pnl(position):
    """Booked + open profit/loss of one position in rupees: Kite's own "pnl" when it is given, else worked out from the values."""
    if position.get("pnl") is not None:
        return number(position.get("pnl"))
    qty, last = number(position.get("quantity")), number(position.get("last_price"))
    if "buy_value" in position and "sell_value" in position:
        return number(position["sell_value"]) - number(position["buy_value"]) + qty * last
    return qty * (last - number(position.get("average_price"))) if last else 0.0


def write_latch(day, pnl, limit, at, path=LATCH):
    import json
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps({"day": day, "pnl": round(pnl, 2), "limit": limit, "at": at}), encoding="utf-8")


def loss_latch(day, limit, path=LATCH):
    """The record of today's loss-limit hit, or None. It counts while the limit on the page is still that one or lower;
    a higher limit (or 0 = off) on the page lets trading go on."""
    import json
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if data.get("day") == day and limit and 0 < limit <= number(data.get("limit")) else None


def day_stop(day, cfg, loss_path=LATCH, profit_path=None):
    """The record of today's loss-limit or profit-target hit (with "kind"), or None: no new entry may be made while it exists."""
    profit_path = profit_path or Path(loss_path).with_name("bse_max_profit_hit.json")
    hit = loss_latch(day, cfg.get("max_loss", 0), loss_path)
    if hit:
        return dict(hit, kind="loss")
    hit = loss_latch(day, cfg.get("max_profit", 0), profit_path)
    return dict(hit, kind="profit") if hit else None


def try_lock(path=LOCK_FILE):
    """True when this program got the stop-loss lock (a lock on a file: the system drops it when the program ends, however it ends).
    Two watchers would place two stops for one position, so only one may work; the other keeps asking and takes over."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    handle = open(path, "a+")
    try:
        if sys.platform.startswith("win"):
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return False
    _LOCK.append(handle)
    return True


def stop_levels(entry, high, cfg):
    """(trigger, limit) of the stop for this entry and highest price so far (with trailing it follows the high)."""
    trigger = (high if cfg["sl_trail"] else entry) - cfg["sl_points"]
    trigger = max(tick(trigger), TICK)
    return trigger, max(tick(trigger - cfg["sl_gap"]), TICK)


def is_open(order):
    return str(order.get("status", "")).upper() not in FINAL


def is_ours(order):
    return order.get("tag") == TAG or TAG in (order.get("tags") or [])


def pending_qty(order):
    return int(number(order.get("pending_quantity", order.get("quantity"))))


class StopWatcher:
    def __init__(self, kite, loader=load_settings, say=console.say, practice=False, clock=time.monotonic, latch_path=LATCH):
        self.kite, self.loader, self.say, self.practice, self.clock = kite, loader, say, practice, clock
        self.latch_path = latch_path
        self.loss_lock = threading.Lock()
        self.loss_sold = {}        # tradingsymbol -> time of the one market sell sent because of the loss limit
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
        try:
            cfg = self.loader()
        except (OSError, ValueError) as error:
            self.note(f"rules file unreadable ({error}): nothing is placed or changed")
            return
        if (cfg.get("max_loss") or cfg.get("max_profit")) and "09:15" <= f"{now:%H:%M}" <= "15:30" and self._loss_guard(cfg, now):
            return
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

    def _loss_guard(self, cfg, now):
        """The daily loss limit, whatever the stop-loss switch says. True = the limit is hit (everything is closed / being closed).
        It closes with kite.close_all: orders and positions read together, every cancel and every market sell in ONE batch."""
        with self.loss_lock:
            return self._loss_guard_locked(cfg, now)

    def _loss_guard_locked(self, cfg, now):
        from kite import close_all
        loss, profit, day = cfg.get("max_loss", 0), cfg.get("max_profit", 0), f"{now:%Y-%m-%d}"
        profit_path = Path(self.latch_path).with_name("bse_max_profit_hit.json")
        try:
            everything = [p for p in self.kite.positions()
                          if p.get("exchange") == "BFO" and OPTION.match(str(p.get("tradingsymbol", "")))]
        except client.KiteError as error:
            self.note(f"!! cannot read Kite to check the daily loss limit / profit target ({error})")
            return bool(day_stop(day, cfg, self.latch_path, profit_path))
        hit = day_stop(day, cfg, self.latch_path, profit_path)
        if not hit:
            pnl = sum(position_pnl(p) for p in everything)
            if loss and pnl <= -loss:
                kind, limit, path, title = "loss", loss, self.latch_path, f"DAILY LOSS LIMIT HIT: {pnl:+,.0f} Rs (limit -{loss:,})"
            elif profit and pnl >= profit:
                kind, limit, path, title = "profit", profit, profit_path, f"DAILY PROFIT TARGET HIT: {pnl:+,.0f} Rs (target +{profit:,})"
            else:
                return False
            hit = {"pnl": pnl, "limit": limit, "at": f"{now:%H:%M:%S}", "kind": kind}
            self.say(f"\n{now:%H:%M:%S}  !! {title} · closing ALL Sensex option positions at market NOW, no new entry today\n")
            if not self.practice:
                write_latch(day, pnl, limit, f"{now:%H:%M:%S}", path)
        name = "loss limit" if hit.get("kind") == "loss" else "profit target"
        open_now = [p for p in everything if int(number(p.get("quantity"))) != 0]
        if not open_now:
            self.note(f"daily {name} hit at {hit['at']} ({number(hit['pnl']):+,.0f} Rs): every position is closed, no new entry today")
            return True
        fresh = [p for p in open_now if p["tradingsymbol"] not in self.loss_sold]
        for position in open_now:
            symbol = position["tradingsymbol"]
            if symbol in self.loss_sold and self.clock() - self.loss_sold[symbol] > 60:
                self.note(f"!! {symbol} is STILL OPEN after the market sell: CLOSE IT BY HAND in Kite")
        if fresh:
            for position in fresh:
                self.loss_sold[position["tradingsymbol"]] = self.clock()   # sent once per position, never again
            if self.practice:
                self.note("PRACTICE: would close every Sensex option position and cancel its orders at market now")
            else:
                close_all.close_all(self.kite, out=self.say, only=lambda exchange, symbol:
                                    exchange in ("BFO", None, "") and bool(OPTION.match(str(symbol or ""))))
        return True

    @staticmethod
    def _is_sensex_long(position):
        return (position.get("exchange") == "BFO" and bool(OPTION.match(str(position.get("tradingsymbol", ""))))
                and int(number(position.get("quantity"))) > 0)

    def _protect(self, position, orders, cfg):
        symbol, product, exchange = position["tradingsymbol"], position.get("product") or "NRML", position.get("exchange")
        qty, entry = int(number(position["quantity"])), number(position["average_price"])
        st = self.state.setdefault(symbol, {"high": entry, "below": None, "tries": 0, "exited": None, "qty": qty})
        if st["qty"] != qty:      # more bought (or part sold): start the retries again
            st["qty"], st["tries"] = qty, 0
        try:
            ltp = self.kite.ltp(symbol, exchange)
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
        if cfg["sl_target"] and ltp >= entry + cfg["sl_target"]:
            return self._exit(symbol, exchange, product, mine, st, f"target +{cfg['sl_target']} reached")
        if ltp <= limit:
            st["below"] = st["below"] if st["below"] is not None else self.clock()
            if self.clock() - st["below"] >= EXIT_SECONDS:
                return self._exit(symbol, exchange, product, mine, st, f"price below the stop limit {limit:.2f} for {EXIT_SECONDS} s")
        else:
            st["below"] = None
        # protect / trail
        if not mine:
            others = sum(pending_qty(o) for o in sells)
            if others >= qty:
                self.note(f"{head} · covered by a sell order that is not ours, left alone")
            elif ltp <= trigger + TICK:
                self.note(f"{head} · price is already at the stop {trigger:.2f}: waiting for the {EXIT_SECONDS} s market exit")
            elif st["tries"] >= MAX_TRIES:
                self.note(f"!! {head} · STOP NOT PLACED after {MAX_TRIES} tries: PROTECT IT BY HAND")
            else:
                self._place(symbol, exchange, qty, trigger, limit, product, st, head)
            return
        covered = sum(pending_qty(o) for o in mine)
        if len(mine) > 1 or covered != qty:
            for order in mine:
                self._cancel(order, "its size does not match the position")
            if ltp > trigger + TICK:
                self._place(symbol, exchange, qty, trigger, limit, product, st, head)
            return
        order = mine[0]
        current = number(order.get("trigger_price"))
        # the stop only moves up with the price; but when YOU change a stop/trail setting on the page it follows the new
        # value (up or down). After a restart nothing is known about the old settings, so an existing stop is never lowered.
        key = tuple(cfg[k] for k in ("sl_points", "sl_gap", "sl_trail"))
        changed = st.get("key") not in (None, key)
        st["key"] = key
        differs = abs(trigger - current) > 0.001 or abs(limit - number(order.get("price"))) > 0.001
        if (trigger > current + 0.001 or (changed and differs)) and trigger < ltp - TICK:
            self._modify(order, trigger, limit, head)
        else:
            self.note(f"{head} · stop {current:.2f} (limit {number(order.get('price')):.2f}) · target "
                      + (f"{entry + cfg['sl_target']:.2f}" if cfg["sl_target"] else "off"))

    # --- the only places that send something ---------------------------------------------------------------------------
    def _place(self, symbol, exchange, qty, trigger, limit, product, st, head):
        if self.practice:
            self.note(f"{head} · PRACTICE: would place SELL stop {qty} qty trigger {trigger:.2f} limit {limit:.2f}")
            return
        try:
            order_id = self.kite.place_order(symbol, qty, "SL", price=limit, trigger=trigger, side="SELL", tag=TAG,
                                             exchange=exchange, product=product)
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

    def _exit(self, symbol, exchange, product, mine, st, why, others=0):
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
                       if p.get("tradingsymbol") == symbol and p.get("exchange") == exchange)
        except client.KiteError as error:
            self.note(f"!! {symbol}: could not check the position before the market sell ({error}) · CHECK the Kite order book")
            return
        left -= others      # a sell order that is not ours already covers part of it: never sell twice (it would open a short)
        if left <= 0:
            self.note(f"{symbol}: position already closed or covered by another sell order ({why})")
            return
        try:
            order_id = self.kite.place_order(symbol, left, "MARKET", side="SELL", tag=TAG + "x", exchange=exchange, product=product)
            self.note(f"{symbol}: MARKET SELL {left} qty sent ({why}) · id {order_id}")
        except client.KiteError as error:
            self.note(f"!! {symbol}: MARKET SELL FAILED or unclear ({error}) · CHECK the Kite order book")

    # --- the loop ------------------------------------------------------------------------------------------------------
    def run_forever(self):
        while not try_lock():     # another trader window runs the watcher: wait, and take over if it ends
            time.sleep(2.0)
        while True:
            try:
                self.cycle()
            except Exception as error:  # noqa: BLE001 - one bad cycle must not stop the protection
                self.note(f"!! stop-loss cycle failed ({error}); trying again")
            self.wake.wait(CYCLE_SECONDS)
            self.wake.clear()

    def loss_loop(self):
        """Watches the day's loss on its own, back to back (no 1 s wait, and not held up by the stop-loss work)."""
        while not _LOCK:          # only the copy that holds the stop-loss lock watches
            time.sleep(0.5)
        while True:
            try:
                now = datetime.now(INDIA)
                cfg = self.loader()
                if (cfg.get("max_loss") or cfg.get("max_profit")) and "09:15" <= f"{now:%H:%M}" <= "15:30":
                    self._loss_guard(cfg, now)
            except Exception as error:  # noqa: BLE001 - one bad look must not stop the watching
                self.note(f"!! loss-limit check failed ({error}); trying again")
            time.sleep(LOSS_LOOP_SECONDS)

    def start(self):
        threading.Thread(target=self.run_forever, daemon=True, name="kite-stoploss").start()
        threading.Thread(target=self.loss_loop, daemon=True, name="kite-maxloss").start()
