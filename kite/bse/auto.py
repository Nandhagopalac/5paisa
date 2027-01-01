"""Automatic BSE SENSEX option trader on Zerodha Kite. It follows the BSE rules of the Trading Rules page (blue box) and sends
REAL BUY orders by itself - only while the blue "TRADING ON · BSE" switch is ON.

    python -m kite.authentication.login                 (once a day)
    python -m kite.bse.auto              REAL orders
    python -m kite.bse.auto --practice   everything except the order: prints what it would buy

It reads the Sensex prices that the NiceGUI app writes (data/history/live_bse.json, ignored when older than 5 seconds), so the
NiceGUI app must be running with live prices. One entry needs: BSE trading ON, inside the window (and 09:15-15:30), every
switched-on BSE rule passing for the same side for 3 looks in a row, fewer than "max orders" today (a failed order counts),
and the wait since the last entry over. Orders are never retried. It never sells: use kite.close_all to get out."""
import argparse
import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from kite import client, console
from kite import stoploss
from kite.bse import report
from NiceGUI_app import bse_rules
from Rulebased_trading import config, journal

FEED = Path(__file__).resolve().parents[2] / "data" / "history" / "live_bse.json"
STATE = Path(__file__).resolve().parents[2] / "data" / "history" / "bse_orders_today.json"
HISTORY_DIR = Path(__file__).resolve().parents[2] / "data" / "history"
INDIA = timezone(timedelta(hours=5, minutes=30))
MAX_AGE = 5.0          # seconds: older Sensex prices are ignored
LOOKS_IN_A_ROW = 3
_LOCK = []


def single_instance(practice=False, directory=HISTORY_DIR):
    """True when no other BSE trader (of the same kind) is running. A lock on a file: the system drops it the moment the program
    ends, however it ends. (A network port was used before; on some Windows PCs a port can be reserved or blocked, which looked
    like 'already running' when nothing was.)"""
    Path(directory).mkdir(parents=True, exist_ok=True)
    handle = open(Path(directory) / ("bse_trader_practice.lock" if practice else "bse_trader.lock"), "a+")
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
    _LOCK.append(handle)   # keep it open for as long as the program runs
    return True


