"""Place ONE test order by hand (nothing is sent unless you add --confirm):

    python -m kite.place_order --side CE --strike 25400 --expiry 2026-12-29 --lots 1
    python -m kite.place_order --side PE --strike 25400 --expiry 2026-12-29 --lots 1 --order limit --price 80 --confirm
"""
import argparse
from datetime import date

from kite import client
from Rulebased_trading import journal
from Rulebased_trading.trader import HISTORY_DIR


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--side", choices=("CE", "PE"), required=True)
    p.add_argument("--strike", type=float, required=True)
    p.add_argument("--expiry", type=date.fromisoformat, required=True)
    p.add_argument("--lots", type=int, default=1)
    p.add_argument("--order", choices=("market", "limit"), default="market")
    p.add_argument("--price", type=float, help="limit price (default: last price + limit_buffer)")
    p.add_argument("--intraday", action="store_true")
    p.add_argument("--confirm", action="store_true", help="really send it")
    a = p.parse_args()
    kite = client.Kite(access_token=client.load_token())
    symbol, lot = client.option_symbol(kite.instruments(), a.side, a.strike, a.expiry)
    qty = lot * a.lots
    price = None
    if a.order == "limit":
        price = a.price or kite.ltp(symbol) + kite.config["limit_buffer"]
    print(f"BUY {symbol} · {qty} qty ({a.lots} lot) · {a.order.upper()}" + (f" @ {price:.2f}" if price else "")
          + (" · intraday MIS" if a.intraday else " · NRML"))
    if not a.confirm:
        print("Dry run: nothing sent. Add --confirm to place it.")
        return
    now = journal.now_ist()
    record = {"date": f"{now:%Y-%m-%d}", "time": f"{now:%H:%M:%S}", "side": a.side, "strike": a.strike, "expiry": a.expiry.isoformat(),
              "scrip_code": symbol, "qty": qty, "lots": a.lots, "product": "intraday" if a.intraday else "delivery/NRML",
              "mode": "LIVE", "broker": "Zerodha"}
    context = {"kind": "manual-script", "source": "kite.place_order", "decided_at": f"{now:%Y-%m-%d %H:%M:%S}",
               "reason": f"Placed by hand with kite.place_order ({symbol}, {a.order})"}
    try:
        order_id = kite.place_order(symbol, qty, a.order, price, a.intraday)
    except client.KiteError as error:
        journal.record(dict(record, result=f"failed: {error}"), HISTORY_DIR, context)
        raise
    journal.record(dict(record, broker_order_id=order_id, result="sent"), HISTORY_DIR, context)
    print("Order id:", order_id, "(saved in the journal as Zerodha)")


if __name__ == "__main__":
    try:
        main()
    except client.KiteError as error:
        raise SystemExit(f"Kite: {error}")
