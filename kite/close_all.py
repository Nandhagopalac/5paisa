"""CLOSE EVERYTHING on Kite, as fast as possible:   python -m kite.close_all

1. reads the orders and the positions at the same time
2. sends at once, in one batch: every open order cancelled (regular, limit, stop-loss, AMO ...) and every open position closed
   with a MARKET order on the opposite side (long -> SELL, short -> BUY)
3. checks the positions again and repeats once if something is left

It closes AT ONCE (no question). --ask asks for one key first; --dry-run only shows what it would do. REAL orders."""
import argparse
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from kite import client

FINISHED = {"COMPLETE", "CANCELLED", "REJECTED"}
WORKERS = 8   # Kite allows 10 orders a second


def open_orders(orders):
    """[(variety, order_id, description)] of the orders that are still alive."""
    return [(o.get("variety") or "regular", o["order_id"],
             f"{o.get('transaction_type')} {o.get('quantity')} {o.get('tradingsymbol')} {o.get('order_type')} [{o.get('status')}]")
            for o in orders if str(o.get("status", "")).upper() not in FINISHED]


def exits(positions):
    """[(exchange, symbol, side, qty, product)]: the market order that closes each open position."""
    result = []
    for p in positions:
        qty = int(p.get("quantity") or 0)
        if qty:
            result.append((p["exchange"], p["tradingsymbol"], "SELL" if qty > 0 else "BUY", abs(qty), p["product"]))
    return result


def _run(label, jobs, work):
    """Run every job at once; return the list of (label, ok, message)."""
    def one(job):
        text = label(job)
        try:
            return text, True, work(job)
        except client.KiteError as error:
            return text, False, str(error)
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return list(pool.map(one, jobs))


def _read(kite):
    """(orders, positions) read at the same time (each one is a separate call to Kite)."""
    with ThreadPoolExecutor(max_workers=2) as pool:
        orders, positions = pool.submit(kite.orders), pool.submit(kite.positions)
        return orders.result(), positions.result()


def close_all(kite, dry_run=False, out=print, only=None):
    """Cancel all orders AND close all positions in the same moment (one batch, everything at once), then check and repeat
    once if something is left (that also buys back anything a stop sold at the same moment). Returns how many things failed.
    only(exchange, symbol) -> bool limits it to some instruments (the daily loss limit closes the Sensex options only)."""
    started = time.perf_counter()
    failed = 0
    for round_number in (1, 2):
        raw_orders, raw_positions = _read(kite)
        if only is not None:
            raw_orders = [o for o in raw_orders if only(o.get("exchange"), o.get("tradingsymbol"))]
            raw_positions = [p for p in raw_positions if only(p.get("exchange"), p.get("tradingsymbol"))]
        orders, positions = open_orders(raw_orders), exits(raw_positions)
        if not orders and not positions:
            out("Nothing open." if round_number == 1 else "Everything is closed.")
            break
        for _, _, text in orders:
            out(f"  cancel  {text}")
        for exchange, symbol, side, qty, product in positions:
            out(f"  close   {side} {qty} {symbol} MARKET ({product})")
        if dry_run:
            out("Dry run: nothing sent.")
            return 0
        jobs = [(f"cancel {o[2]}", lambda o=o: kite.cancel_order(o[0], o[1])) for o in orders]
        jobs += [(f"close {x[2]} {x[3]} {x[1]}",
                  lambda x=x: kite.place_order(x[1], x[3], "MARKET", side=x[2], exchange=x[0], product=x[4], tag="closeall"))
                 for x in positions]
        results = _run(lambda job: job[0], jobs, lambda job: job[1]())
        for text, ok, message in results:
            out(f"  {'OK    ' if ok else 'FAILED'} {text}" + ("" if ok else f" - {message}"))
        failed += sum(not ok for _, ok, _ in results)
        if round_number == 1:
            out(f"All orders sent in {(time.perf_counter() - started) * 1000:.0f} ms - checking that everything is closed ...")
            time.sleep(0.3)   # let the exchange book the fills before checking again
    out(f"Done in {time.perf_counter() - started:.1f} s" + (f" · {failed} FAILED - check the Kite app now" if failed else ""))
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--ask", action="store_true", help="ask for one key first (default: close at once)")
    parser.add_argument("--yes", action="store_true", help="(kept for old shortcuts: closing at once is the default now)")
    parser.add_argument("--dry-run", action="store_true", help="only show what would be done")
    args = parser.parse_args()
    kite = client.connect()
    if args.ask and not args.dry_run:
        for _, _, text in open_orders(kite.orders()):
            print(f"  open order: {text}")
        for e, symbol, side, qty, product in exits(kite.positions()):
            print(f"  open position: will {side} {qty} {symbol} ({product})")
        print("CLOSE EVERYTHING above with real orders?  Press ANY key to close now (Esc or N to stop): ", end="", flush=True)
        try:
            import msvcrt
            key = msvcrt.getwch()
        except ImportError:
            key = input()[:1]
        print()
        if key in ("\x1b", "\x03") or key.lower() == "n":
            sys.exit("Stopped. Nothing sent.")
    sys.exit(1 if close_all(kite, args.dry_run) else 0)


if __name__ == "__main__":
    try:
        main()
    except client.KiteError as error:
        raise SystemExit(f"Kite: {error}")
