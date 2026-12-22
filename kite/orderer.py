"""KiteOrderer: the same small interface as Rulebased_trading/fast_order.FastOrderer (place / warm), but it sends the order to
Zerodha. The rules code still talks in 5paisa scrip codes; each code is translated to the matching Kite option contract."""
import time
from datetime import date

from kite import client
from Rulebased_trading import journal


class KiteOrderer:
    def __init__(self, order_type="MARKET", kite=None, instruments=None):
        self.order_type = order_type.upper()
        if self.order_type not in ("MARKET", "LIMIT"):
            raise client.KiteError("order type must be MARKET or LIMIT")
        self.kite = kite or client.Kite(access_token=client.load_token())
        self.kite.profile()   # fails clearly when today's login is missing or expired
        self.instruments = instruments if instruments is not None else self.kite.instruments()
        self.symbols = {}

    def warm(self):
        try:
            self.kite.session.get(client.ROOT, timeout=5)
        except Exception:  # noqa: BLE001
            pass

    def symbol_for(self, scrip_code):
        code = str(scrip_code)
        if code not in self.symbols:
            found = journal.contracts_for([code]).get(code)
            if not found or not found[1]:
                raise client.KiteError(f"scrip code {code} is not in scrip_master.csv")
            side, strike, expiry = found
            self.symbols[code] = client.option_symbol(self.instruments, side, strike, date.fromisoformat(expiry))
        return self.symbols[code]

    def place(self, scrip_code, qty, intraday=False):
        """Send one BUY. Returns (ok, broker_order_id, message, milliseconds). Never retries: after an unclear answer the
        order may exist, so the message tells you to look at the Kite order book."""
        started = time.perf_counter()
        try:
            symbol, _lot = self.symbol_for(scrip_code)
            price = None
            if self.order_type == "LIMIT":
                price = self.kite.ltp(symbol) + self.kite.config["limit_buffer"]
            order_id = self.kite.place_order(symbol, qty, self.order_type, price, intraday)
            ms = (time.perf_counter() - started) * 1000
            what = f"{self.order_type} {symbol}" + (f" @ {price:.2f}" if price else "")
            return True, order_id, f"accepted ({what})", ms
        except client.KiteError as error:
            ms = (time.perf_counter() - started) * 1000
            text = str(error)
            if text.startswith("no clear answer"):
                text += " - CHECK the Kite order book before trying again"
            return False, "", text, ms
