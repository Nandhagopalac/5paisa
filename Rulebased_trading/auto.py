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
import json
import re
import sys
import threading
import time
from datetime import datetime

from Option_chain import synthetic_future as core
from Rulebased_trading import hotkey, rules, trader

LOOP_SECONDS = 0.5


def forced_settings(original):
    """load_current_settings, but with the market-hours limit always on (the page's switch is ignored here)."""
    def load(last_error):
        cfg, error = original(last_error)
        return (dataclasses.replace(cfg, market_hours_only=True) if cfg else cfg), error
    return load


MEMORY_FILE = "auto_entries.json"


def synthetic_of(row):
    """The ATM synthetic future of one signal-log row: strike + CE - PE (what the Live tab shows)."""
    return float(row["strike"]) + float(row["ce"]) - float(row["pe"])


def fresh_synthetic(rows, moment):
    """The synthetic future of the newest signal row, or None when that row is older than MAX_SIGNAL_AGE (the dashboard stopped)."""
    if not rows:
        return None
    try:
        if not 0 <= rules.now_seconds(moment) - rules.seconds_of_day(rows[-1]["time"]) <= rules.MAX_SIGNAL_AGE:
            return None
        return synthetic_of(rows[-1])
    except (KeyError, TypeError, ValueError):
        return None


class Memory:
    """The synthetic future at the last automatic entry of each side, today. Kept on disk, so a restart does not forget it."""
    def __init__(self, day, directory=None):
        self.day, self.path = day, (directory or trader.HISTORY_DIR) / MEMORY_FILE
        self.entries = {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if data.get("day") == day:
                self.entries = data.get("entries", {})
        except (OSError, ValueError, AttributeError):
            pass

    def last(self, side):
        found = self.entries.get(side)
        return None if not found else float(found["synthetic"])

    def minutes_since_last(self, moment):
        """Minutes since the newest automatic entry of today (either side), or None when there was none."""
        newest = None
        for found in self.entries.values():
            try:
                seconds = rules.seconds_of_day(found["time"])
            except (KeyError, TypeError, ValueError):
                continue
            newest = seconds if newest is None else max(newest, seconds)
        return None if newest is None else max(0.0, (rules.now_seconds(moment) - newest) / 60)

    def record(self, side, synthetic, clock):
        self.entries[side] = {"synthetic": synthetic, "time": clock}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"day": self.day, "entries": self.entries}), encoding="utf-8")
        except OSError:
            pass


def decide(cfg, state, used, since_last, synthetic=None, last_entry=None, minutes_since=None):
    """(send, why not). An order goes only when auto_entry is on, every rule passes, orders are left, the gap has passed and,
    for a second or later entry on the same side, the synthetic future has moved on in the trade's favour:
    CE needs it ABOVE the last CE entry's value (+ add_step_points), PE needs it BELOW the last PE entry's (- add_step_points)."""
    if not cfg.auto_entry:
        return False, "auto_entry is OFF (switch it on in Trading Rules)"
    if state.blocked:
        return False, state.blocked
    if used >= cfg.max_orders:
        return False, f"max {cfg.max_orders} orders reached today"
    if since_last < cfg.auto_gap_seconds:
        return False, f"waiting {cfg.auto_gap_seconds - since_last:.0f} s since the last order"
    if cfg.order_gap_on and minutes_since is not None and minutes_since < cfg.order_gap_minutes:
        return False, (f"order gap: next entry in {cfg.order_gap_minutes - minutes_since:.0f} min "
                       f"({minutes_since:.0f} of {cfg.order_gap_minutes} min since the last order)")
    if synthetic is None:
        return False, "no fresh synthetic future from the dashboard"
    if last_entry is not None:
        if state.side == "CE" and not synthetic > last_entry + cfg.add_step_points:
            return False, f"next CE entry waits: synthetic future {synthetic:,.2f} must be above {last_entry + cfg.add_step_points:,.2f}"
        if state.side == "PE" and not synthetic < last_entry - cfg.add_step_points:
            return False, f"next PE entry waits: synthetic future {synthetic:,.2f} must be below {last_entry - cfg.add_step_points:,.2f}"
    return True, ""


LABELS = (("switched on", "Entries switched on"), ("ntrinsic", "Median (CE only)"), ("Median", "Median (CE only)"),
          ("TOP 5 NOW", "Top stocks agree"), ("impact", "Top-5 impact"), ("breadth", "Market breadth"), ("OI", "OI (seller view)"),
          ("Top-20", "Top-20 CE/PE volume"), ("Synthetic future", "SF vs day open"),
          ("Strike direction", "Strike direction"), ("top-5 stock", "Any top-5 stock +-1%"), ("Sectors", "Sectors up / down"), ("WebSocket volume", "WS volume 1 min"))


