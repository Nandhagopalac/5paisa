"""Zerodha's official Kite CLI (https://github.com/zerodha/kite-cli) behind the same methods as kite.client.Kite, so the BSE and
NIFTY traders, close_all and the journal sync work unchanged with it:  set KITE_VIA=cli  (the .cmd files in this folder do).

Why: the CLI signs in with your normal Zerodha login (kite auth login), so it needs neither the paid Kite Connect API plan nor a
registered static IP (Zerodha staff, kite-cli announcement thread) - the two things that stopped the API orders.

Every call is `kite --json <command>`; a write only goes out with --confirm, which this wrapper adds only inside place_order and
cancel_order (the CLI answers with a dry run otherwise). Nothing here retries an order."""
import json
import os
import shutil
import subprocess
import tempfile
from datetime import date
from pathlib import Path

from kite.client import KiteError

CACHE_DIR = Path(__file__).resolve().parents[1]


def _tick(value):
    return f"{round(round(float(value) / 0.05) * 0.05, 2):.2f}"


def find_binary():
    """KITE_CLI, then PATH, then the folder the Windows installer uses (it may not be on PATH in an older window)."""
    default = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "kite" / "kite.exe"
    return (os.environ.get("KITE_CLI") or shutil.which("kite") or shutil.which("kite.exe")
            or (str(default) if os.environ.get("LOCALAPPDATA") and default.exists() else "kite"))


