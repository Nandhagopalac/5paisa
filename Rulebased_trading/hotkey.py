"""Arrow-key entry: press ANY arrow key and the order is sent at once, if your rules pass right then.

    python -m Rulebased_trading.hotkey            # PAPER: sends nothing
    python -m Rulebased_trading.hotkey --live     # real market BUY orders, one arrow press, no Y question

Your rules pick CE or PE. confirm_order is not used here; every other rule in entry_rules.csv applies.
A press when the rules fail sends nothing and is not remembered. Holding a key cannot repeat an order.
max_orders counts every live send attempt today, including unclear ones, also after a restart.
"""
import argparse
import csv
import dataclasses
import threading
import time
from datetime import datetime

from Option_chain import synthetic_future as core
from Rulebased_trading import rules, trader

KEY_POLL_SECONDS = 0.002  # how often the keyboard is checked
QUIET_SECONDS = 1.1       # arrows must be released this long before the next press counts
SCREEN_SECONDS = 0.5      # status line refresh
WARM_SECONDS = 30         # keeps the broker connection open
ARROW_CODES = {"H", "P", "K", "M"}  # up, down, left, right


def read_arrow(console):
    """Empty the keyboard buffer. True if it held at least one arrow key."""
    found = False
    while console.kbhit():
        if console.getwch() in ("\x00", "\xe0"):
            # Windows documents two getwch() calls for an arrow. Do not ask kbhit() in between: it can
            # report False although the second half of the key is waiting.
            found = console.getwch() in ARROW_CODES or found
    return found


class PressGate:
    """Accepts a press only after the arrows were quiet, so auto-repeat is ignored."""

    def __init__(self, quiet=QUIET_SECONDS):
        self.quiet, self.last = quiet, float("-inf")

    def accept(self, now):
        fresh = now - self.last >= self.quiet
        self.last = now
        return fresh


def attempts_today(day, directory=None):
    """Live orders already attempted today according to the trade log. Raises OSError if unreadable."""
    path = (directory or trader.HISTORY_DIR) / trader.TRADE_LOG
    if not path.exists():
        return 0
    with open(path, newline="", encoding="utf-8") as handle:
        return sum(1 for r in csv.DictReader(handle)
                   if r.get("date") == day and r.get("mode") == "LIVE" and str(r.get("result")).split(":")[0] in ("sent", "failed"))


@dataclasses.dataclass
class State:
    side: str = None
    checks: list = dataclasses.field(default_factory=list)
    rows: list = dataclasses.field(default_factory=list)
    spot: float = None
    blocked: str = ""   # why nothing can be sent; "" = ready


def assess(cfg, moment, live):
    """Read the dashboard files now and decide whether an order may be sent."""
    seconds = rules.now_seconds(moment)
    rows = trader.read_signal_rows(moment.date().isoformat())
    snapshot, _ = trader.read_snapshot()
    side = rules.market_side(snapshot, cfg.breadth_up_min, cfg.top_stocks if cfg.use_top_stocks else 0)
    if side is None:
        why = (f"top {cfg.top_stocks} of TOP 5 NOW are not all positive or all negative"
               if snapshot and cfg.use_top_stocks else "no fresh dashboard data")
        return State(rows=rows, blocked=why)
    checks = rules.evaluate(side, rows, snapshot, seconds, cfg,
                            trader.day_ranges(moment.date().isoformat()) if cfg.use_median else None)
    spot = None
    if snapshot and snapshot.get("spot"):
        spot = float(snapshot["spot"])
    elif rows and 0 <= seconds - rules.seconds_of_day(rows[-1]["time"]) <= rules.MAX_SIGNAL_AGE:
        spot = float(rows[-1]["spot"])
    state = State(side, checks, rows, spot)
    failed = [c.name for c in checks if not c.ok]
    allowed, why = (trader.entry_allowed_now(moment, cfg.last_entry, cfg.market_hours_only, cfg.start_at)
                    if live else (True, ""))
    if failed:
        state.blocked = "rule not met: " + "; ".join(failed)
    elif not allowed:
        state.blocked = why
    elif spot is None:
        state.blocked = "no fresh NIFTY spot from the dashboard"
    return state