def _label(name):
    return next((label for key, label in LABELS if key in name), name)


def _short(detail, name=""):
    text = str(detail)
    for prefix in ("yes - ", "NO - "):
        if text.startswith(prefix):
            text = text[len(prefix):]
    if text.startswith(("CE ", "PE ")) and " · " in text:
        return text.rsplit(" · ", 1)[0]   # the two OI figures; the marks already say who passes
    found = re.search(r"now ([\d.]+), median ([\d.]+)", text)
    if found:
        return f"{found.group(1)} vs median {found.group(2)}"
    moves = [float(m) for m in re.findall(r"[+-]\d+\.\d+(?=%)", text)]
    if moves and "," in text:
        up, down = sum(m > 0 for m in moves), sum(m < 0 for m in moves)
        return f"{up} up, {down} down of {len(moves)}"
    if text.startswith("no OI data"):
        return "no OI data"
    if "intrinsic is 0" in text:
        return "CE intrinsic 0 (OTM)"
    if "no fresh data" in text:
        return "no fresh data - dashboard?"
    return text.replace("(not used for PE)", "").replace("CE only", "not used").strip()


def checklist(cfg, state, moment, used, since_last, snapshot=None, minutes_since=None):
    """Every condition: (general rows, {side: rows}); a row is (ok, name, detail). When the direction is unclear both
    sides are checked, so the list shows what is ready and what is not."""
    general = [(bool(cfg.auto_entry), "Automatic entry switched on", "yes" if cfg.auto_entry else "off in Trading Rules")]
    allowed, why = trader.entry_allowed_now(moment, cfg.last_entry, cfg.market_hours_only, cfg.start_at)
    general.append((allowed, f"Time window {cfg.start_at} - {cfg.last_entry}", "inside" if allowed else why))
    general.append((used < cfg.max_orders, f"Orders today (max {cfg.max_orders})",
                    f"{used} sent" + ("" if used < cfg.max_orders else " - limit reached")))
    general.append((since_last >= cfg.auto_gap_seconds, f"Gap since last order ({cfg.auto_gap_seconds} s)",
                    "passed" if since_last >= cfg.auto_gap_seconds else f"{cfg.auto_gap_seconds - since_last:.0f} s to go"))
    if cfg.order_gap_on:
        waited = minutes_since is None or minutes_since >= cfg.order_gap_minutes
        general.append((waited, f"Order gap ({cfg.order_gap_minutes} min)",
                        "passed" if waited else f"{cfg.order_gap_minutes - minutes_since:.0f} min to go"))
    sides = {}
    if state.side:
        general.append((True, "Direction", f"{state.side} (buy {state.side})"))
        sides[state.side] = [(c.ok, _label(c.name), _short(c.detail)) for c in state.checks]
    else:
        top = [f"{float(item['pct']):+.2f}%" for item in ((snapshot or {}).get("top5") or [])[:max(cfg.top_stocks, 1)]]
        general.append((False, "Direction", "unclear" + (f" - top {len(top)}: {' '.join(top)}" if top else "")))
        try:
            ranges = trader.day_ranges(moment.date().isoformat()) if cfg.use_median else None
            for side in ("CE", "PE"):
                sides[side] = [(c.ok, _label(c.name), _short(c.detail))
                               for c in rules.evaluate(side, state.rows, snapshot, rules.now_seconds(moment), cfg, ranges)]
        except Exception as problem:  # noqa: BLE001
            general.append((False, "Rule checks", f"could not be read ({problem})"))
    return general, sides


GREEN, RED, BOLD, DIM, RESET = "\033[92m", "\033[91m", "\033[1m", "\033[2m", "\033[0m"