class CliKite:
    """Same methods as kite.client.Kite (profile, ltp, orders, positions, cancel_order, instruments, place_order)."""

    config = {"market_protection": -1, "limit_buffer": 0.5}   # -1 = the CLI's automatic market protection

    def __init__(self, binary=None, runner=subprocess.run, timeout=20):
        self.binary, self.runner, self.timeout = binary or find_binary(), runner, timeout

    # --- the one place that talks to the program ---------------------------------------------------------------------
    def run(self, *args, timeout=None):
        """`kite --json ARGS`. Returns the parsed JSON. Raises KiteError with the CLI's own words."""
        command = [self.binary, "--json", *[str(a) for a in args]]
        try:
            done = self.runner(command, capture_output=True, text=True, timeout=timeout or self.timeout)
        except FileNotFoundError as error:
            raise KiteError("The Kite CLI is not installed (or not on PATH). Run kite\\cli\\install_kite_cli.cmd, then open a new window.") from error
        except subprocess.TimeoutExpired as error:
            raise KiteError(f"no clear answer from Kite (the CLI did not answer within {error.timeout:.0f} s)") from error
        out = (done.stdout or "").strip()
        try:
            data = json.loads(out) if out else None
        except ValueError:
            data = None
        if done.returncode != 0 or (isinstance(data, dict) and data.get("ok") is False):
            error = (data or {}).get("error", {}) if isinstance(data, dict) else {}
            kind, message = error.get("type", "Error"), error.get("message") or (done.stderr or out or "unknown error").strip()
            if kind == "MissingSession" or "session expired" in message.lower():
                raise KiteError("Not logged in today. Run kite\\cli\\LOGIN.cmd (kite auth login).")
            if kind in ("NetworkException", "CloudflareBlocked"):
                raise KiteError(f"no clear answer from Kite ({kind}: {message})")
            raise KiteError(f"{kind}: {message}")
        return data

    # --- reading ------------------------------------------------------------------------------------------------------
    def profile(self):
        """Fails clearly when today's login is missing or expired (margins is a cheap call that needs the session)."""
        self.run("user", "margins")
        return {}

    def ltp(self, symbol, exchange="NFO"):
        key = f"{exchange}:{symbol}"
        data = self.run("market", "ltp", key)
        entry = data.get(key) if isinstance(data, dict) else None
        if not entry:
            raise KiteError(f"no price for {key} in the CLI answer")
        return float(entry["last_price"])

    def day_quote(self, symbol, exchange="NFO"):
        """(last price, today's open) of one instrument (kite market quote: last_price and ohlc.open)."""
        key = f"{exchange}:{symbol}"
        data = self.run("market", "quote", key)
        entry = data.get(key) if isinstance(data, dict) else None
        try:
            return float(entry["last_price"]), float(entry["ohlc"]["open"])
        except (TypeError, KeyError, ValueError):
            raise KiteError(f"no price or open for {key} in the CLI answer")

    def orders(self):
        data = self.run("orders", "list")
        return data if isinstance(data, list) else []

    def positions(self):
        data = self.run("portfolio", "positions")
        if isinstance(data, dict):
            return data.get("net") or []
        return data if isinstance(data, list) else []

    def instruments(self, exchange="NFO", refresh=False, today=None):
        """Instrument rows (dicts of text, like the API's CSV). Cached once a day: the full list is large."""
        today = today or date.today()
        cache = CACHE_DIR / f"instruments_cache_cli_{exchange}.json"
        if not refresh and cache.exists() and date.fromtimestamp(cache.stat().st_mtime) == today:
            return json.loads(cache.read_text(encoding="utf-8"))
        rows = self._download_instruments(exchange)
        cache.write_text(json.dumps(rows), encoding="utf-8")
        return rows

    def _download_instruments(self, exchange):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "instruments.json"
            try:
                self.run("market", "instruments", "--exchange", exchange, "--out", target, timeout=120)
            except KiteError as error:
                if "unexpected argument" not in str(error) and "usage" not in str(error).lower():
                    raise
                self.run("market", "instruments", "--out", target, timeout=120)   # no --exchange flag in this version
            try:
                rows = json.loads(target.read_text(encoding="utf-8"))
            except (OSError, ValueError) as error:
                raise KiteError(f"the CLI did not write the instrument list ({error})") from error
        rows = rows.get("data", rows) if isinstance(rows, dict) else rows
        return [{k: ("" if v is None else str(v)) for k, v in row.items()} for row in rows
                if not row.get("exchange") or row.get("exchange") == exchange]

    # --- orders -------------------------------------------------------------------------------------------------------
    def place_order(self, symbol, qty, order_type="MARKET", price=None, intraday=False, side="BUY", tag="fp",
                    exchange="NFO", product=None, trigger=None):
        order_type = order_type.upper()
        args = ["orders", "place", "--exchange", exchange, "--tradingsymbol", symbol, "--transaction-type", side,
                "--order-type", order_type, "--quantity", int(qty), "--product", product or ("MIS" if intraday else "NRML"),
                "--validity", "DAY", "--tag", tag[:20]]
        if order_type == "LIMIT":
            if not price or price <= 0:
                raise KiteError("a limit order needs a price")
            args += ["--price", f"{round(round(float(price) / 0.05) * 0.05, 2):.2f}"]
        elif order_type == "SL":
            if not (price and trigger and price > 0 and trigger > 0):
                raise KiteError("a stop-loss limit order needs a trigger price and a price")
            args += ["--price", _tick(price), "--trigger-price", _tick(trigger)]
        elif order_type == "MARKET":
            args += ["--market-protection", self.config["market_protection"]]
        else:
            raise KiteError("order type must be MARKET, LIMIT or SL")
        data = self.run(*args, "--confirm")
        order_id = data.get("order_id") if isinstance(data, dict) else None
        if not order_id:
            raise KiteError(f"no clear answer from Kite (no order id in the CLI answer: {data!r}) - CHECK the Kite order book")
        return str(order_id)

    def modify_stop(self, variety, order_id, trigger, price):
        """Move a pending stop-loss limit order (same order id)."""
        data = self.run("orders", "modify", "--order-id", order_id, "--variety", variety, "--trigger-price", _tick(trigger),
                        "--price", _tick(price), "--confirm")
        return str(data.get("order_id", order_id)) if isinstance(data, dict) else str(order_id)

    def check_stop_support(self):
        """None when this CLI version has the flags the stop-loss needs, else a text saying which are missing (with its help)."""
        problems = []
        for command, flags in ((("orders", "place"), ("--trigger-price", "--order-type", "--price")),
                               (("orders", "modify"), ("--order-id", "--trigger-price", "--price"))):
            try:
                done = self.runner([self.binary, *command, "--help"], capture_output=True, text=True, timeout=self.timeout)
            except (OSError, subprocess.TimeoutExpired) as error:
                return f"could not run the Kite CLI ({error})"
            text = (done.stdout or "") + (done.stderr or "")
            missing = [f for f in flags if f not in text]
            if missing:
                problems.append(f"`kite {' '.join(command)}` has no {', '.join(missing)}. Its help says:\n{text.strip()[:1500]}")
        return "\n".join(problems) or None

    def cancel_order(self, variety, order_id):
        data = self.run("orders", "cancel", "--order-id", order_id, "--variety", variety, "--confirm")
        return str(data.get("order_id", order_id)) if isinstance(data, dict) else str(order_id)
