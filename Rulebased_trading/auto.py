"""Automatic LIVE trader: no key press, no paper mode. Every half second the same checks as the arrow-key trader run; when every rule
passes, the REAL market BUY order is sent by itself (the same order code as the arrow-key trader).

    python -m Rulebased_trading.auto

It needs the NiceGUI app (or the Streamlit dashboard) running: they write the live numbers it reads. It only acts while auto_entry is
"yes" in entry_rules.csv (the Trading Rules page). Always on in this mode, whatever the page says:
real orders only in market hours and not after last_entry. max_orders counts every live attempt of the day (also after a restart),
and auto_gap_seconds is the least wait between two orders, so one signal cannot fire a burst of orders.
"""
import argparse
import dataclasses
import threading
import time
from datetime import datetime

from Option_chain import synthetic_future as core
from Rulebased_trading import hotkey, trader

LOOP_SECONDS = 0.5


def forced_settings(original):
    """load_current_settings, but with the market-hours limit always on (the page's switch is ignored here)."""
    def load(last_error):
        cfg, error = original(last_error)
        return (dataclasses.replace(cfg, market_hours_only=True) if cfg else cfg), error
    return load


def decide(cfg, state, used, since_last):
    """(send, why not). The order is sent only when auto_entry is on, every rule passes, orders are left and the gap has passed."""
    if not cfg.auto_entry:
        return False, "auto_entry is OFF (switch it on in Trading Rules)"
    if state.blocked:
        return False, state.blocked
    if used >= cfg.max_orders:
        return False, f"max {cfg.max_orders} orders reached today"
    if since_last < cfg.auto_gap_seconds:
        return False, f"waiting {cfg.auto_gap_seconds - since_last:.0f} s since the last order"
    return True, ""


def show_settings(cfg, expiry, title="Settings"):
    print(f"\n{title}")
    for line in trader.describe_lines(cfg, expiry):
        if not line.startswith("Confirmation"):
            print(f"  • {line}")
    print(f"  • Automatic entry: {'ON' if cfg.auto_entry else 'OFF'} · least {cfg.auto_gap_seconds} s between orders")


def run(args):
    contracts = core.load_contracts()
    expiries = core.upcoming_expiries(contracts)
    expiry = args.expiry or (expiries[0] if expiries else None)
    if expiry is None:
        raise RuntimeError("No upcoming NIFTY expiry in scrip_master.csv.")
    trader.load_current_settings = forced_settings(trader.load_current_settings)   # hotkey.press reads it through the module
    # no slow fallback: if the fast order connection cannot start, stop and say why
    from Rulebased_trading.fast_order import FastOrderer
    orderer = FastOrderer()
    threading.Thread(target=hotkey.keep_warm, args=(orderer,), daemon=True).start()
    cfg, error = trader.load_current_settings("")
    print("Automatic trader · LIVE - REAL ORDERS ARE SENT BY ITSELF")
    shown = None
    if cfg:
        show_settings(cfg, expiry)
        shown = cfg
    print("\nHow it works")
    for line in ("Sends the BUY order by itself the moment every rule passes",
                 "Real orders only in market hours, never after the last entry time",
                 "Needs the NiceGUI app running (it feeds this window)",
                 "Stops sending after max orders; turn auto_entry off on the Trading Rules page to pause",
                 "Keep the dashboard running · Ctrl+C to stop"):
        print(f"  • {line}")
    print()
    app = hotkey.HotkeyTrader(args, contracts, expiry, orderer)
    last_order = float("-inf")
    while True:
        cfg, error = trader.load_current_settings(error)
        if cfg:
            moment = datetime.now(core.INDIA_TIME)
            if cfg != shown:   # the rules were saved again: show the new values at once
                show_settings(cfg, expiry, f"Rules changed at {moment:%H:%M:%S} - now")
                shown = cfg
            try:
                day = moment.date().isoformat()
                state = hotkey.assess(cfg, moment, True)
                used = max(app.attempts if app.day == day else 0, hotkey.attempts_today(day))
                send, why = decide(cfg, state, used, time.monotonic() - last_order)
            except Exception as problem:  # noqa: BLE001 - if anything is unclear, send nothing
                send, why = False, f"could not read dashboard data ({problem})"
            if send:
                print(f"\n   AUTO: every rule passed at {moment:%H:%M:%S} ({state.side})")
                sent = app.press(moment)
                # the gap starts now even if the send turned out unclear; a press that sent nothing only waits a few seconds
                last_order = time.monotonic() if sent else time.monotonic() - max(0, cfg.auto_gap_seconds - 5)
            else:
                trader.status(f"{moment:%H:%M:%S}  AUTO {'ON ' if cfg.auto_entry else 'OFF'}  WAIT  {why}")
        time.sleep(LOOP_SECONDS)


def main():
    parser = argparse.ArgumentParser(description="Automatic LIVE NIFTY option entry. Rules: entry_rules.csv")
    parser.add_argument("--expiry", type=lambda text: datetime.strptime(text, "%Y-%m-%d").date())
    args = parser.parse_args()
    args.live = True   # the order code asks for it: this program is always live
    try:
        run(args)
    except KeyboardInterrupt:
        print("\nStopped.")
    except Exception as error:  # noqa: BLE001
        raise SystemExit(f"Cannot start or continue: {error}")


if __name__ == "__main__":
    main()
