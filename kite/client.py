"""Small Kite Connect REST client (plain `requests`, no extra package). Docs: https://kite.trade/docs/connect/v3/"""
import configparser
import csv
import hashlib
import os
import io
import json
from datetime import date, datetime
from pathlib import Path

import requests

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "kite_config.ini"
TOKEN = HERE / "kite_token.json"
INSTRUMENTS = HERE / "instruments_cache.csv"
ROOT = "https://api.kite.trade"
LOGIN = "https://kite.zerodha.com/connect/login"


class KiteError(RuntimeError):
    pass


def load_config(path=None):
    parser = configparser.ConfigParser(interpolation=None)
    path = Path(path or CONFIG)
    if not parser.read(path) or not parser.has_section("kite"):
        raise KiteError(f"Cannot read [kite] in {path}. Copy kite_config.example.ini to kite_config.ini and fill it in.")
    section = parser["kite"]
    return {"api_key": section["api_key"].strip(), "api_secret": section["api_secret"].strip(),
            "market_protection": section.getfloat("market_protection", 2.0),
            "limit_buffer": section.getfloat("limit_buffer", 0.5)}


def checksum(api_key, request_token, api_secret):
    return hashlib.sha256((api_key + request_token + api_secret).encode()).hexdigest()


def token_from_text(text):
    """The request_token from the pasted redirect URL (or the bare token)."""
    text = text.strip()
    if "request_token=" in text:
        text = text.split("request_token=", 1)[1].split("&", 1)[0]
    return text


def save_token(access_token, path=None, today=None):
    Path(path or TOKEN).write_text(json.dumps({"day": (today or date.today()).isoformat(), "access_token": access_token}),
                                   encoding="utf-8")