class HotkeyTrader:
    def __init__(self, args, contracts, expiry, orderer):
        self.args, self.contracts, self.expiry, self.orderer = args, contracts, expiry, orderer
        self.attempts, self.day = 0, None

    def press(self, moment=None):
        """Handle one accepted arrow press. Returns True if an order was handed over to be sent."""
        started = time.perf_counter()
        moment = moment or datetime.now(core.INDIA_TIME)
        day = moment.date().isoformat()
        if day != self.day:
            self.day, self.attempts = day, 0
        cfg, _ = trader.load_current_settings("")
        if cfg is None:
            return False
        try:
            state = assess(cfg, moment, self.args.live)
            used = max(self.attempts, attempts_today(day)) if self.args.live else self.attempts
        except Exception as error:  # noqa: BLE001 - if anything is unclear, send nothing
            print(f"\n   NOT sent: could not check the rules ({error})")
            return False
        if not state.blocked and used >= cfg.max_orders:
            state.blocked = f"max {cfg.max_orders} orders reached today"
        if state.blocked:
            print(f"\n   NOT sent: {state.blocked}")
            return False
        self.attempts = used + 1  # counted before sending, so an unclear result still counts
        print(f"\n   Arrow pressed: rules OK in {(time.perf_counter() - started) * 1000:.0f} ms")
        try:
            trader.handle_entry(self.args, dataclasses.replace(cfg, confirm_order=False), self.contracts,
                                self.expiry, state.side, state.rows, moment, day, state.spot, self.orderer)
        except Exception as error:  # noqa: BLE001
            print(f"\n!! Error while ordering or logging: {error}\n!! CHECK the 5paisa order book "
                  "before pressing again.")
        print(f"   Attempts used today: {self.attempts} of {cfg.max_orders}. Release the key before pressing again.")
        return True


def keep_warm(orderer):
    while True:
        time.sleep(WARM_SECONDS)
        orderer.warm()


def run(args, console):
    contracts = core.load_contracts()
    expiries = core.upcoming_expiries(contracts)
    expiry = args.expiry or (expiries[0] if expiries else None)
    if expiry is None:
        raise RuntimeError("No upcoming NIFTY expiry in scrip_master.csv.")
    orderer = None
    if args.live:
        # no slow fallback here: if the fast connection cannot start, stop and say why
        from Rulebased_trading.fast_order import FastOrderer
        orderer = FastOrderer()
        threading.Thread(target=keep_warm, args=(orderer,), daemon=True).start()
    cfg, error = trader.load_current_settings("")
    mode = "LIVE - ONE ARROW PRESS SENDS A REAL ORDER" if args.live else "PAPER (nothing is sent)"
    print(f"Arrow-key trader · {mode}")
    if cfg:
        print("\nSettings")
        for line in trader.describe_lines(dataclasses.replace(cfg, confirm_order=False), expiry):
            print(f"  • {line}")
    print("\nHow to use")
    for line in ("Press any arrow key to buy when the status says READY",
                 "Keep the dashboard running",
                 "Ctrl+C to stop",
                 "Do not click inside this window: Windows text selection can pause it"):
        print(f"  • {line}")
    print()
    app, gate = HotkeyTrader(args, contracts, expiry, orderer), PressGate()
    read_arrow(console)  # forget anything typed before the screen was ready
    next_screen = 0.0
    while True:
        if read_arrow(console):
            if gate.accept(time.monotonic()):
                app.press()
                if read_arrow(console):  # presses made while sending are thrown away
                    gate.accept(time.monotonic())
                next_screen = time.monotonic() + 3  # leave the result visible
        elif time.monotonic() >= next_screen:
            next_screen = time.monotonic() + SCREEN_SECONDS
            cfg, error = trader.load_current_settings(error)
            if cfg:
                moment = datetime.now(core.INDIA_TIME)
                try:
                    state = assess(cfg, moment, args.live)
                    text = f"WAIT  {state.blocked}" if state.blocked else f"READY {state.side} - press an arrow"
                except Exception as problem:  # noqa: BLE001
                    text = f"WAIT  could not read dashboard data ({problem})"
                trader.status(f"{moment:%H:%M:%S}  {text}")
        time.sleep(KEY_POLL_SECONDS)


def main():
    parser = argparse.ArgumentParser(description="Arrow-key NIFTY option entry. Rules: entry_rules.csv")
    parser.add_argument("--live", action="store_true", help="send real orders (default is paper mode)")
    parser.add_argument("--expiry", type=lambda text: datetime.strptime(text, "%Y-%m-%d").date())
    args = parser.parse_args()
    try:
        import msvcrt
    except ImportError:
        raise SystemExit("The arrow-key trader works on Windows only.")
    try:
        run(args, msvcrt)
    except KeyboardInterrupt:
        print("\nStopped.")
    except Exception as error:  # noqa: BLE001
        raise SystemExit(f"Cannot start or continue: {error}")


if __name__ == "__main__":
    main()
