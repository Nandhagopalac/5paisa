"""Read-only check of the Kite CLI on this PC: shows what each command returns, so the traders can be trusted (or fixed).
Sends NO order.     python -m kite.cli.probe"""
import json

from kite.cli.kitecli import CliKite
from kite.client import KiteError


def show(title, call):
    print(f"\n== {title}")
    try:
        data = call()
    except KiteError as error:
        print("   FAILED:", error)
        return None
    text = json.dumps(data, indent=1, default=str)
    print("\n".join("   " + line for line in text.splitlines()[:14]) + ("\n   ..." if len(text.splitlines()) > 14 else ""))
    return data


def main():
    kite = CliKite()
    print("Kite CLI program:", kite.binary)
    show("session (kite user margins)", kite.profile)
    show("Sensex level (market ltp BSE:SENSEX)", lambda: {"BSE:SENSEX": kite.ltp("SENSEX", "BSE")})
    show("Nifty level (market ltp NSE:NIFTY 50)", lambda: {"NSE:NIFTY 50": kite.ltp("NIFTY 50", "NSE")})
    rows = show("instruments BFO (first SENSEX option)",
                lambda: next((r for r in kite.instruments("BFO", refresh=True) if r.get("name") == "SENSEX" and "OPT" in r.get("segment", "")), "none found"))
    if isinstance(rows, dict):
        print("   fields needed by the traders present:", all(k in rows for k in ("tradingsymbol", "strike", "expiry", "lot_size", "instrument_type", "segment", "name")))
    show("order book (orders list)", lambda: [{k: o.get(k) for k in ("order_id", "status", "tradingsymbol")} for o in kite.orders()][:5])
    show("positions (net)", lambda: [{k: p.get(k) for k in ("tradingsymbol", "quantity", "product")} for p in kite.positions()][:5])
    print("\nDone. Nothing was sent.")


if __name__ == "__main__":
    main()
