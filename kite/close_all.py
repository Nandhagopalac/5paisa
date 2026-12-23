"""CLOSE EVERYTHING on Kite, as fast as possible:   python -m kite.close_all

1. cancels every open order (regular, limit, stop-loss, AMO ...), all at the same time
2. closes every open position with a MARKET order on the opposite side (long -> SELL, short -> BUY), all at the same time
3. checks the positions again and repeats once if something is left

It asks for ONE key first (any key closes, Esc or N stops); --yes skips that; --dry-run only shows what it would do. REAL orders."""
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


def close_all(kite, dry_run=False, out=print):
    """Cancel all orders, then close all positions. Returns the number of things that failed."""
    started = time.perf_counter()
    failed = 0
    for round_number in (1, 2):
        orders, positions = open_orders(kite.orders()), exits(kite.positions())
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
        results = _run(lambda o: f"cancel {o[2]}", orders, lambda o: kite.cancel_order(o[0], o[1]))
        results += _run(lambda x: f"close {x[2]} {x[3]} {x[1]}", positions,
                        lambda x: kite.place_order(x[1], x[3], "MARKET", side=x[2], exchange=x[0], product=x[4], tag="closeall"))
        for text, ok, message in results:
            out(f"  {'OK    ' if ok else 'FAILED'} {text}" + ("" if ok else f" - {message}"))
        failed += sum(not ok for _, ok, _ in results)
        if round_number == 1:
            time.sleep(0.5)   # let the exchange book the fills before checking again
    out(f"Done in {time.perf_counter() - started:.1f} s" + (f" · {failed} FAILED - check the Kite app now" if failed else ""))
    return failed


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--yes", action="store_true", help="do not ask")
    parser.add_argument("--dry-run", action="store_true", help="only show what would be done")
    args = parser.parse_args()
    kite = client.Kite(access_token=client.load_token())
    if not args.dry_run and not args.yes:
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
