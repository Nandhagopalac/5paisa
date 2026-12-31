"""Automatic LIVE trader on Zerodha Kite. Exactly the same rules, limits and screen as the 5paisa automatic trader
(Rulebased_trading/auto.py, entry_rules.csv, the NiceGUI dashboard feeding it) - only the order goes to Kite.

    python -m kite.authentication.login                      (once a day)
    python -m kite.nifty.auto                       market orders (with market protection)
    python -m kite.nifty.auto --order limit         limit orders at last price + limit_buffer

It sends REAL orders by itself, only while auto_entry is "yes" on the Trading Rules page, only in market hours.
The 5paisa trader must not run at the same time (both would send orders)."""
import argparse
import sys

from kite import client, stoploss
from kite.nifty import orderer
from Rulebased_trading import auto as rules_auto
from Rulebased_trading import journal
from Rulebased_trading import fast_order


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0], add_help=False)
    parser.add_argument("--order", choices=("market", "limit"), default="market")
    mine, rest = parser.parse_known_args()
    if "-h" in rest or "--help" in rest:
        print(__doc__)
        return

    def make():
        return orderer.KiteOrderer(mine.order)

    client.check_config()   # stops here with a clear message when kite_config.ini is missing
    journal.BROKER = "Zerodha"   # every order of this program is journalled as Zerodha
    fast_order.FastOrderer = make   # auto.run builds its orderer from this name
    sys.argv = [sys.argv[0]] + rest
    print(f"KITE · {mine.order.upper()} orders")
    stoploss.StopWatcher(client.connect()).start()   # the Stop loss card of the Trading Rules page (off = it does nothing)
    try:
        rules_auto.main()
    except client.KiteError as error:
        raise SystemExit(f"Kite: {error}")


if __name__ == "__main__":
    main()
