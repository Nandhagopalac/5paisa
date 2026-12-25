"""Place ONE BSE SENSEX option order by hand on Zerodha Kite (MARKET order, exchange BFO). It asks for side, strike, expiry,
lots, MIS/NRML, shows the exact contract, quantity and last price, and sends only after you type y:

    python -m kite.bse.manual_order.place_order

Outside market hours it still looks up the contract and the last price (so you can check the symbol and quantity), but Kite
refuses a market order when the exchange is closed - you will see Kite's own answer."""
import argparse
from datetime import date

from kite import client
from Rulebased_trading import journal
from Rulebased_trading.trader import HISTORY_DIR


def ask(text, default=None):
    answer = input(f"{text}" + (f" [{default}]" if default not in (None, "") else "") + ": ").strip()
    return answer or (str(default) if default is not None else "")


def run(kite, ask=ask, say=print):
    """The whole dialogue. Returns the Kite order id, or None when nothing was sent."""
    instruments = kite.instruments("BFO")
    expiries = client.sensex_expiries(instruments)
    if not expiries:
        raise client.KiteError("no upcoming SENSEX expiry in Kite's BFO instrument list")
    try:
        spot = kite.ltp("SENSEX", "BSE")
        say(f"Sensex now {spot:.2f}")
        suggestion = int(round(spot / 100.0)) * 100
    except client.KiteError as error:
        spot, suggestion = None, None
        say(f"(Sensex level not available: {error})")
    side = ask("Side CE or PE").upper()
    if side not in ("CE", "PE"):
        raise client.KiteError("side must be CE or PE")
    strike = float(ask("Strike (a multiple of 100)", suggestion))
    expiry = date.fromisoformat(ask("Expiry (YYYY-MM-DD)", expiries[0].isoformat()))
    lots = int(ask("Lots", 1))
    intraday = ask("Intraday MIS? y/n", "y").lower().startswith("y")
    symbol, lot = client.sensex_option(instruments, side, strike, expiry)
    qty = lot * lots
    try:
        last = kite.ltp(symbol, "BFO")
        price_text = f"last price {last:.2f} (about {last * qty:,.0f} for {qty} qty)"
    except client.KiteError as error:
        price_text = f"last price not available ({error})"
    say(f"BUY {symbol} · {qty} qty ({lots} lot x {lot}) · MARKET · {'intraday MIS' if intraday else 'NRML'} · {price_text}")
    if ask("Send this REAL market order? type y to send").lower() != "y":
        say("Nothing sent.")
        return None
    now = journal.now_ist()
    record = {"date": f"{now:%Y-%m-%d}", "time": f"{now:%H:%M:%S}", "side": side, "strike": strike, "expiry": expiry.isoformat(),
              "scrip_code": symbol, "qty": qty, "lots": lots, "spot": spot or "",
              "product": "intraday" if intraday else "delivery/NRML", "mode": "LIVE", "broker": "Zerodha"}
    context = {"kind": "manual-script", "source": "kite.bse.manual_order", "decided_at": f"{now:%Y-%m-%d %H:%M:%S}",
               "reason": f"Placed by hand with kite.bse.manual_order ({symbol}, MARKET)"}
    try:
        order_id = kite.place_order(symbol, qty, "MARKET", None, intraday, exchange="BFO", tag="bsemanual")
    except client.KiteError as error:
        journal.record(dict(record, result=f"failed: {error}"), HISTORY_DIR, context)
        raise
    journal.record(dict(record, broker_order_id=order_id, result="sent"), HISTORY_DIR, context)
    say(f"Order id: {order_id} (saved in the journal as Zerodha)")
    return order_id


def main():
    argparse.ArgumentParser(description=__doc__.split("\n")[0]).parse_args()
    journal.BROKER = "Zerodha"
    client.load_config()
    kite = client.Kite(access_token=client.load_token())
    kite.profile()
    run(kite)


if __name__ == "__main__":
    try:
        main()
    except (client.KiteError, ValueError) as error:
        raise SystemExit(f"Kite: {error}")