def load_token(path=None, today=None):
    """Today's access token, or None. Kite tokens expire every morning (about 6 am), so a token from an earlier day is ignored."""
    try:
        data = json.loads(Path(path or TOKEN).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data.get("access_token") if data.get("day") == (today or date.today()).isoformat() else None


class Kite:
    def __init__(self, config=None, access_token=None, session=None):
        self.config = config or load_config()
        self.access_token = access_token
        self.session = session or requests.Session()
        self.session.headers["X-Kite-Version"] = "3"

    # --- login -------------------------------------------------------------------------------------------------------
    def login_url(self):
        return f"{LOGIN}?v=3&api_key={self.config['api_key']}"

    def generate_session(self, request_token):
        body = {"api_key": self.config["api_key"], "request_token": request_token,
                "checksum": checksum(self.config["api_key"], request_token, self.config["api_secret"])}
        data = self._send("POST", "/session/token", data=body, auth=False)
        self.access_token = data["access_token"]
        return data

    def _headers(self):
        if not self.access_token:
            raise KiteError("Not logged in: run  python -m kite.authentication.login  first.")
        return {"Authorization": f"token {self.config['api_key']}:{self.access_token}"}

    def _send(self, method, path, auth=True, **kwargs):
        try:
            response = self.session.request(method, ROOT + path, headers=self._headers() if auth else None, timeout=10, **kwargs)
        except requests.RequestException as error:
            raise KiteError(f"no clear answer from Kite ({error})") from error
        if "json" not in response.headers.get("Content-Type", ""):
            return response.text
        payload = response.json()
        if payload.get("status") != "success":
            raise KiteError(f"{payload.get('error_type', 'error')}: {payload.get('message', payload)}")
        return payload["data"]

    # --- reading -----------------------------------------------------------------------------------------------------
    def profile(self):
        return self._send("GET", "/user/profile")

    def ltp(self, symbol, exchange="NFO"):
        data = self._send("GET", "/quote/ltp", params={"i": f"{exchange}:{symbol}"})
        return float(data[f"{exchange}:{symbol}"]["last_price"])

    def day_quote(self, symbol, exchange="NFO"):
        """(last price, today's open) of one instrument."""
        data = self._send("GET", "/quote/ohlc", params={"i": f"{exchange}:{symbol}"})[f"{exchange}:{symbol}"]
        return float(data["last_price"]), float((data.get("ohlc") or {})["open"])

    def orders(self):
        return self._send("GET", "/orders")

    def instruments(self, exchange="NFO", refresh=False, today=None):
        """Instrument list (cached once per day, it is large)."""
        today = today or date.today()
        cache = INSTRUMENTS if exchange == "NFO" else INSTRUMENTS.with_name(f"instruments_cache_{exchange}.csv")
        if not refresh and cache.exists() and date.fromtimestamp(cache.stat().st_mtime) == today:
            return list(csv.DictReader(io.StringIO(cache.read_text(encoding="utf-8"))))
        text = self._send("GET", f"/instruments/{exchange}")
        cache.write_text(text, encoding="utf-8")
        return list(csv.DictReader(io.StringIO(text)))

    # --- orders ------------------------------------------------------------------------------------------------------
    def positions(self):
        return self._send("GET", "/portfolio/positions")["net"]

    def cancel_order(self, variety, order_id):
        return str(self._send("DELETE", f"/orders/{variety}/{order_id}")["order_id"])

    def place_order(self, symbol, qty, order_type="MARKET", price=None, intraday=False, side="BUY", tag="fp",
                    exchange="NFO", product=None, trigger=None):
        """Send one regular order on NFO. MARKET carries the market protection Zerodha requires; LIMIT needs a price;
        SL (stop-loss limit) needs a trigger and a price."""
        order_type = order_type.upper()
        body = {"exchange": exchange, "tradingsymbol": symbol, "transaction_type": side, "quantity": int(qty),
                "product": product or ("MIS" if intraday else "NRML"), "order_type": order_type, "validity": "DAY", "tag": tag[:20]}
        if order_type == "LIMIT":
            if not price or price <= 0:
                raise KiteError("a limit order needs a price")
            body["price"] = f"{round(round(float(price) / 0.05) * 0.05, 2):.2f}"
        elif order_type == "SL":
            if not (price and trigger and price > 0 and trigger > 0):
                raise KiteError("a stop-loss limit order needs a trigger price and a price")
            body["price"], body["trigger_price"] = _tick(price), _tick(trigger)
        elif order_type == "MARKET":
            body["market_protection"] = self.config["market_protection"]
        else:
            raise KiteError(f"unsupported order type {order_type}")
        return str(self._send("POST", "/orders/regular", data=body)["order_id"])

    def modify_stop(self, variety, order_id, trigger, price):
        """Move a pending stop-loss limit order (same order id)."""
        data = {"order_type": "SL", "trigger_price": _tick(trigger), "price": _tick(price)}
        return str(self._send("PUT", f"/orders/{variety}/{order_id}", data=data)["order_id"])

    def check_stop_support(self):
        return None   # the API always has trigger_price


def _tick(value):
    return f"{round(round(float(value) / 0.05) * 0.05, 2):.2f}"


def option_symbol(instruments, side, strike, expiry):
    """The Kite tradingsymbol and lot size of a NIFTY option, from the instrument list (expiry: date)."""
    for row in instruments:
        if (row.get("name") == "NIFTY" and row.get("instrument_type") == side and row.get("segment") == "NFO-OPT"
                and float(row["strike"]) == float(strike) and row["expiry"][:10] == expiry.isoformat()):
            return row["tradingsymbol"], int(row["lot_size"])
    raise KiteError(f"No NIFTY {strike:g} {side} expiring {expiry} in Kite's instrument list")


def sensex_expiries(instruments, today=None):
    """Upcoming expiries (dates, nearest first, today included) of the SENSEX options on BFO."""
    today = today or date.today()
    found = {date.fromisoformat(r["expiry"][:10]) for r in instruments
             if r.get("name") == "SENSEX" and r.get("segment") == "BFO-OPT" and r.get("expiry")}
    return sorted(d for d in found if d >= today)


def sensex_option(instruments, side, strike, expiry):
    """(tradingsymbol, lot size) of a SENSEX option on BFO (expiry: date)."""
    for row in instruments:
        if (row.get("name") == "SENSEX" and row.get("instrument_type") == side and row.get("segment") == "BFO-OPT"
                and float(row["strike"]) == float(strike) and row["expiry"][:10] == expiry.isoformat()):
            return row["tradingsymbol"], int(row["lot_size"])
    raise KiteError(f"No SENSEX {strike:g} {side} expiring {expiry} in Kite's BFO instrument list")


def using_cli():
    """True when the programs should talk to Kite through the official Kite CLI (set KITE_VIA=cli; see kite/cli)."""
    return os.environ.get("KITE_VIA", "").strip().lower() == "cli"


def connect():
    """The Kite object every program uses: the API client with today's token, or the CLI wrapper."""
    if using_cli():
        from kite.cli.kitecli import CliKite
        return CliKite()
    return Kite(access_token=load_token())


def check_config():
    """Stop early with a clear message when the API keys are missing (not needed through the CLI)."""
    return None if using_cli() else load_config()
