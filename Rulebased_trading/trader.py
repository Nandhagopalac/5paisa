"""Rule-based NIFTY option entry. Watches your rules and asks YOU before every order.

    python -m Rulebased_trading.trader            # PAPER mode: shows what it would do, sends nothing
    python -m Rulebased_trading.trader --live     # real market orders, still one keypress per order

It needs the Streamlit dashboard running (it supplies the BUY signals and the market snapshot).
Orders are sent by your own Order/market/Place_marketorder.py. There is no exit / stop-loss logic here.
"""
import argparse
import csv
import dataclasses
import os
import shutil
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from Option_chain import intrinsic_ranges, synthetic_future as core  # noqa: E402
from Rulebased_trading import config, rules  # noqa: E402
from Rulebased_trading.snapshot import read_snapshot  # noqa: E402

ORDER_SCRIPT = PROJECT_ROOT / "Order" / "market" / "Place_marketorder.py"
SIGNAL_LOG = "nifty_intrinsic_signals_{day}.csv"
TRADE_LOG = "rule_trades.csv"
POLL_SECONDS = 0.2   # how often the rules are re-checked
HISTORY_DIR = PROJECT_ROOT / "data" / "history"
SIGNAL_COLUMNS = ["time", "spot", "strike", "ce", "pe", "ce_intrinsic", "pe_intrinsic",
                  "ce_signal", "pe_signal", "cum_ce", "cum_pe"]


_ranges = {"day": None, "keeper": None}


def day_ranges(day, directory=HISTORY_DIR):
    """Today's MIN / MAX per strike, updated from the new log lines only (used by the median rule)."""
    if _ranges["day"] != (day, str(directory)):
        _ranges["day"] = (day, str(directory))
        _ranges["keeper"] = intrinsic_ranges.DayRanges(Path(directory) / SIGNAL_LOG.format(day=day))
    return _ranges["keeper"].update()


def read_signal_rows(day, count=8, directory=HISTORY_DIR):
    """Last `count` rows of today's second-by-second signal log (written by the dashboard)."""
    path = Path(directory) / SIGNAL_LOG.format(day=day)
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            handle.seek(max(0, handle.tell() - 4096))
            lines = handle.read().decode("utf-8", "ignore").splitlines()
    except OSError:
        return []
    rows = []
    for line in lines[-count:]:
        parts = line.split(",")
        if len(parts) == len(SIGNAL_COLUMNS) and parts[0] != "time":
            rows.append(dict(zip(SIGNAL_COLUMNS, parts)))
    return rows


def pick_contract(contracts, expiry, side, spot, settings=None):
    """(strike, scrip code): the in-the-money option for `side` (or the ATM one if use_itm is unticked)."""
    cfg = settings or config.Settings()
    strike = (rules.itm_strike(spot, side, steps=cfg.itm_steps, points=cfg.itm_points)
              if cfg.use_itm else core.atm_strike(spot))
    codes = core.option_codes(contracts, expiry, strike)
    if codes is None:
        raise RuntimeError(f"No {side} contract for strike {strike} on {expiry}. "
                           "Refresh scrip_master.csv (python Cache/cachefile.py --refresh-cache).")
    return strike, codes[0 if side == "CE" else 1]


def order_command(scrip_code, intraday=False, live=False, qty=rules.LOT_SIZE * rules.LOTS):
    """The exact command sent to your Place_marketorder.py (--confirm only in live mode)."""
    command = [sys.executable, str(ORDER_SCRIPT), "--scripcode", str(scrip_code),
               "--qty", str(qty), "--side", "B", "--exch", "N", "--exchtype", "D"]
    if intraday:
        command.append("--intraday")
    if live:
        command.append("--confirm")
    return command


def entry_allowed_now(moment, last_entry, hours_only=True, start_at="00:00"):
    """Start time ('no order before' HH:MM, always applied), market hours and the 'no new entries after' time (HH:MM,
    both only when hours_only is True)."""
    start_hour, start_minute = (int(part) for part in (start_at or "00:00").split(":"))
    if (moment.hour, moment.minute) < (start_hour, start_minute):
        return False, f"orders start at {start_at}"
    if not hours_only:
        return True, ""
    if not core.in_market_hours(moment):
        return False, "market closed"
    hour, minute = (int(part) for part in last_entry.split(":"))
    if (moment.hour, moment.minute) >= (hour, minute):
        return False, f"no new entries after {last_entry}"
    return True, ""


