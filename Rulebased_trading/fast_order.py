"""Fast order sender: logs in once at start-up, keeps a warm HTTPS connection, sends the order in-process.

Your Order/market/Place_marketorder.py is NOT changed; its token check and IP-hint helpers are reused.
Starting that script for every order costs ~1-2 s (Python start-up, imports, config + token read, new TLS
connection). Here all of that is done once before the first order, so only the single HTTP call is left.
"""
import configparser
import importlib.util
import json
import os
import time
from pathlib import Path

import requests

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = PROJECT_ROOT / "Order" / "market" / "Place_marketorder.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("place_marketorder", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FastOrderer:
    def __init__(self, config_path=None):
        self.script = _load_script()
        path = Path(config_path or os.environ.get("FP_CONFIG", PROJECT_ROOT / "config.ini"))
        parser = configparser.ConfigParser(interpolation=None)
        if not parser.read(path) or not parser.has_section("5paise_login"):
            raise RuntimeError(f"cannot read [5paise_login] in {path}")
        settings = parser["5paise_login"]
        self.app_key = settings["USER_KEY"].strip()
        self.token = settings.get("access_token", "").strip()
        if not self.script.token_valid(self.token):
            raise RuntimeError("saved access token is missing/expired (log in once with the normal order script)")
        self.session = requests.Session()
        self.session.headers.update({"Content-Type": "application/json", "Authorization": f"bearer {self.token}"})
        self.warm()

    def warm(self):
        """Open the TLS connection now so the real order does not pay for it."""
        try:
            self.session.get("https://Openapi.5paisa.com/", timeout=5)
        except requests.RequestException:
            pass

    def place(self, scrip_code, qty, intraday=False):
        """Send one BUY market order. Returns (ok, broker_order_id, message, milliseconds)."""
        body = {"Exchange": "N", "ExchangeType": "D", "ScripCode": str(scrip_code), "Price": "0",
                "StopLossPrice": "0", "OrderType": "Buy", "Qty": qty, "DisQty": "0", "IsIntraday": bool(intraday),
                "isMTF": False, "iOrderValidity": "0", "AHPlaced": "N",
                "RemoteOrderID": f"market{int(time.time())}", "AlgoID": "0"}
        started = time.perf_counter()
        try:
            response = self.session.post(self.script.URL, json={"head": {"key": self.app_key}, "body": body},
                                         timeout=10)
            ms = (time.perf_counter() - started) * 1000
            print(f"   HTTP {response.status_code} in {ms:.0f} ms")
            result = response.json()
        except (requests.RequestException, ValueError) as error:
            ms = (time.perf_counter() - started) * 1000
            # a timeout may still have reached the exchange: never auto-retry, tell the user to look
            return False, "", f"no clear answer ({error}) - CHECK the 5paisa order book before trying again", ms
        print(json.dumps(result, indent=2))
        head, order = result.get("head") or {}, result.get("body") or {}
        if head.get("status") == "0" and order.get("Status") == 0:
            return True, str(order.get("BrokerOrderID", "")), "accepted", ms
        message = order.get("Message") or head.get("statusDescription") or "rejected"
        if self.script.is_ip_authorization_denial(message):
            message += " (this PC's public IP is not allow-listed for the API)"
        return False, "", str(message), ms
