"""Read-only check of the 5paisa WebSocket feed for NIFTY, its near future and ATM options.

Run it in market hours, with the dashboard and the live trader STOPPED (one login, one feed):

    python -m Option_chain.ws_feed_check              # 90 seconds
    python -m Option_chain.ws_feed_check --seconds 180

It places no orders. It subscribes to the NIFTY index, the near-month future, the CE and PE of the
ATM strike +- 3 strikes (nearest expiry) and one stock (RELIANCE) as a control. After 20 seconds it
subscribes to 2 more strikes on the already open connection (to prove a late subscription works).
Every 5 seconds it also asks the REST feed for the same prices and compares them.

The report is printed and saved to data/diagnostics/ws_feed_check_<time>.txt. Send me that file.
"""
import argparse
import json
import statistics
import threading
import time
from datetime import datetime
from pathlib import Path

from Option_chain import synthetic_future as core
from Option_chain import synthetic_future_panel as panel

REPORT_DIR = Path(__file__).resolve().parents[1] / "data" / "diagnostics"
CONTROL_STOCK = {"name": "RELIANCE", "Exch": "N", "ExchType": "C", "ScripCode": 2885}
PRICE_KEYS = ("LastRate", "PClose", "OpenRate", "High", "Low")
OI_HINTS = ("oi", "openinterest", "open_interest")
LATE_AFTER_SECONDS = 20
COMPARE_EVERY_SECONDS = 5


def _decode(raw):
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    data = [data] if isinstance(data, dict) else data
    return [t for t in data if isinstance(t, dict)] if isinstance(data, list) else []


def _spread(values):
    if not values:
        return "-"
    return f"min {min(values):.0f} / median {statistics.median(values):.0f} / max {max(values):.0f}"


class Collector:
    """Counts what the feed sends. No network here, so it can be tested."""

    def __init__(self):
        self.ticks = {}        # token -> list of (seconds since start, tick)
        self.keys = set()
        self.samples = {}      # token -> first tick seen
        self.messages = 0
        self.bad = 0
        self.first_messages = []
        self.started = None
        self.latest = {}       # token -> (seconds, LastRate)

    def start(self, now):
        self.started = now

    def on_message(self, raw, now):
        self.messages += 1
        if len(self.first_messages) < 3:
            self.first_messages.append(str(raw)[:400])
        ticks = _decode(raw)
        if not ticks:
            self.bad += 1
        seconds = now - (self.started if self.started is not None else now)
        for tick in ticks:
            try:
                token = int(tick.get("Token"))
            except (TypeError, ValueError):
                self.bad += 1
                continue
            self.ticks.setdefault(token, []).append((seconds, tick))
            self.samples.setdefault(token, tick)
            self.keys.update(tick)
            rate = tick.get("LastRate")
            if rate:
                self.latest[token] = (seconds, float(rate))

    def gaps_ms(self, token):
        times = [t for t, _ in self.ticks.get(token, [])]
        return [(b - a) * 1000 for a, b in zip(times, times[1:])]

    def price_changes(self, token):
        rates = [float(t.get("LastRate") or 0) for _, t in self.ticks.get(token, [])]
        return sum(1 for a, b in zip(rates, rates[1:]) if a != b)


def report(collector, names, seconds, compares, rest_ms, late_tokens, notes):
    lines = [f"WebSocket feed check · {datetime.now():%Y-%m-%d %H:%M:%S} · ran {seconds:.0f}s", ""]
    lines += notes
    lines.append(f"Messages received: {collector.messages} (unreadable: {collector.bad})")
    lines.append("")
    lines.append(f"{'instrument':<22}{'ticks':>6}{'per sec':>9}{'price changes':>15}   gap between ticks (ms)")
    for token, name in names.items():
        count = len(collector.ticks.get(token, []))
        rate = count / seconds if seconds else 0
        late = " (added late)" if token in late_tokens else ""
        lines.append(f"{name + late:<22}{count:>6}{rate:>9.2f}{collector.price_changes(token):>15}   "
                     f"{_spread(collector.gaps_ms(token))}")
    lines.append("")
    lines.append("Fields seen in ticks: " + (", ".join(sorted(collector.keys)) or "none"))
    oi = [k for k in collector.keys if any(h in k.lower() for h in OI_HINTS)]
    lines.append("Open-interest field in WebSocket ticks: " + (", ".join(oi) if oi else "NOT FOUND"))
    missing = [k for k in PRICE_KEYS if k not in collector.keys]
    lines.append("Price fields missing: " + (", ".join(missing) if missing else "none"))
    lines.append("")
    if compares:
        equal = sum(1 for c in compares if c["diff"] == 0)
        lines.append(f"REST vs WebSocket price, {len(compares)} comparisons: "
                     f"{equal} exactly equal, {len(compares) - equal} different")
        worst = max(compares, key=lambda c: abs(c["diff"]))
        lines.append(f"Largest difference: {worst['name']} REST {worst['rest']} vs WebSocket {worst['ws']}"
                     f" (WebSocket price was {worst['age']:.1f}s old)")
        lines.append(f"REST request time (ms): {_spread(rest_ms)}")
    else:
        lines.append("REST vs WebSocket: no comparison was possible")
    lines += ["", "One sample tick per instrument:"]
    for token, name in names.items():
        sample = collector.samples.get(token)
        lines.append(f"  {name}: {json.dumps(sample) if sample else 'NO TICK RECEIVED'}")
    lines += ["", "First raw messages:"] + [f"  {m}" for m in collector.first_messages]
    return "\n".join(lines)


