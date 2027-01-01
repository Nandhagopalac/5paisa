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


def signed(side, qty):
    return qty if side == "BUY" else -qty


def close_all(kite, dry_run=False, out=print, only=None):
    """Cancel all orders AND close all positions in the same moment (one batch, everything at once), then check and repeat
    once if something is really left. The check never sells a position twice: Kite's position list can still show the old
    quantity a moment after the fill, so what this run already sent (and Kite did not reject) is counted as done.
    Returns how many things failed. only(exchange, symbol) -> bool limits it to some instruments."""
    started = time.perf_counter()
    failed = 0
    sent = {}        # (exchange, symbol) -> [(order_id, signed qty)] of the market orders this run sent
    for round_number in (1, 2):
        raw_orders, raw_positions = _read(kite)
        if only is not None:
            raw_orders = [o for o in raw_orders if only(o.get("exchange"), o.get("tradingsymbol"))]
            raw_positions = [p for p in raw_positions if only(p.get("exchange"), p.get("tradingsymbol"))]
        status = {str(o.get("order_id")): str(o.get("status", "")).upper() for o in raw_orders}
        orders = open_orders(raw_orders)
        if round_number == 2:   # our own sells are alive orders now (or filled): never cancel them, never count them twice
            ours = {oid for ids in sent.values() for oid, _ in ids}
            orders = [o for o in orders if o[1] not in ours]
        positions = []
        for exchange, symbol, side, qty, product in exits(raw_positions):
            done = sum(q for oid, q in sent.get((exchange, symbol), []) if status.get(oid, "") not in ("REJECTED", "CANCELLED"))
            left = signed("BUY" if side == "SELL" else "SELL", qty) + done      # position as it will be once our sends are booked
            if left:
                positions.append((exchange, symbol, "SELL" if left > 0 else "BUY", abs(left), product))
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
        jobs = [(f"cancel {o[2]}", lambda o=o: kite.cancel_order(o[0], o[1]), None) for o in orders]
        jobs += [(f"close {x[2]} {x[3]} {x[1]}",
                  lambda x=x: kite.place_order(x[1], x[3], "MARKET", side=x[2], exchange=x[0], product=x[4], tag="closeall"),
                  (x[0], x[1], signed(x[2], x[3]))) for x in positions]
        results = _run(lambda job: job[0], jobs, lambda job: job[1]())
        for job, (text, ok, message) in zip(jobs, results):
            out(f"  {'OK    ' if ok else 'FAILED'} {text}" + ("" if ok else f" - {message}"))
            if ok and job[2]:
                sent.setdefault(job[2][:2], []).append((str(message), job[2][2]))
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