def read_feed(path=FEED, now=None):
    """(rows, reason). rows is None when the file is missing, old, or not from an open market."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "no live Sensex prices: the NiceGUI app must be running (restarted after the latest update) while the market is open"
    age = (now if now is not None else time.time()) - float(data.get("ts") or 0)
    if age > MAX_AGE or age < -MAX_AGE:
        return None, f"Sensex prices are {age:.0f} s old (NiceGUI app stopped, or market closed)"
    if data.get("note"):
        return None, f"no live Sensex prices - {data['note']}"
    if not data.get("market_open"):
        return None, "market closed"
    return data.get("rows") or None, "no rows"


def load_state(day, path=STATE):
    try:
        saved = json.loads(Path(path).read_text(encoding="utf-8"))
        if saved.get("day") == day:
            return saved
    except (OSError, ValueError):
        pass
    return {"day": day, "count": 0, "last": None}


def save_state(state, path=STATE):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(state), encoding="utf-8")


def pick_contract(instruments, side, spot, cfg, today):
    """(symbol, lot size, strike, expiry) of the Sensex option to buy: spot rounded to 100, itm_points in the money."""
    atm = int(round(spot / 100.0)) * 100
    strike = atm - cfg["itm_points"] if side == "CE" else atm + cfg["itm_points"]
    expiries = client.sensex_expiries(instruments, today)
    if not expiries:
        raise client.KiteError("no upcoming SENSEX expiry in Kite's BFO instrument list")
    symbol, lot = client.sensex_option(instruments, side, strike, expiries[0])
    return symbol, lot, strike, expiries[0]


class Candles:
    """The Sensex price as the trader sees it, one value per minute (the last one seen in that minute), for the current day.
    close(now, n) = the close of the last FINISHED n-minute candle, candles counted from 09:15 like the chart; None when there is
    none yet (the trader was started after that candle ended, or it is the first candle of the day)."""
    START = 9 * 60 + 15

    def __init__(self):
        self.day, self.minutes = None, {}

    def add(self, now, price):
        if self.day != now.date():
            self.day, self.minutes = now.date(), {}
        self.minutes[now.hour * 60 + now.minute] = float(price)

    def close(self, now, n):
        if self.day != now.date():
            return None
        index = (now.hour * 60 + now.minute - self.START) // n
        if index < 1:
            return None
        low, high = self.START + (index - 1) * n, self.START + index * n - 1
        seen = [m for m in self.minutes if low <= m <= high]
        return self.minutes[max(seen)] if seen else None


class BseTrader:
    def __init__(self, kite, instruments, practice=False, feed=FEED, state_path=STATE, rules_loader=None, say=console.say,
                 journal_dir=HISTORY_DIR):
        self.kite, self.instruments, self.practice = kite, instruments, practice
        self.feed, self.state_path, self.say = feed, state_path, say
        self.rules_loader = rules_loader or config.load_settings
        self.journal_dir = journal_dir
        self.streak = (None, 0)
        self.last_line = ""
        self._spot_at, self._spot_last = -999.0, None
        self.candles = Candles()
        self.auto = True
        self.after_order = lambda: None   # called right after an entry is sent (the stop-loss watcher then looks at once)
        self.shown = None      # the settings last printed
        self.listed = None     # the pass/fail picture last printed
        self.color = False
        self.loss_path = Path(state_path).with_name("bse_max_loss_hit.json")   # written by the stop-loss watcher when the day's loss limit is hit

    def _say(self, text):
        if text != self.last_line:    # print only when something changed
            self.last_line = text
            self.say(f"{datetime.now(INDIA):%H:%M:%S}  AUTO {'ON ' if self.auto else 'OFF'}  "
                     f"{'' if text.startswith(('ORDER', 'PRACTICE')) else 'WAIT  '}{text}")

    def _expiry(self, today):
        try:
            return client.sensex_expiries(self.instruments, today)[0]
        except (client.KiteError, IndexError, TypeError):
            return None

    def show_settings(self, cfg, now, title="Settings"):
        self.say(f"\n{title}")
        for line in report.settings_lines(cfg, self._expiry(now.date()), bse_rules.LOT_SIZE, self.auto, self.practice):
            self.say(f"  • {line}")
        self.shown = dict(cfg)

    def _conditions(self, now, cfg, use_bse, rows, why, spot):
        """When the pass/fail picture changes, list every condition once (the same table as the NIFTY trader). Only information."""
        try:
            clock = f"{now:%H:%M}"
            state = load_state(f"{now:%Y-%m-%d}", self.state_path)
            waited = ((now - datetime.fromisoformat(state["last"])).total_seconds() / 60) if state["last"] else None
            gates = [(use_bse, "Automatic entry", "blue BSE switch " + ("ON" if use_bse else "OFF")),
                     ("09:15" <= clock <= "15:30" and cfg["start_at"] <= clock <= cfg["end_at"], "Time window",
                      f"{clock} now, allowed {cfg['start_at']} - {cfg['end_at']}"),
                     (state["count"] < cfg["max_orders"], "Orders today", f"{state['count']} of max {cfg['max_orders']}"),
                     (waited is None or waited >= cfg["wait_minutes"], "Gap since last entry",
                      "no entry yet today" if waited is None else f"{waited:.0f} of {cfg['wait_minutes']} min"),
                     (not stoploss.day_stop(f"{now:%Y-%m-%d}", cfg, self.loss_path), "Daily loss / profit limit",
                      (f"loss -{cfg['max_loss']:,}" if cfg["max_loss"] else "loss off") + " / "
                      + (f"profit +{cfg['max_profit']:,}" if cfg["max_profit"] else "profit off") + ", not hit"),
                     (bool(rows), "Live Sensex prices", "arriving" if rows else why)]
            names = bse_rules.rule_names(cfg, with_spot=True)
            lean = None
            if rows:
                decision = bse_rules.decision(rows, cfg, True, spot, need_spot=True)
                lean = decision["side"]
                gates.append((True, "Direction", f"{decision['side']} (the way the Sensex move est. points)"))
                sides = {s: [(ok, name, str(detail)) for name, (_, ok, detail) in zip(names, decision["checks"][s])]
                         for s in ("CE", "PE")}
            else:
                gates.append((False, "Direction", "unclear, no live Sensex prices"))
                sides = {s: [(False, name, "no data") for name in names] for s in ("CE", "PE")}
            picture = (tuple(g[0] for g in gates), tuple((s, tuple(r[0] for r in part)) for s, part in sides.items()),
                       gates[-1][2][:2] if rows else None)
            if picture != self.listed:
                self.listed = picture
                self.say(f"\n{now:%H:%M:%S}  CONDITIONS CHANGED\n{report.table_text(gates, sides, self.color, lean)}")
        except Exception:  # noqa: BLE001 - the table is only information
            pass

    def step(self, now=None, stamp=None):
        """One look. Returns the text of what it did or why it waits."""
        now = now or datetime.now(INDIA)
        try:
            use_bse = self.rules_loader().use_bse
        except (OSError, ValueError) as error:
            return self._wait(f"rules file unreadable ({error})")
        if not use_bse:
            return self._wait("BSE trading is OFF (blue switch)")
        cfg = bse_rules.load()
        self.auto = bool(use_bse)
        if self.shown is not None and cfg != self.shown:   # the rules were saved again: show the new values at once
            self.show_settings(cfg, now, f"Rules changed at {now:%H:%M:%S} - now")
            self.listed = None   # and the table again at once, with the new rules: which pass, which do not
        rows, why = read_feed(self.feed, stamp)
        spot = self._spot(cfg, now) if rows else None
        self._conditions(now, cfg, use_bse, rows, why, spot)
        clock = f"{now:%H:%M}"
        if not ("09:15" <= clock <= "15:30"):
            return self._wait("outside market hours")
        if not (cfg["start_at"] <= clock <= cfg["end_at"]):
            return self._wait(f"outside the BSE window {cfg['start_at']} - {cfg['end_at']}")
        hit = stoploss.day_stop(f"{now:%Y-%m-%d}", cfg, self.loss_path)
        if hit:
            what = "loss limit" if hit["kind"] == "loss" else "profit target"
            return self._wait(f"daily {what} hit at {hit['at']} ({hit['pnl']:+,.0f} Rs): no new entry today, whatever the max orders say")
        if not rows:
            return self._wait(why)
        decision = bse_rules.decision(rows, cfg, True, spot, need_spot=True)
        side = decision["side"]
        checks = decision["checks"][side]
        if not (checks and all(c[1] for c in checks)):
            failed = ", ".join(c[0] + (f" - {c[2]}" if ("not available" in str(c[2]) or "yet" in str(c[2])) else "") for c in checks if not c[1])
            return self._wait(f"{side}: rules not met ({failed})")
        self.streak = (side, self.streak[1] + 1 if self.streak[0] == side else 1)
        if self.streak[1] < LOOKS_IN_A_ROW:
            return self._wait(f"{side}: all rules pass, confirming ({self.streak[1]}/{LOOKS_IN_A_ROW})")
        state = load_state(f"{now:%Y-%m-%d}", self.state_path)
        if state["count"] >= cfg["max_orders"]:
            return self._wait(f"{side}: signal, but the {cfg['max_orders']} orders of today are used")
        if state["last"]:
            waited = (now - datetime.fromisoformat(state["last"])).total_seconds() / 60
            if waited < cfg["wait_minutes"]:
                return self._wait(f"{side}: signal, waiting {cfg['wait_minutes']} min since the last entry")
        return self._order(side, cfg, rows, state, now)

    def _spot(self, cfg, now=None):
        """The Sensex price and today's open from Kite, asked at most every 2 seconds (None when the rule is off or Kite fails)."""
        if not (cfg["use_spot_open"] or cfg["use_open_gap"] or cfg["use_candle"] or cfg["use_candle_high"]):
            return None
        now = now or datetime.now(INDIA)
        if time.monotonic() - self._spot_at >= 2.0:
            self._spot_at = time.monotonic()
            try:
                ltp, day_open = self.kite.day_quote("SENSEX", "BSE")
                self._spot_last = {"ltp": ltp, "open": day_open}
                self.candles.add(now, ltp)
            except (client.KiteError, AttributeError, KeyError, ValueError):
                self._spot_last = None
        if self._spot_last is not None:   # the candle length may be changed on the page at any moment
            self._spot_last["candle_close"] = self.candles.close(now, cfg["candle_minutes"])
            self._spot_last["candle_close_high"] = self.candles.close(now, cfg["candle_high_minutes"])
        return self._spot_last

    def _wait(self, text):
        if not text.startswith(("CE: all", "PE: all")):
            self.streak = (None, 0)
        self._say(text)
        return text

    def _order(self, side, cfg, rows, state, now):
        # the day's count goes up BEFORE the order is sent: if anything fails half way, it still counts
        state["count"] += 1
        state["last"] = now.isoformat(timespec="seconds")
        save_state(state, self.state_path)
        self.streak = (None, 0)
        record = {"date": f"{now:%Y-%m-%d}", "time": f"{now:%H:%M:%S}", "side": side, "points_itm": cfg["itm_points"],
                  "lots": cfg["lots"], "product": "intraday" if cfg["intraday"] else "delivery/NRML",
                  "mode": "PRACTICE" if self.practice else "LIVE", "broker": "Zerodha"}
        net = sum(r["imp"] for r in rows)
        names = bse_rules.rule_names(cfg, with_spot=True)
        checks = bse_rules.checks_for(side, rows, cfg, self._spot_last, True)
        off = [label for key, label in (("use_top_green", "Top stocks agree"), ("use_top_move", "Top stocks move size"),
                                        ("use_top_sectors", "Top stocks' sectors"), ("use_sensex_move", "Sensex move (est.)"),
                                        ("use_breadth", "Breadth"), ("use_spot_open", "Spot vs open"), ("use_open_gap", "Open gap"),
                                        ("use_candle", "Smaller-timeframe candle"), ("use_candle_high", "Higher-timeframe candle"))
               if not cfg[key]]
        stop = (f"Stop loss ON: {cfg['sl_points']} pts below entry" + (" (trailing)" if cfg["sl_trail"] else "")
                + (f" · target +{cfg['sl_target']} pts" if cfg["sl_target"] else " · no target")) if cfg["sl_enabled"] else "Stop loss OFF"
        loss = ((f"max loss a day Rs {cfg['max_loss']:,}" if cfg["max_loss"] else "max loss a day OFF") + " · "
                + (f"max profit a day Rs {cfg['max_profit']:,}" if cfg["max_profit"] else "max profit a day OFF"))
        context = {"kind": "rule-auto", "source": "automatic", "trader": "kite.bse.auto", "decided_at": f"{now:%Y-%m-%d %H:%M:%S}",
                   "reason": (f"All BSE rules passed for {side} (Sensex move est. {net:+.3f} pp)"
                              + (f"\nSwitched OFF on the Trading Rules page: {', '.join(off)}" if off else "")
                              + f"\n{stop} · {loss}"),
                   "checks": [{"name": n, "ok": bool(ok), "detail": str(d)} for n, ok, d in checks],
                   "switched_off": off, "settings": dict(cfg)}
        try:
            spot = self.kite.ltp("SENSEX", "BSE")
            symbol, lot, strike, expiry = pick_contract(self.instruments, side, spot, cfg, now.date())
        except client.KiteError as error:
            # no order was sent, so it must not use up one of today's orders (the wait since the last look still applies)
            state["count"] -= 1
            save_state(state, self.state_path)
            return self._wait(f"{side}: could not pick the contract, NO order sent ({error})")
        qty = lot * cfg["lots"]
        record.update({"strike": strike, "spot": spot, "expiry": expiry.isoformat(), "scrip_code": symbol, "qty": qty})
        text = f"BUY {symbol} · {qty} qty ({cfg['lots']} lot) · MARKET · Sensex {spot:.0f}"
        if self.practice:
            return self._wait("PRACTICE, not sent: " + text)
        try:
            order_id = self.kite.place_order(symbol, qty, "MARKET", None, cfg["intraday"], exchange="BFO", tag="bse")
        except client.KiteError as error:
            message = str(error) + (" - CHECK the Kite order book before anything else"
                                    if str(error).startswith("no clear answer") else "")
            journal.record(dict(record, result=f"failed: {message}"), self.journal_dir, context)
            if str(error).startswith("no clear answer"):
                self.after_order()      # the order may exist: let the watcher check the positions
            return self._wait(f"ORDER FAILED: {text} · {message}")
        journal.record(dict(record, broker_order_id=order_id, result="sent"), self.journal_dir, context)
        self.after_order()
        return self._wait(f"ORDER SENT: {text} · id {order_id}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--practice", action="store_true", help="everything except sending the order")
    args = parser.parse_args()
    journal.BROKER = "Zerodha"
    client.check_config()
    if not single_instance(args.practice):
        raise SystemExit(f"The BSE {'practice ' if args.practice else ''}trader is already running in another window.")
    kite = client.connect()
    kite.profile()   # fails clearly when today's login is missing or expired
    instruments = kite.instruments("BFO")
    bot = BseTrader(kite, instruments, practice=args.practice,
                    state_path=STATE.with_name("bse_orders_practice.json") if args.practice else STATE)
    bot.color = report.colors_ok()
    watcher = stoploss.StopWatcher(kite, practice=args.practice)
    bot.after_order = watcher.wake.set
    print("KITE · BSE SENSEX · MARKET orders")
    print("Automatic trader · " + ("PRACTICE - NO ORDERS ARE SENT" if args.practice else "LIVE - REAL ORDERS ARE SENT BY ITSELF"))
    try:
        bot.auto = bool(config.load_settings().use_bse)
    except (OSError, ValueError):
        pass
    bot.show_settings(bse_rules.load(), datetime.now(INDIA))
    print("\nHow it works")
    for line in report.HOW_IT_WORKS:
        print(f"  • {line}")
    print()
    watcher.start()
    try:
        while True:
            try:
                bot.step()
            except client.KiteError as error:
                bot._wait(f"Kite problem: {error}")
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("stopped")


if __name__ == "__main__":
    try:
        main()
    except client.KiteError as error:
        raise SystemExit(f"Kite: {error}")