def build_requests(contracts, futures, spot, today=None, late=False):
    """({token: name}, [subscription items]). late=True gives the 2 extra strikes for the late test."""
    expiries = core.upcoming_expiries(contracts, today=today, limit=1)
    if not expiries:
        raise RuntimeError("scrip_master.csv has no NIFTY expiry from today on. "
                           "Refresh it: python Cache/cachefile.py --refresh-cache")
    expiry = expiries[0]
    atm = core.atm_strike(spot)
    steps = (4, -4) if late else range(-3, 4)
    names, items = {}, []

    def add(name, exch_type, code):
        names[code] = name
        items.append({"Exch": "N", "ExchType": exch_type, "ScripCode": code})

    if not late:
        add("NIFTY index", "C", core.SPOT_REQUEST["ScripCode"])
        add(CONTROL_STOCK["name"], CONTROL_STOCK["ExchType"], CONTROL_STOCK["ScripCode"])
        future = panel.near_future(futures, today)
        if future:
            add(f"NIFTY FUT {future[0]:%d%b}", "D", future[1])
    for k in steps:
        strike = atm + core.STRIKE_STEP * k
        pair = core.option_codes(contracts, expiry, strike)
        if pair:
            add(f"{strike} CE", "D", pair[0])
            add(f"{strike} PE", "D", pair[1])
    return names, items


def run(client, seconds, log=print):
    contracts, futures = core.load_contracts(), panel.load_futures()
    spot = core.fetch_quotes(client, [core.SPOT_REQUEST]).get(core.SPOT_REQUEST["ScripCode"], {}).get("LastRate")
    if not spot:
        raise RuntimeError("No NIFTY spot price from REST. Is the market open and is the token valid?")
    names, items = build_requests(contracts, futures, float(spot))
    late_names, late_items = build_requests(contracts, futures, float(spot), late=True)
    log(f"NIFTY spot {spot}; subscribing to {len(items)} instruments, {len(late_items)} more after "
        f"{LATE_AFTER_SECONDS}s. Running {seconds}s ...")

    collector, notes = Collector(), []
    collector.start(time.monotonic())
    opened = threading.Event()

    def worker():
        try:
            client.connect(client.Request_Feed("mf", "s", items))
            if client.ws is None:
                raise RuntimeError("5paisa did not create a WebSocket")
            on_open = client.ws.on_open

            def handle_open(ws):
                if on_open:
                    on_open(ws)
                opened.set()
            client.ws.on_open = handle_open
            client.receive_data(lambda _ws, message: collector.on_message(message, time.monotonic()))
        except Exception as error:  # reported below
            notes.append(f"WebSocket thread stopped: {type(error).__name__}: {error}")

    threading.Thread(target=worker, daemon=True).start()
    compares, rest_ms, late_sent, last_compare = [], [], False, 0.0
    all_names = {**names}
    try:
        while time.monotonic() - collector.started < seconds:
            time.sleep(0.2)
            elapsed = time.monotonic() - collector.started
            if not late_sent and elapsed >= LATE_AFTER_SECONDS and opened.is_set():
                late_sent = True
                try:
                    client.ws.send(json.dumps(client.Request_Feed("mf", "s", late_items)))
                    all_names.update(late_names)
                    notes.append(f"Late subscription of {len(late_items)} instruments sent at {elapsed:.0f}s.")
                except Exception as error:
                    notes.append(f"Late subscription FAILED: {type(error).__name__}: {error}")
            if elapsed - last_compare >= COMPARE_EVERY_SECONDS:
                last_compare = elapsed
                asked = [{"Exch": "N", "ExchType": "D" if code not in (2885, 999920000) else "C", "ScripCode": code}
                         for code in list(all_names)[:20]]
                began = time.monotonic()
                try:
                    rest = core.fetch_quotes(client, asked)
                except Exception as error:
                    notes.append(f"REST request failed: {type(error).__name__}: {error}")
                    continue
                rest_ms.append((time.monotonic() - began) * 1000)
                now = time.monotonic() - collector.started
                for code, tick in rest.items():
                    seen = collector.latest.get(code)
                    rest_price = float(tick.get("LastRate") or 0)
                    if seen and rest_price:
                        compares.append({"name": all_names.get(code, code), "rest": rest_price, "ws": seen[1],
                                         "diff": round(rest_price - seen[1], 2), "age": now - seen[0]})
    except KeyboardInterrupt:
        notes.append("Stopped early with Ctrl+C.")
    finally:
        try:
            client.close_data()
        except Exception:
            pass
    elapsed = time.monotonic() - collector.started
    if not opened.is_set():
        notes.append("The WebSocket never reported 'open'.")
    return report(collector, all_names, elapsed, compares, rest_ms, set(late_names), notes)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=int, default=90)
    seconds = parser.parse_args().seconds
    from Authentication.User_info import create_client_with_access_token, read_config  # needs py5paisa
    cred, token, code = read_config()
    client = create_client_with_access_token(cred, token, code)
    if client is None:
        return
    text = run(client, seconds)
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / f"ws_feed_check_{datetime.now():%Y%m%d_%H%M%S}.txt"
    path.write_text(text, encoding="utf-8")
    print("\n" + text + f"\n\nSaved to {path}")


if __name__ == "__main__":
    main()