def press_key(prompt):
    """One keypress. Anything pressed before the prompt is discarded; only 'Y' confirms."""
    print(prompt, end="", flush=True)
    try:
        import msvcrt  # Windows
        while msvcrt.kbhit():
            msvcrt.getwch()
        key = msvcrt.getwch()
    except ImportError:
        key = (input() or " ")[:1]
    print(key)
    return key.upper() == "Y"


ORDER_COLUMNS = ["date", "time", "side", "strike", "points_itm", "spot", "expiry", "scrip_code", "qty", "lots",
                 "product", "mode", "broker_order_id", "result"]


def log_trade(record, directory=HISTORY_DIR):
    """Append one order (sent, paper, skipped or cancelled) to data/history/rule_trades.csv and to the journal."""
    from Rulebased_trading import journal
    journal.record(record, directory, record.get("context"))
    path = Path(directory) / TRADE_LOG
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with open(path, "a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=ORDER_COLUMNS)
        if new:
            writer.writeheader()
        writer.writerow({name: record.get(name, "") for name in ORDER_COLUMNS})


def execute(command, env, cwd):
    """Run the order script, show its output live, and return (exit code, BrokerOrderID or '')."""
    env = dict(env, PYTHONUNBUFFERED="1")
    process = subprocess.Popen(command, env=env, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    text = ""
    while True:
        chunk = process.stdout.read1(256) if hasattr(process.stdout, "read1") else process.stdout.read(256)
        if not chunk:
            break
        piece = chunk.decode("utf-8", "replace")
        text += piece
        print(piece, end="", flush=True)
    code = process.wait()
    found = re.search(r"BrokerOrderID\D{0,5}(\d+)", text)
    return code, (found.group(1) if found else "")


def status(text):
    """One status line that rewrites itself and never wraps (so the console stays readable)."""
    width = max(20, shutil.get_terminal_size((100, 20)).columns - 1)
    print("\r" + text[:width].ljust(width), end="", flush=True)


def show(checks):
    for check in checks:
        print(f"   {'✔' if check.ok else '✘'} {check.name:<38} {check.detail}")


def load_current_settings(last_error):
    """(settings or None, error text). A broken entry_rules.csv pauses trading instead of guessing."""
    try:
        return config.load_settings(), ""
    except (ValueError, OSError) as error:
        if str(error) != last_error:
            print(f"\n!! {error} - fix the file; no orders while it is broken.")
        return None, str(error)


def describe(cfg, expiry):
    return (f"expiry {expiry:%d %b %Y} · {cfg.lots} lot = {cfg.lots * cfg.lot_size} qty · market order · "
            f"{(str(cfg.itm_points) + ' pts ITM' if cfg.itm_points else 'ITM') if cfg.use_itm else 'ATM'} strike · max {cfg.max_orders} orders/day · "
            + ("asks Y before each order · " if cfg.confirm_order else "NO confirmation key (confirm_order = no) · ")
            + (f"last entry {cfg.last_entry}" if cfg.market_hours_only else "NO time limit (market_hours_only = no)"))


def describe_lines(cfg, expiry):
    """The same facts as describe(), one per line, for the start-up screen."""
    strike = (f"{cfg.itm_points} pts ITM" if cfg.itm_points else "ITM") if cfg.use_itm else "ATM"
    return [f"Expiry: {expiry:%d %b %Y}",
            f"Quantity: {cfg.lots} lot = {cfg.lots * cfg.lot_size} qty",
            "Order type: market order",
            f"Strike: {strike}",
            f"Limit: max {cfg.max_orders} orders/day",
            "Confirmation: asks Y before each order" if cfg.confirm_order else "Confirmation: none (confirm_order = no)",
            f"Time limit: last entry {cfg.last_entry}" if cfg.market_hours_only else "Time limit: none (market_hours_only = no)"
            ] + ([f"Start: no order before {cfg.start_at}"] if cfg.start_at != "00:00" else []) \
            + ([f"OI rule ON: CE needs PE OI above CE OI, PE needs CE OI above PE OI"
                + (f" by more than {cfg.oi_min_diff_lakh} L" if cfg.oi_min_diff_lakh else "")] if cfg.use_oi else []) \
            + (["Top-20 rule ON: CE needs more CE than PE volume, PE needs more PE than CE"] if cfg.use_top20 else []) \
            + (["Synthetic-future rule ON: CE needs SF above its first value of the day, PE needs SF below it"] if cfg.use_sf_open else []) \
            + ([f"Sector rule ON: CE needs {cfg.sectors_min}+ sectors up, PE needs {cfg.sectors_min}+ sectors down"] if cfg.use_sectors else []) \
            + (["WebSocket volume rule ON: CE needs more CE than PE contracts traded in the last minute, PE the opposite"] if cfg.use_ws_volume else []) \
            + (["Top-5 mover rule ON: CE needs one of the top 5 stocks above +1%, PE needs one below -1%"] if cfg.use_top5_move else []) \
            + (["Strike-direction rule ON: no CE after the strike stepped down, no PE after it stepped up"] if cfg.use_strike_dir else [])


def run(args):
    contracts = core.load_contracts()
    expiries = core.upcoming_expiries(contracts)
    expiry = args.expiry or (expiries[0] if expiries else None)
    if expiry is None:
        raise RuntimeError("No upcoming NIFTY expiry in scrip_master.csv.")
    mode = "LIVE (real orders)" if args.live else "PAPER (nothing is sent)"
    cfg, error = load_current_settings("")
    print(f"Rule-based trader · {mode}" + (f" · {describe(cfg, expiry)}" if cfg else ""))
    print("Rules come from Rulebased_trading/entry_rules.csv (re-read every second). "
          "Needs the dashboard running. Ctrl+C to stop.\n")
    orderer = None
    if args.live:
        try:
            from Rulebased_trading.fast_order import FastOrderer
            orderer = FastOrderer()
            print("Fast order connection ready (logged in, connection kept warm).")
        except Exception as error:  # noqa: BLE001 - any failure falls back to the normal order script
            print(f"Fast path not available ({error}); will use Place_marketorder.py (slower).")
    placed = 0
    last_line = ""
    last_error = error
    shown_cfg = cfg
    while True:
        cfg, last_error = load_current_settings(last_error)
        if cfg is None:
            time.sleep(1)
            continue
        if shown_cfg is not None and cfg != shown_cfg:
            print(f"\nRules changed: {describe(cfg, expiry)}")
        shown_cfg = cfg
        moment = datetime.now(core.INDIA_TIME)
        day = moment.date().isoformat()
        seconds = rules.now_seconds(moment)
        signal_rows = read_signal_rows(day)
        snapshot, _ = read_snapshot()
        spot = None
        # The market rules pick the side (no BUY-in-a-row rule). The spot comes from the dashboard's
        # live snapshot, else the newest signal-log row; paper mode may also use the last logged spot.
        side = rules.market_side(snapshot, cfg.breadth_up_min, cfg.top_stocks if cfg.use_top_stocks else 0)
        fresh_row = bool(signal_rows) and seconds - rules.seconds_of_day(signal_rows[-1]["time"]) <= rules.MAX_SIGNAL_AGE
        if snapshot and snapshot.get("spot"):
            spot = float(snapshot["spot"])
        elif fresh_row:
            spot = float(signal_rows[-1]["spot"])
        else:
            spot = None if args.live else latest_logged_spot()
        if side is not None and spot is None:
            if args.live and not entry_allowed_now(moment, cfg.last_entry, cfg.market_hours_only, cfg.start_at)[0]:
                status(f"{moment:%H:%M:%S}  " + (entry_allowed_now(moment, cfg.last_entry, cfg.market_hours_only, cfg.start_at)[1]
                                           if moment.strftime("%H:%M") < cfg.start_at else
                                           f"market closed - real orders only on weekdays 09:15 to {cfg.last_entry}"))
            else:
                status(f"{moment:%H:%M:%S}  no fresh NIFTY spot from the dashboard yet "
                       "(open the dashboard in this same project folder)")
            time.sleep(1)
            continue
        if args.live:
            allowed, why = entry_allowed_now(moment, cfg.last_entry, cfg.market_hours_only, cfg.start_at)
        else:
            allowed, why = True, ""   # paper mode ignores market hours so you can rehearse any time
        if side is None:
            line = (f"{moment:%H:%M:%S}  waiting: top {cfg.top_stocks} of TOP 5 NOW are not all positive or all negative"
                    if snapshot and cfg.use_top_stocks else f"{moment:%H:%M:%S}  waiting for the dashboard data")
        else:
            checks = rules.evaluate(side, signal_rows, snapshot, seconds, cfg,
                                    day_ranges(day) if cfg.use_median else None)
            ready = all(c.ok for c in checks) and allowed and placed < cfg.max_orders
            line = f"{moment:%H:%M:%S}  {side} - " + ("ALL RULES OK" if ready else "rules not all met")
            if ready:
                print("\n" + line)
                show(checks)
                placed += handle_entry(args, cfg, contracts, expiry, side, signal_rows, moment, day, spot, orderer)
                print("\nOne entry per run. Start the trader again for another.")
                return
            if line != last_line:
                print("\n" + line + ("" if allowed else f" ({why})")
                      + (f" (max {cfg.max_orders} orders reached)" if placed >= cfg.max_orders else ""))
                show(checks)
        if side is None and line != last_line:
            status(line)
        last_line = line
        time.sleep(POLL_SECONDS)


def latest_logged_spot(directory=HISTORY_DIR):
    """Spot from the newest second-by-second signal log (any day), or None."""
    files = sorted(Path(directory).glob(SIGNAL_LOG.format(day="*")))
    for path in reversed(files):
        rows = read_signal_rows(path.stem.rsplit("_", 1)[1], count=1, directory=directory)
        if rows:
            return float(rows[-1]["spot"])
    return None


ENTRY_NOTES = {}   # set by the automatic trader just before it presses: why this entry is being made


def why_text(side, checks, notes):
    """Why the rules made this entry, in plain words, saved in the journal (one fact per line)."""
    how = "automatically" if notes.get("source") == "automatic" else "with a key press (the rules had all passed)"
    lines = [f"Rule-based entry, sent {how}: BUY {side}.",
             "Every enabled rule matched at that moment:"]
    lines += [f"  \u2713 {c.name} \u2013 {c.detail}" for c in checks if c.ok]
    if notes.get("source") == "automatic":
        last, step, synthetic = notes.get("last_entry"), notes.get("step", 0), notes.get("synthetic")
        if last is None:
            lines.append(f"First {side} entry today, so no scale-in condition applied.")
        elif synthetic is not None:
            word, sign = ("above", "+") if side == "CE" else ("below", "-")
            lines.append(f"Scale-in rule: synthetic future {synthetic:,.2f} is {word} the last {side} entry's "
                         f"{last:,.2f} {sign} {step:g} pts.")
        if notes.get("order_number"):
            lines.append(f"Order {notes['order_number']} of max {notes.get('max_orders')} today.")
    return "\n".join(lines)


def journal_context(side, rows, day, cfg):
    """What the rules saw at this moment, saved with the order in the journal. Never raises."""
    try:
        now = datetime.now(core.INDIA_TIME)
        snapshot, _ = read_snapshot()
        checks = rules.evaluate(side, rows, snapshot, rules.now_seconds(now), cfg,
                                day_ranges(day) if cfg.use_median else None)
        last = rows[-1] if rows else {}
        synthetic = (float(last["strike"]) + float(last["ce"]) - float(last["pe"])) if last else None
        notes = dict(ENTRY_NOTES)
        kind = "rule-auto" if notes.get("source") == "automatic" else "rule-key"
        return {"kind": kind, "source": notes.get("source", "key press"), "decided_at": f"{now:%Y-%m-%d %H:%M:%S}",
                "reason": why_text(side, checks, notes), "notes": notes,
                "settings": dataclasses.asdict(cfg),
                "checks": [{"name": c.name, "ok": bool(c.ok), "detail": c.detail} for c in checks],
                "synthetic": synthetic, "signal_row": last, "gainers": (snapshot or {}).get("gainers"),
                "net_impact": (snapshot or {}).get("net_impact"), "oi": (snapshot or {}).get("oi"),
                "top5": (snapshot or {}).get("top5")}
    except Exception as error:  # noqa: BLE001
        return {"error": str(error)}


def handle_entry(args, cfg, contracts, expiry, side, signal_rows, moment, day, spot=None, orderer=None):
    """Show the order, wait for the keypress, re-check the rules, then send. Returns 1 if sent."""
    spot = spot if spot is not None else float(signal_rows[-1]["spot"])
    strike, code = pick_contract(contracts, expiry, side, spot, cfg)
    qty = cfg.lots * cfg.lot_size
    mode = "LIVE" if args.live else "PAPER"
    inside = (spot - strike) if side == "CE" else (strike - spot)
    record = {"date": day, "side": side, "strike": strike, "points_itm": f"{inside:.0f}", "spot": f"{spot:.2f}",
              "expiry": expiry.isoformat(), "scrip_code": code, "qty": qty, "lots": cfg.lots,
              "product": "intraday" if cfg.intraday else "delivery/NRML", "mode": mode,
              "context": journal_context(side, signal_rows, day, cfg)}
    print(f"\n   ORDER  BUY {side} {strike} ({inside:+.0f} pts {'ITM' if inside > 0 else 'OTM'}) · "
          f"expiry {expiry:%d %b %Y} · scrip {code} · "
          f"{cfg.lots} lot ({qty}) · MARKET · {'intraday' if cfg.intraday else 'delivery/NRML'} · "
          f"NIFTY {spot:,.2f} · {mode}")
    if not cfg.confirm_order:
        print("   confirm_order = no -> placing the order now, no keypress asked.")
    elif not press_key("   Press  Y  to place this market order, any other key to skip: "):
        print("   Skipped. Nothing sent.")
        log_trade(dict(record, time=f"{moment:%H:%M:%S}", result="skipped"))
        return 0
    now = datetime.now(core.INDIA_TIME)
    if cfg.confirm_order:   # you took time to decide: everything must still hold right now
        fresh, _ = load_current_settings("")
        rows = read_signal_rows(day)
        snapshot, _ = read_snapshot()
        still = fresh is not None and all(
            c.ok for c in rules.evaluate(side, rows, snapshot, rules.now_seconds(now), fresh,
                                         day_ranges(day) if fresh and fresh.use_median else None))
        hours_ok = entry_allowed_now(now, fresh.last_entry, fresh.market_hours_only, fresh.start_at)[0] if args.live else True
        if not still or not hours_ok or (fresh.lots, fresh.lot_size) != (cfg.lots, cfg.lot_size):
            print("   Rules no longer hold - order NOT sent.")
            log_trade(dict(record, time=f"{now:%H:%M:%S}", result="cancelled: rules changed"))
            return 0
    env = dict(os.environ, FP_CONFIG=str(PROJECT_ROOT / "config.ini"), FP_NO_JOURNAL="1")
    if args.live and orderer is not None:
        ok, broker_id, message, ms = orderer.place(code, qty, cfg.intraday)
        returncode = 0 if ok else 1
        print(f"   {'ORDER ACCEPTED' if ok else 'NOT placed'}: {message} · BrokerOrderID={broker_id} · {ms:.0f} ms")
    else:
        returncode, broker_id = execute(order_command(code, cfg.intraday, args.live, qty), env, str(PROJECT_ROOT))
    if args.live and returncode == 0:
        tink()
    reason = ""
    if args.live and returncode != 0:   # keep 5paisa's own words (for example "Access denied. Your IP ... is not authorized.")
        reason = str(locals().get("message") or "").replace("\n", " ").strip()[:300]
    outcome = "sent" if (args.live and returncode == 0) else ((f"failed: {reason}" if reason else "failed") if args.live else "paper")
    log_trade(dict(record, time=f"{now:%H:%M:%S}", broker_order_id=broker_id, result=outcome))
    print(f"   Saved to data/history/{TRADE_LOG}")
    return 1 if args.live and returncode == 0 else 0


def tink():
    """A short, light two-note 'tink' when a real order was accepted. Plays in the background (never delays the next
    step) and never raises; on a computer without a Windows sound card it falls back to the terminal bell."""
    def play():
        try:
            import winsound
            winsound.Beep(1568, 70)
            winsound.Beep(2349, 110)
        except Exception:   # not Windows, or no sound device
            try:
                print("\a", end="", flush=True)
            except Exception:
                pass
    import threading
    threading.Thread(target=play, daemon=True).start()


def main():
    parser = argparse.ArgumentParser(
        description="Rule-based NIFTY option entries (asks before each order). Rules: entry_rules.csv")
    parser.add_argument("--live", action="store_true", help="send real orders (default is paper mode)")
    parser.add_argument("--expiry", type=lambda text: datetime.strptime(text, "%Y-%m-%d").date(),
                        help="YYYY-MM-DD (default: nearest expiry)")
    args = parser.parse_args()
    try:
        run(args)
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