def checklist_text(result, color=False):
    """The conditions in a small block that stays under 70 columns, so it never wraps: one gates line, one direction line,
    then a table of rule / CE / PE / figures. Plain words (YES / NO), optional colour."""
    general, sides = result
    paint = (lambda text, code: f"{code}{text}{RESET}") if color else (lambda text, code: text)
    word = lambda ok: paint("YES" if ok else " NO", GREEN if ok else RED)   # noqa: E731
    met = sum(ok for ok, _, _ in general) + sum(ok for rows in sides.values() for ok, _, _ in rows)
    total = len(general) + sum(len(rows) for rows in sides.values())
    gates = [row for row in general if row[1] != "Direction"]
    direction = next((row for row in general if row[1] == "Direction"), None)
    short = {"Automatic entry switched on": "Auto", "Time window": "Time", "Orders today": "Orders", "Gap since last order": "Gap"}

    def gate(row):
        ok, name, detail = row
        name = next((v for k, v in short.items() if name.startswith(k)), name)
        return f"{word(ok)} {name}" + ("" if ok else paint(f" ({detail})" if len(detail) < 16 else "", DIM))

    lines = [paint(f"  {met}/{total} conditions met", BOLD), "  " + "  ".join(gate(row) for row in gates)]
    if direction:
        lines.append(f"  {word(direction[0])} Direction: {direction[2][:48]}")
    if sides:
        names = list(sides)
        label_width = max(len(name) for rows in sides.values() for _, name, _ in rows)
        figure_width = 26
        rule = "  +" + "-" * (label_width + 2) + "".join("+-----" for _ in names) + "+" + "-" * (figure_width + 2) + "+"
        lines.append(rule)
        lines.append("  | " + paint("Rule".ljust(label_width), BOLD) + " |" + "|".join(paint(f"{side:^5}", BOLD) for side in names) + "| " + paint("Figures".ljust(figure_width), BOLD) + " |")
        lines.append(rule)
        for index in range(max(len(rows) for rows in sides.values())):
            label = next(rows[index][1] for rows in sides.values() if index < len(rows))
            marks = "|".join(" " + word(sides[side][index][0]) + " " if index < len(sides[side]) else "     " for side in names)
            figures = next((rows[index][2] for rows in sides.values() if index < len(rows)), "")
            if len(figures) > figure_width:
                figures = figures[:figure_width - 1] + "~"
            lines.append("  | " + label.ljust(label_width) + " |" + marks + "| " + figures.ljust(figure_width) + " |")
        lines.append(rule)
    return "\n".join(lines)


def show_settings(cfg, expiry, title="Settings"):
    print(f"\n{title}")
    for line in trader.describe_lines(cfg, expiry):
        if not line.startswith("Confirmation"):
            print(f"  • {line}")
    print(f"  • Automatic entry: {'ON' if cfg.auto_entry else 'OFF'} · least {cfg.auto_gap_seconds} s between orders"
          + (f" · ORDER GAP {cfg.order_gap_minutes} min" if cfg.order_gap_on else ""))


def _colors_ok():
    import os
    if os.environ.get("NO_COLOR") or not sys.stdout.isatty():
        return False
    if os.name == "nt":
        os.system("")   # switches the Windows console to understand colour codes
    return True


USE_COLOR = False


def run(args):
    global USE_COLOR
    USE_COLOR = _colors_ok()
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
    memory = None
    listed = None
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
                if memory is None or memory.day != day:
                    memory = Memory(day)
                synthetic = fresh_synthetic(state.rows, moment)
                send, why = decide(cfg, state, used, time.monotonic() - last_order, synthetic, memory.last(state.side),
                                    memory.minutes_since_last(moment))
            except Exception as problem:  # noqa: BLE001 - if anything is unclear, send nothing
                send, why = False, f"could not read dashboard data ({problem})"
            if send:
                print(f"\n   AUTO: every rule passed at {moment:%H:%M:%S} ({state.side}) · synthetic future {synthetic:,.2f}")
                trader.ENTRY_NOTES.clear()
                trader.ENTRY_NOTES.update(source="automatic", synthetic=synthetic, last_entry=memory.last(state.side),
                                          step=cfg.add_step_points, order_number=used + 1, max_orders=cfg.max_orders)
                try:
                    sent = app.press(moment)
                finally:
                    trader.ENTRY_NOTES.clear()
                if sent:    # remembered (and saved) for the next entry's rule, also when the broker answer was unclear
                    memory.record(state.side, synthetic, f"{moment:%H:%M:%S}")
                # the gap starts now even if the send turned out unclear; a press that sent nothing only waits a few seconds
                last_order = time.monotonic() if sent else time.monotonic() - max(0, cfg.auto_gap_seconds - 5)
            else:
                try:   # when the pass/fail picture changes, list every condition once (not every half second)
                    rows = checklist(cfg, state, moment, used, time.monotonic() - last_order, trader.read_snapshot()[0],
                                     memory.minutes_since_last(moment) if memory else None)
                    picture = (tuple(ok for ok, _, _ in rows[0]), tuple((side, tuple(ok for ok, _, _ in part)) for side, part in rows[1].items()))
                    if picture != listed:
                        print(f"\n{moment:%H:%M:%S}  CONDITIONS CHANGED\n{checklist_text(rows, color=USE_COLOR)}")
                        listed = picture
                except Exception:  # noqa: BLE001 - the list is only information
                    pass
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
