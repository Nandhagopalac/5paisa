"""Headless engine of the NiceGUI front end (no NiceGUI or Streamlit import, so it can be tested alone).

One background thread asks for the prices a few times a second (WebSocket first, REST as the fallback, exactly
like the Streamlit app, using the same Option_chain code) and keeps the newest numbers in `snapshot()`.
The browser page only reads that snapshot and changes the cells whose values moved: no script rerun.

feed = "websocket": WebSocket for the NIFTY index, the ATM options and the 50 stocks, REST as the fallback.
feed = "rest":      the WebSocket is not started; everything comes from REST (for comparing the two).
feed = "demo":      made-up prices, to look at the screen outside market hours.
"""
import collections
import csv
import json
import re
import configparser
import queue
import threading
import time
from datetime import datetime
from pathlib import Path

import pandas as pd

from Option_chain import implied_vol as iv
from Option_chain import intrinsic_ranges
from Option_chain import live_prices
from Option_chain import quiet_py5paisa
from Option_chain import synthetic_future as sf
from Option_chain import synthetic_future_panel as sp
from Option_chain import synthetic_future_cum_intrinsic as ci
from NiceGUI_app import closes, legacy, panel_extra, profile, race_log, sensex_view, views, ws_volume
from Rulebased_trading import config as rules_config
from Rulebased_trading import rules

ROOT = Path(__file__).resolve().parents[1]
STOCKS_CSV = ROOT / "nifty50_trading_data.csv"
DASHBOARD = ROOT / "Streaming" / "nifty50_streamlit_app.py"
CYCLE_SECONDS = 0.1           # how often the prices are looked at
REST_CYCLE_SECONDS = 1.0      # gap between cycles that had to ask REST
STOCK_REST_SECONDS = 2.0      # REST mode: how often the 50 stocks are asked for


_codes = {}


def _cached_option_codes(contracts, expiry, strike, _original=sf.option_codes):
    """option_codes() filters the whole contract table; the answer never changes, so it is asked once.
    Only this app's process uses it (the shared module and the Streamlit app are untouched)."""
    key = (id(contracts), expiry, strike)
    if key not in _codes:
        _codes[key] = _original(contracts, expiry, strike)
    return _codes[key]


sf.option_codes = _cached_option_codes


def load_weights():
    """The index weights used by the Streamlit dashboard (taken from its source: one copy only)."""
    return dict(legacy.WEIGHTS)


def load_stocks(path=STOCKS_CSV):
    frame = pd.read_csv(path).dropna()
    return [(int(r.exchange_token), str(r.tradingsymbol).strip()) for r in frame.itertuples()]


def make_client():
    from py5paisa import FivePaisaClient
    config = configparser.ConfigParser(interpolation=None)
    if not config.read(ROOT / "config.ini") or not config.has_section("5paise_login"):
        raise SystemExit("config.ini with a [5paise_login] section was not found.")
    s = config["5paise_login"]
    cred = {k: s[k].strip() for k in ("APP_NAME", "APP_SOURCE", "USER_ID", "PASSWORD", "USER_KEY", "ENCRYPTION_KEY")}
    client = FivePaisaClient(cred=cred)
    client.set_access_token(s["access_token"].strip(), s["CLIENT_CODE"].strip())
    return client


def other_recorder_running(day=None, now=None, window=5.0):
    """True when somebody else (the Streamlit dashboard) has written to today's signal log in the last seconds."""
    day = day or datetime.now(sf.INDIA_TIME).date().isoformat()
    try:
        return (now or time.time()) - ci.log_path(day).stat().st_mtime < window
    except OSError:
        return False


LIMIT_RETRY_SECONDS = 30.0   # wait this long after 'Scrip Limit Exceeded' before connecting again


def _tick_ms(tick):
    found = re.search(r"(\d{10,})", str((tick or {}).get("TickDt") or ""))
    return int(found.group(1)) if found else 0


class Engine:
    def __init__(self, feed="websocket", record=None, client=None):
        self.feed = feed
        self.client = client
        self.weights = load_weights()
        self.stocks = load_stocks() if STOCKS_CSV.exists() else []
        self.contracts = None
        self.expiries = []
        self.expiry = None
        self.fixed_strike = 0
        self.record = (not other_recorder_running()) if record is None else record
        self.status = "starting"
        self.error = None
        self._lock = threading.Lock()
        self._snap = {"rows": [], "stocks": [], "spot": None, "updated": 0.0, "cycle_ms": None, "version": 0}
        self._last_spot = None
        self._seen = {}
        self._rest_stocks = {}
        self._intrinsic_history = collections.deque()
        self._profile_samples = profile.new_samples()   # intrinsic of every strike around the spot, once a second
        self._profile_highs = profile.new_highs()
        self.profile_view = None                       # the heat-map data built from them (read by the Live tab)
        self._trail = []                    # the strikes the ATM has walked through (see views.update_trail)
        self._trail_day = ""
        self._series = collections.deque()   # (seconds, strike, CE intrinsic, PE intrinsic) of the last 5 minutes at this strike
        self._stint = None            # the strike we are on: entry values and the last values seen
        self._stints = collections.deque(maxlen=30)   # finished strikes of the day, newest first
        self._moves_day = None
        self._candidate = None
        self._rest_stocks_at = 0.0
        self._closes = None          # last close of every stock from the daily candles (market closed)
        self._closes_started = False
        self._shared_at = 0.0
        self._saved_stocks = self._load_saved_stocks() if feed != "demo" else None
        self._stocks_saved_at = 0.0
        self.stocks_asof = ""
        self.stocks_time = ""
        self._events = queue.Queue()
        self._stop = threading.Event()
        self.ws_status = "off"
        self._limit_hit = False
        self._ws_minimal = False   # after a scrip limit with no ticks at all: subscribe to the index and future only
        self._ws_wait = LIMIT_RETRY_SECONDS
        self._rec_second = None
        self._cum_state, self._cum_second = None, None
        self._hist = []
        self._html, self._html_at = {}, 0.0
        self._nse = {"data": None, "error": None, "failures": 0, "last": 0.0, "running": False}
        self._card_function, self._ranges_now = None, {}
        self.panel_expiry = None
        self._panel = {"panel": "", "ohlc": "", "error": None, "data": None}
        self._sig_key, self._sig_value = None, None
        self._ranges = {"path": None, "keeper": None}
        self._settings = {"mtime": None, "value": None}

    # ---- start / stop ----
    def start(self):
        panel_extra.install()
        self.contracts = sf.load_contracts()
        if self.feed == "demo":
            from NiceGUI_app.demo import FakeClient
            self.client = FakeClient(self.contracts)
        else:
            self.client = self.client or make_client()
            quiet_py5paisa.quiet()   # the library sets up its console lines when it is first used: silence them again
        self.expiries = sf.upcoming_expiries(self.contracts)
        self.expiry = self.panel_expiry = self.expiries[0] if self.expiries else None
        if self.feed == "websocket":
            threading.Thread(target=self._websocket, daemon=True).start()
        threading.Thread(target=self._loop, daemon=True).start()
        threading.Thread(target=self._panel_loop, daemon=True).start()

    def set_expiry(self, expiry):
        """Expiry of the live card, the history and the recording (the 'Weekly expiry' box of the History tab)."""
        self.expiry = expiry

    def set_fixed_strike(self, strike):
        self.fixed_strike = int(strike or 0)

    def set_panel_expiry(self, expiry):
        self.panel_expiry = expiry

    def stop(self):
        self._stop.set()
        self.close_feed()

    def close_feed(self):
        """Unsubscribe everything and close the WebSocket properly. A process that just disappears (a restart after a pull,
        Ctrl+C) can leave its subscriptions counted by 5paisa for a while, and the next start then gets 'Scrip Limit Exceeded'."""
        client = self.client
        ws = getattr(client, "ws", None)
        if ws is None:
            return
        try:
            items = ([{"Exch": "N", "ExchType": "C", "ScripCode": code} for code, _ in self.stocks]
                     + live_prices.extra_items() + live_prices.subscribed_items())
            if items:
                ws.send(json.dumps(client.Request_Feed("mf", "u", items)))
            time.sleep(0.3)
        except Exception:   # closing must never raise
            pass
        try:
            ws.close()
        except Exception:
            pass

    def snapshot(self):
        with self._lock:
            return self._snap

    def _on_message(self, ws, message):
        if live_prices.store_message(message):
            self._ws_wait = LIMIT_RETRY_SECONDS   # ticks are flowing: a later failure starts the back-off from the beginning
            return
        text = message.decode("utf-8", "ignore") if isinstance(message, (bytes, bytearray)) else str(message)
        if "limit" not in text.lower():
            return
        asked = len(self.stocks) + len(live_prices.extra_items()) + len(live_prices.subscribed_items())
        if live_prices.alive():
            # ticks still arrive: only the extra strikes were refused. Keep the connection, ask for no more, use REST for the rest.
            live_prices.limit_reached()
            self.ws_status = f"connected (scrip limit reached at {asked}: other prices from REST)"
            return
        # nothing arrives at all: the quota is used up (an old connection still counted by 5paisa). Reconnect later with
        # only the NIFTY index and future, waiting longer after every failure; the stocks come from REST meanwhile.
        self._limit_hit, self._ws_minimal = True, True
        self.ws_status = f"scrip limit (asked {asked}; REST in use, next try in {self._ws_wait:.0f} s)"
        try:
            ws.close()   # ends receive_data so the loop waits and reconnects
        except Exception:
            pass

    # ---- WebSocket (same wiring as the Streamlit dashboard) ----
    def _websocket(self):
        client = self.client
        while not self._stop.is_set():
            try:
                req = [] if self._ws_minimal else [{"Exch": "N", "ExchType": "C", "ScripCode": code} for code, _ in self.stocks]
                client.connect(client.Request_Feed("mf", "s", req + live_prices.extra_items()))
                if client.ws is None:
                    raise RuntimeError("5paisa did not initialize its WebSocket.")
                sdk_on_open = client.ws.on_open

                def on_open(ws):
                    live_prices.new_connection()
                    if sdk_on_open is not None:
                        sdk_on_open(ws)
                    self.ws_status = "connected" + (" (index and future only)" if self._ws_minimal else "")

                client.ws.on_open = on_open
                client.ws.on_error = lambda _w, e: setattr(self, "ws_status", f"error ({type(e).__name__})")
                client.ws.on_close = lambda _w, code, _m: setattr(self, "ws_status", f"closed ({code})")
                self.ws_status = "connecting"
                client.receive_data(lambda w, message: self._on_message(w, message))   # blocks until closed
            except Exception as error:
                self.ws_status = f"error ({type(error).__name__})"
            wait = 5.0
            if self._limit_hit:   # 5paisa still counts the old connection: wait longer each time (30 s, 60 s ... 5 min)
                wait = self._ws_wait
                self._ws_wait = min(self._ws_wait * 2, 300.0)
            self._stop.wait(wait)
            self._limit_hit = False

    # ---- the price loop ----
    def _loop(self):
        while not self._stop.is_set():
            began = time.perf_counter()
            rest_before = live_prices.stats().get("rest", 0)
            try:
                self._cycle()
                self.error = None
                self.status = "live"
            except Exception as error:   # network hiccups must not stop the loop
                self.error = str(error)
            spent = (time.perf_counter() - began) * 1000
            with self._lock:
                self._snap = {**self._snap, "cycle_ms": spent, "error": self.error}
            # a cycle that needed REST waits longer, so a missing WebSocket price never means 4 REST calls a second
            used_rest = live_prices.stats().get("rest", 0) > rest_before
            wait = REST_CYCLE_SECONDS if (used_rest or self.feed == "rest") else CYCLE_SECONDS
            self._stop.wait(max(0.0, wait - spent / 1000))

    def _cycle(self):
        now = datetime.now(sf.INDIA_TIME)
        rows = self._real_rows(now)
        for row in rows:
            row["ce_iv"], row["pe_iv"] = iv.strike_ivs(row["strike"], row["ce"], row["pe"], self.expiry, now,
                                                       row.get("spot"))
        self._record(rows, now)
        spot = rows[0]["spot"] if rows else None
        self._last_spot = spot
        self.stocks_asof = ""
        stocks = self._stock_rows()
        if not self.stocks_asof:
            self._save_stocks(None)
        signals = self._signals(now)
        decision = self._decision(now, stocks, signals)
        self._share_with_trader(now, stocks, spot)
        self._share_bse(now, stocks)
        self._build_html(now, rows, stocks)
        try:   # the Sensex page's 5-minute impact history (needs no viewer)
            sensex_view.sample(stocks)
        except Exception:  # noqa: BLE001
            pass
        with self._lock:
            old = self._snap
            self._snap = {"rows": rows, "stocks": stocks, "spot": spot, "updated": time.time(),
                          "cycle_ms": old.get("cycle_ms"), "version": old["version"] + 1,
                          "signals": signals, "decision": decision, "html": self._html, "ws": self.ws_status, "feed": self.feed, "stocks_asof": self.stocks_asof, "stocks_time": self.stocks_time,
                          "expiry": str(self.expiry), "record": self.record, "error": None, "market": self._market(now),
                          "ws_counts": live_prices.stats() if hasattr(live_prices, "stats") else {}}

    def _real_rows(self, now):
        spot = None
        found = live_prices.get("C", live_prices.SPOT_ITEM["ScripCode"])
        if found:
            spot = float(found.get("LastRate") or 0) or None
        return sf.take_reading(self.client, self.contracts, self.expiry, self.fixed_strike or None,
                               last_spot=spot or self._last_spot, now=now)

    def _record(self, rows, now):
        atm = next((r for r in rows if r["mode"] == "ATM"), None)
        if not (self.record and atm) or self.feed == "demo":
            return
        second = now.strftime("%H:%M:%S")
        if second == self._rec_second:   # the files are written once a second, not at every price look
            return
        self._rec_second = second
        values = sf.leg_values(atm["strike"], atm["ce"], atm["pe"])
        self._cum_state = ci.add_second(now, values["ce_intrinsic"], values["pe_intrinsic"],
                                        extra={k: atm.get(k, "") for k in ("spot", "strike", "ce", "pe")})
        for row in rows:
            token = (float(row["strike"]), row["ce"], row["pe"])
            if self._seen.get(row["mode"]) != token:
                self._seen[row["mode"]] = token
                try:
                    sf.append_tick(row)
                except OSError:
                    pass
            try:
                sf.record_reading(row)
            except OSError:
                pass

    def _signals(self, now):
        """Newest signal rows (BUY only unless the rule book shows NO BUY) from the shared day log."""
        from Option_chain import signal_cache
        day = now.date().isoformat()
        cache = signal_cache.get(day)
        key = (day, cache.count, ci.SHOW_NO_BUY)
        if key == self._sig_key:
            return self._sig_value
        self._sig_key, self._sig_value = key, self._build_signals(cache)
        return self._sig_value

    @staticmethod
    def _build_signals(cache):
        return {"summary": {k: v for k, v in cache.summary().items() if k != "by_slot"},
                "rows": cache.newest(100, buy_only=not ci.SHOW_NO_BUY).to_dict("records"),
                "last": (cache.ce_signal[-1], cache.pe_signal[-1]) if cache.count else ("-", "-"),
                "latest": cache.newest(1, buy_only=False).to_dict("records")}

    def _stock_rows(self):
        tick_of = self._tick
        out = []
        newest = None
        for code, symbol in self.stocks:
            tick = tick_of(code)
            if not tick:
                continue
            if newest is None or _tick_ms(tick) > _tick_ms(newest):
                newest = tick
            ltp, prev = float(tick.get("LastRate") or 0), float(tick.get("PClose") or 0)
            pct = (ltp - prev) / prev * 100 if prev else 0.0
            weight = self.weights.get(symbol[:12])
            out.append({"sym": symbol[:12], "wt": weight, "ltp": ltp, "pct": pct,
                        "imp": weight * pct / 100 if weight is not None else None})
        out.sort(key=lambda r: (r["wt"] is None, -(r["wt"] or 0), r["sym"]))
        self.stocks_time = sp.trade_time(newest) if newest else ""   # when the newest of these prices was traded
        return out

    def _tick(self, code):
        """A fresh WebSocket price, else the last REST quote (the REST batch is asked for again every 2 s while the market is
        open, every 30 s when it is closed, when the WebSocket has no ticks and the last close is all there is)."""
        found = live_prices.get("C", code, max_age=60.0)
        if found:
            return found
        open_now = ci.in_market_hours(datetime.now(sf.INDIA_TIME).replace(tzinfo=None))
        if not open_now and self._closes:   # closed: the daily candles are the real close, not a quote from some earlier moment
            self.stocks_asof = self._closes["saved_at"]
            found = self._closes["quotes"].get(code)
            if found:
                return found
        elif not open_now and self.feed != "demo":
            self._start_closes()
        if open_now:
            self._closes, self._closes_started = None, False   # tomorrow's close is fetched again after the next session
        every = STOCK_REST_SECONDS if open_now else 30.0
        if time.monotonic() - self._rest_stocks_at > every:
            self._rest_stocks_at = time.monotonic()
            try:
                quotes = sf.fetch_quotes(self.client, [{"Exch": "N", "ExchType": "C", "ScripCode": c}
                                                        for c, _ in self.stocks], prices_only=True)
            except Exception:   # keep the last quotes
                quotes = None
            if quotes:
                self._rest_stocks = quotes
        found = self._rest_stocks.get(code)
        if found is None and self._saved_stocks:   # no live price at all (market closed, feed down): the last saved ones
            found = self._saved_stocks["quotes"].get(code)
            if found:
                self.stocks_asof = self._saved_stocks["saved_at"]
        return found

    def _start_closes(self):
        """Once per run while the market is closed: fetch the last close of every stock from the daily candles (in the background)."""
        if self._closes_started or not self.stocks:
            return
        self._closes_started = True

        def work():
            today = datetime.now(sf.INDIA_TIME).date()
            quotes, newest = closes.fetch_closes(self.client, [code for code, _ in self.stocks], today, stop=self._stop)
            if len(quotes) >= len(self.stocks) // 2 and newest:
                self._closes = {"saved_at": f"close {datetime.strptime(newest, '%Y-%m-%d'):%d-%b}", "quotes": quotes}

        threading.Thread(target=work, daemon=True).start()

    def _stocks_cache_path(self):
        return ci.STATE_DIR / "nifty_stocks_last.json"

    def _load_saved_stocks(self):
        try:
            data = json.loads(self._stocks_cache_path().read_text(encoding="utf-8"))
            return {"saved_at": data["saved_at"], "quotes": {int(k): v for k, v in data["quotes"].items()}}
        except (OSError, ValueError, KeyError, AttributeError):
            return None

    def _save_stocks(self, rows_from):
        """Keep the last prices of the stocks on disk (at most every 30 s), so the page still shows them after market hours
        and after a restart."""
        if self.feed == "demo" or time.monotonic() - self._stocks_saved_at < 30.0:   # never keep made-up prices
            return
        quotes = {}
        for code, _ in self.stocks:
            tick = live_prices.get("C", code, max_age=60.0) or self._rest_stocks.get(code)
            if tick and float(tick.get("LastRate") or 0):
                quotes[str(code)] = {"LastRate": tick.get("LastRate"), "PClose": tick.get("PClose")}
        if not quotes:
            return
        self._stocks_saved_at = time.monotonic()
        try:
            self._stocks_cache_path().write_text(json.dumps({"saved_at": datetime.now(sf.INDIA_TIME).strftime("%d-%b %H:%M"),
                                                             "quotes": quotes}), encoding="utf-8")
        except OSError:
            pass

    def _sector_counts(self, weighted):
        """{"up", "down", "total"}: how many sectors (the heading rows of the stock table, "Other" left out) are up / down by their
        weight-averaged Chg%. None without sector data."""
        try:
            if getattr(self, "_sector_map", None) is None:
                from Option_chain import nifty_sectors
                self._sector_map = nifty_sectors.load_sectors()
            from Option_chain import nifty_sectors
            groups = [g for g in nifty_sectors.group_by_sector(weighted, self._sector_map)
                      if g["name"] != nifty_sectors.OTHER and g["pct"] is not None]
        except Exception:   # noqa: BLE001  - a sector problem must never stop the dashboard
            return None
        if not groups:
            return None
        return {"up": sum(1 for g in groups if g["pct"] > 0), "down": sum(1 for g in groups if g["pct"] < 0), "total": len(groups)}

    def _share_with_trader(self, now, stocks, spot):
        """Write the numbers the rule trader / automatic trader read (Rulebased_trading/snapshot.py, the same file the Streamlit
        dashboard writes), about twice a second. Never from demo prices, never from saved (old) stock prices, never when closed."""
        if self.feed == "demo" or self.stocks_asof or time.monotonic() - self._shared_at < 0.5:
            return
        weighted = [r for r in stocks if r["wt"] is not None]
        if not weighted or not self._market(now)[0]:
            return
        self._shared_at = time.monotonic()
        try:
            from Rulebased_trading.snapshot import write_snapshot
            write_snapshot({"ts": time.time(), "market_open": True,
                            "net_impact": sum(r["imp"] or 0 for r in weighted[:5]),
                            "spot": float(spot) if spot else None,
                            "gainers": sum(1 for r in weighted if r["pct"] > 0),
                            "losers": sum(1 for r in weighted if r["pct"] < 0),
                            "unchanged": sum(1 for r in weighted if r["pct"] == 0),
                            "top5": [{"sym": r["sym"], "pct": r["pct"], "imp": r["imp"]} for r in weighted[:5]],
                            "sectors": self._sector_counts(weighted),
                            "oi": self._oi_for_rules(), **self._more_for_rules()})
        except Exception:   # the dashboard must go on if the file cannot be written
            pass

    def _share_bse(self, now, stocks):
        """Write the 30 Sensex stocks for the BSE trader (kite/bse/auto.py), about twice a second. Same guards as the NIFTY
        file: never demo prices, never saved (old) prices, never when the market is closed. When it cannot, it writes WHY
        (no prices) so the trader window can say it."""
        if time.monotonic() - getattr(self, "_bse_shared_at", 0.0) < 0.5:
            return
        self._bse_shared_at = time.monotonic()
        try:
            if self.feed == "demo":
                return sensex_view.write_status("the dashboard runs on DEMO prices (start it without --feed demo)", time.time())
            if self.stocks_asof:
                return sensex_view.write_status(f"the dashboard shows SAVED prices from {self.stocks_asof}, not live ones "
                                                f"(websocket: {self.ws_status})", time.time())
            if not self._market(now)[0]:
                return sensex_view.write_status(f"the dashboard says the market is closed ({self._market(now)[1]})", time.time())
            if time.monotonic() - getattr(self, "_bse_weights_at", -999.0) > 30:
                self._bse_weights, _ = sensex_view.load_weights()
                self._bse_weights_at = time.monotonic()
            rows = sensex_view.sensex_rows(stocks, self._bse_weights)
            if len(rows) < 28:   # too few prices to judge the Sensex
                return sensex_view.write_status(f"only {len(rows)} of the 30 Sensex stocks have a live price (28 are needed); "
                                                f"websocket: {self.ws_status}", time.time())
            sensex_view.write_feed(rows, time.time())
        except Exception as error:  # noqa: BLE001 - the dashboard must go on
            try:
                sensex_view.write_status(f"the dashboard could not prepare the Sensex prices: {error}", time.time())
            except Exception:  # noqa: BLE001
                pass

    SF_OPEN_PATH = Path(__file__).resolve().parents[1] / "data" / "history" / "sf_day_open.json"

    def _sf_open_today(self):
        """{"value", "at"}: the first live synthetic-future value of today (saved, so a restart keeps it), or None."""
        today = datetime.now(sf.INDIA_TIME).date().isoformat()
        cached = getattr(self, "_sf_open", None)
        if cached and cached.get("date") == today:
            return cached
        try:
            saved = json.loads(self.SF_OPEN_PATH.read_text(encoding="utf-8"))
            if saved.get("date") == today:
                self._sf_open = saved
                return saved
        except (OSError, ValueError):
            pass
        return None

    def _remember_sf_open(self, data):
        """Save the first live synthetic-future value seen from 09:15 today. Never from demo prices; never outside market hours."""
        if self.feed == "demo" or self._sf_open_today():
            return
        now = datetime.now(sf.INDIA_TIME)
        if not self._market(now)[0] or not data.get("synthetic"):
            return
        record = {"date": now.date().isoformat(), "value": float(data["synthetic"]), "at": f"{now:%H:%M:%S}"}
        self._sf_open = record
        try:
            self.SF_OPEN_PATH.parent.mkdir(parents=True, exist_ok=True)
            self.SF_OPEN_PATH.write_text(json.dumps(record), encoding="utf-8")
        except OSError:
            pass

    def _more_for_rules(self):
        """The Top-20 contracts CE / PE volume (NSE, refreshed every ~15 s) and the synthetic future with NIFTY's open of the
        day (strike table, about every second). A value is None when it is missing or too old, so its rule fails closed."""
        out = {"top20": None, "sf": None, "day_open": None, "day_open_at": None, "strike_dir": None, "ws_volume": ws_volume.latest()}
        try:
            with self._nse_lock:
                data, failures, last = self._nse.get("data"), self._nse.get("failures", 0), self._nse.get("last", 0.0)
            if data and failures == 0 and time.monotonic() - last <= 120:
                out["top20"] = {"ce": float(data[0]["Call"]), "pe": float(data[0]["Put"])}
        except (KeyError, TypeError, ValueError, IndexError):
            pass
        panel = self._panel
        try:
            if time.time() - panel.get("at", 0) <= 10:
                out["sf"] = float(panel["data"]["synthetic"])
                trend = (self._cum_state or {}).get("trend")        # (latest strike, last step: 1 up, -1 down, 0 none yet)
                if trend is not None and len(trend) == 2:
                    out["strike_dir"] = int(trend[1])
                saved = self._sf_open_today()
                if saved:
                    out["day_open"], out["day_open_at"] = saved["value"], saved["at"]
        except (KeyError, TypeError, ValueError):
            pass
        return out

    def _oi_for_rules(self):
        """Cumulative OI of ATM +- 3 strikes (CE, PE) from the strike table, or None when it is missing or older than 10 s."""
        panel = self._panel
        try:
            oi = (panel.get("data") or {}).get("oi")
            if oi and oi.get("available") and time.time() - panel.get("at", 0) <= 10:
                return {"ce": float(oi["ce"]), "pe": float(oi["pe"]), "strikes": [oi["strikes"][0], oi["strikes"][-1]]}
        except (KeyError, TypeError, ValueError, IndexError):
            pass
        return None

    # ---- the entry decision (the same rule engine as the arrow-key trader) ----
    def _rule_settings(self):
        path = Path(rules_config.RULES_PATH)
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return rules_config.Settings()
        if mtime != self._settings["mtime"]:
            self._settings = {"mtime": mtime, "value": rules_config.load_settings()}
        return self._settings["value"]

    def _day_ranges(self, day):
        path = ci.log_path(day)
        if self._ranges["path"] != path:
            self._ranges = {"path": path, "keeper": intrinsic_ranges.DayRanges(path)}
        return self._ranges["keeper"].update()

    STRIKE_STABLE_SECONDS = 10.0   # a new ATM strike counts as a move only after it has held this long (no flicker at a boundary)

    def _track_strike(self, calc, now, day):
        """Keep the strike history of the day: the strike we are on (with its entry values) and every finished one.
        Returns {"current": {...}, "stints": [newest first]}. After a restart (or a first start in the middle of the
        day) the history is rebuilt from the day's saved log, so nothing is lost."""
        if self._moves_day != day:
            self._stints.clear()
            self._stint, self._candidate, self._moves_day = None, None, day
            self._replay_log(day)
        self._step(float(calc["strike"]), calc["ce_intrinsic"], calc["pe_intrinsic"], now.strftime("%H:%M:%S"), time.monotonic())
        keep = ("strike", "t_in", "ce_in", "pe_in", "ce_min", "ce_max", "pe_min", "pe_max")
        return {"current": {k: self._stint[k] for k in keep if k in self._stint},
                "stints": list(self._stints)}

    def _replay_log(self, day):
        """Feed the saved one-line-per-second log of the day through the same strike tracking (its own clock times)."""
        try:
            with open(ci.log_path(day), encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle):
                    try:
                        h, m, sec = (int(x) for x in row["time"].split(":"))
                        self._step(float(row["strike"]), float(row["ce_intrinsic"]), float(row["pe_intrinsic"]),
                                   row["time"], h * 3600 + m * 60 + sec)
                    except (KeyError, TypeError, ValueError):
                        continue
        except OSError:
            pass
        self._candidate = None   # replay times are clock seconds; live ones are monotonic

    @staticmethod
    def _widen(period, ce, pe):
        """Lowest / highest positive CE and PE intrinsic seen in one stay at a strike."""
        for leg, value in (("ce", ce), ("pe", pe)):
            if value and value > 0:
                low, high = period.get(f"{leg}_min"), period.get(f"{leg}_max")
                period[f"{leg}_min"] = value if low is None else min(low, value)
                period[f"{leg}_max"] = value if high is None else max(high, value)

    def _step(self, strike, ce, pe, clock, t):
        values = {"ce": ce, "pe": pe}
        if self._stint is None:
            self._stint = {"strike": strike, "t_in": clock, "ce_in": ce, "pe_in": pe, "ce_out": ce, "pe_out": pe}
            self._widen(self._stint, ce, pe)
            self._candidate = None
        elif strike == self._stint["strike"]:
            self._candidate = None
            self._stint["ce_out"], self._stint["pe_out"] = ce, pe   # the last values seen in this strike
            self._widen(self._stint, ce, pe)
        else:
            if self._candidate is None or self._candidate["strike"] != strike:
                self._candidate = {"strike": strike, "since": t, "t_in": clock, "ce_in": ce, "pe_in": pe}
            self._widen(self._candidate, ce, pe)
            if t - self._candidate["since"] >= self.STRIKE_STABLE_SECONDS:
                done = dict(self._stint, t_out=self._candidate["t_in"], to=self._candidate["strike"])
                self._stints.appendleft(done)
                keep = ("ce_min", "ce_max", "pe_min", "pe_max")
                self._stint = {"strike": strike, "t_in": self._candidate["t_in"], "ce_in": self._candidate["ce_in"],
                               "pe_in": self._candidate["pe_in"], "ce_out": ce, "pe_out": pe,
                               **{k: self._candidate[k] for k in keep if k in self._candidate}}
                self._candidate = None

    def _speeds(self, row, now):
        """CE / PE intrinsic change per minute over about the last 60 s at the current strike (None until 20 s of data)."""
        t = time.monotonic()
        spot, strike = float(row["spot"]), float(row["strike"])
        from Option_chain import synthetic_future_view as view
        calc = view._calc_rows([{"time": "", "strike": strike, "ce": row["ce"], "pe": row["pe"], "spot": spot}],
                               expiry=row["expiry"])[0]
        history = self._intrinsic_history
        if history and history[-1][1] != strike:
            history.clear()
        history.append((t, strike, calc["ce_intrinsic"], calc["pe_intrinsic"]))
        while history and t - history[0][0] > 75:
            history.popleft()
        series = self._series
        if series and series[-1][1] != strike:
            series.clear()
        series.append((t, strike, calc["ce_intrinsic"], calc["pe_intrinsic"]))
        while series and t - series[0][0] > 300:
            series.popleft()
        first = history[0]
        span = t - first[0]
        if span < views.SPEED_MIN_SECONDS:
            return {}
        return {"ce": (calc["ce_intrinsic"] - first[2]) / span * 60, "pe": (calc["pe_intrinsic"] - first[3]) / span * 60}

    def _decision(self, now, stocks, signals):
        """Which side the market points to and every entry check for CE and PE.
        Counts only stocks that have a weight (the same set the Streamlit dashboard uses for its rules)."""
        cfg = self._rule_settings()
        weighted = [r for r in stocks if r["wt"] is not None]
        snapshot = None
        if weighted:
            snapshot = {"net_impact": sum(r["imp"] or 0 for r in weighted[:5]),
                        "gainers": sum(1 for r in weighted if r["pct"] > 0),
                        "losers": sum(1 for r in weighted if r["pct"] < 0),
                        "top5": [{"sym": r["sym"], "pct": r["pct"], "imp": r["imp"]} for r in weighted[:5]],
                        "sectors": self._sector_counts(weighted),
                        "oi": self._oi_for_rules(), **self._more_for_rules()}
        side = rules.market_side(snapshot, cfg.breadth_up_min, cfg.top_stocks if cfg.use_top_stocks else 0)
        day = now.date().isoformat()
        last = signals.get("latest") or []
        ranges = self._day_ranges(day) if cfg.use_median else None
        seconds = rules.now_seconds(now)
        checks = {leg: [(c.name, c.ok, c.detail)
                        for c in rules.evaluate(leg, last, snapshot, seconds, cfg, ranges)] for leg in ("CE", "PE")}
        open_now = True
        if hasattr(rules, "now_seconds"):
            hours = (9 * 3600 + 15 * 60, 15 * 3600 + 30 * 60)
            open_now = now.weekday() < 5 and hours[0] <= seconds <= hours[1]
        return {"side": side, "checks": checks, "market_open": open_now, "top_stocks": cfg.top_stocks,
                "use_top_stocks": cfg.use_top_stocks, "top": [(r["sym"], r["pct"]) for r in (weighted[:cfg.top_stocks])],
                "ready": bool(side) and all(ok for _, ok, _ in checks[side]) if side else False,
                "last_entry": cfg.last_entry}

    # ---- the blocks drawn like the Streamlit Live tab ----
    def _market(self, now):
        if now.weekday() >= 5:
            return False, "Closed (weekend)"
        minutes = now.hour * 60 + now.minute
        return (True, "Open") if 9 * 60 + 15 <= minutes <= 15 * 60 + 30 else (False, "Pre-open" if minutes < 9 * 60 + 15 else "Closed")

    def _source(self):
        if self.feed == "demo":
            return "Demo (made-up prices)"
        if self.feed == "rest":
            return "Live (REST)"
        return "Live (WebSocket)" if self.ws_status.startswith("connected") else f"Live (REST fallback · ws {self.ws_status})"

    def _build_html(self, now, rows, stocks):
        """Blocks are rebuilt at most 4 times a second (the prices themselves are looked at 10 times a second)."""
        if time.monotonic() - self._html_at < 0.25 and self._html:
            return
        self._html_at = time.monotonic()
        html = {}
        listed = sum(1 for _, sym in self.stocks if sym[:12] not in legacy.TABLE_ONLY)
        if stocks:
            block, _top5, _net, self._hist = views.nifty_block(
                stocks, self._hist, self._market(now), self._source(), listed, now.replace(tzinfo=None))
            html["nifty"] = block
        self._nse_refresh_if_due()
        with self._nse_lock:
            data, error = self._nse["data"], self._nse["error"]
        html["nse"] = views.nse_card(data, error)
        try:   # the WebSocket volume box beside it (information only, never stops the page)
            atm = ((self._panel.get("data") or {}).get("atm")) if self._panel else None
            vol = ws_volume.totals(self.contracts, self.expiry, atm) if atm else None
            ws_volume.sample(vol)
            html["wsvol"] = (ws_volume.card_html(vol, atm, ws_volume.track(vol), ws_volume.chart_html()) if vol
                             else ws_volume.card_html(None))
        except Exception:  # noqa: BLE001
            html["wsvol"] = ws_volume.card_html(None)
        day = now.date().isoformat()
        stale = ""
        if not ci.log_path(day).is_file():   # nothing recorded yet today: show the last recorded day so the strip is usable
            from Option_chain import synthetic_future_signal_history as sh
            earlier = [d for d in sh.available_days() if d < day]
            if earlier:
                day, stale = earlier[0], earlier[0]
        ranges = self._day_ranges(day)
        if rows:
            from Option_chain import synthetic_future_view as view
            if self._card_function is None:
                self._card_function = legacy.live_card_function(view, lambda _day: self._ranges_now)
            self._ranges_now = ranges
            try:
                speeds = self._speeds(rows[0], now)
                calc = view._calc_rows([{"time": "ATM", "strike": rows[0]["strike"], "ce": rows[0]["ce"], "pe": rows[0]["pe"],
                                         "spot": rows[0]["spot"]}], expiry=rows[0]["expiry"])[0]
                history = self._track_strike(calc, now, now.date().isoformat())
                html["glance"] = views.glance(rows, ranges, view, speeds, stale=stale, history=history)
                today = now.date().isoformat()
                if self._trail_day != today:
                    self._trail, self._trail_day = [], today
                self._trail = views.update_trail(self._trail, float(calc["strike"]))
                latest = (self._profile_samples[-1]["values"] if self._profile_samples else {})
                trail_items = []
                for strike in self._trail:
                    if strike == float(calc["strike"]):
                        ce_now, pe_now = calc["ce_intrinsic"], calc["pe_intrinsic"]
                    else:
                        net = latest.get(strike)
                        ce_now, pe_now = (max(net, 0.0), max(-net, 0.0)) if net is not None else (0.0, 0.0)
                    trail_items.append({"strike": strike, "ce": ce_now, "pe": pe_now, "range": ranges.get(strike)})
                strip = views.range_strip(calc, ranges.get(float(rows[0]["strike"])), speeds, view, stale=stale, history=history, ranges=ranges,
                                          series=list(self._series), trail=trail_items)
                html["card"] = views.with_strip(self._card_function(rows), "")   # the strip is shown beside the strike table
                html["strip"] = strip
            except Exception as error:   # a missing field in one cycle must not blank the page
                html["card"] = html["glance"] = f'<div class="card">Live card: {error}</div>'
                html["strip"] = ""
        if self._cum_state is None or self._cum_second != now.strftime("%H:%M:%S"):
            self._cum_second = now.strftime("%H:%M:%S")
            if not self.record or self._cum_state is None:
                self._cum_state = dict(ci._load(day))   # another app records: read what it saved
        html["panel"] = self._panel["panel"]
        html["ohlc"] = self._panel["ohlc"]
        html["panel_error"] = self._panel["error"] or ""
        html["cum"] = ci.cum_html(self._cum_state, now) if self._cum_state else ""
        self._html = html

    # ---- NSE numbers in a background thread (15 s) ----
    _nse_lock = threading.Lock()

    def _nse_refresh_if_due(self):
        now = time.monotonic()
        wait = min(legacy.DERIVATIVES_REFRESH_SECONDS * 2 ** self._nse["failures"], 300)
        with self._nse_lock:
            if self._nse["running"] or now - self._nse["last"] < wait:
                return
            self._nse["running"], self._nse["last"] = True, now
        threading.Thread(target=self._nse_worker, daemon=True).start()

    def _nse_worker(self):
        try:
            if self.feed == "demo":
                data = ({"Call": 8615567, "Put": 9437633}, {"Call": 10, "Put": 10},
                        datetime.now().strftime("%d-%b-%Y %H:%M:%S"), {"marketStatusMessage": "Demo"})
            else:
                from Option_chain.nse_equity_derivatives_volume import fetch_market_data
                data = fetch_market_data()
            error = None
            if self.record and self.feed != "demo":
                try:
                    from Option_chain.derivatives_history import record_sample
                    record_sample(*data)
                except OSError as problem:
                    error = f"Could not save history: {problem}"
            with self._nse_lock:
                self._nse.update(data=data, error=error, failures=0)
        except Exception as problem:
            with self._nse_lock:
                self._nse["failures"] += 1
                self._nse["error"] = f"Could not refresh NSE volume data: {problem}"
        finally:
            with self._nse_lock:
                self._nse["running"] = False

    # ---- the synthetic future table (strike chain, OI) and the NIFTY open / high / low table ----
    def _panel_loop(self):
        from Option_chain import nifty_ohlc_panel as ohlc_view
        from Option_chain import oi_changes
        from Option_chain import synthetic_future_cum_oi as oi_view
        from Option_chain import synthetic_future_panel as panel
        try:
            futures = panel.load_futures()
        except Exception as error:
            futures = None
            self._panel["error"] = f"Could not read the futures list: {error}"
        cache, oi_state, spot = {}, {}, None
        while not self._stop.is_set() and futures is not None:
            try:
                data = panel.take_panel(self.client, self.contracts, futures, self.panel_expiry, last_spot=spot)
                spot = data["spot"]
                try:   # cumulative OI: live change against earlier snapshots; the snapshot is saved only when recording
                    today = datetime.now(sf.INDIA_TIME).date()
                    data["oi_change"] = oi_view.changes(data["oi"], oi_view.load_snapshots(today))
                    if self.record:
                        oi_view.record_snapshot(data["oi"]["oi_map"], data["expiry"])
                    data["oi_update"] = oi_view.track_updates(oi_state, data["oi"])
                    if self.record and self.feed != "demo":
                        oi_changes.record_change(data["oi"], data["expiry"], data.get("atm") or data.get("strike"))
                except Exception:   # OI is extra; never break the table
                    data["oi_change"] = {}
                ohlc_html = ""
                try:
                    values = ohlc_view.day_ohlc(self.client, data.get("spot_quote"), cache)
                    if values is None:
                        ohlc_html = f'<div class="card">Waiting for NIFTY open / high / low... {cache.get("reason", "")}</div>'
                    else:
                        *prices, source = values
                        ohlc_html = (ohlc_view.build_tables(*prices) +
                                     f'<div style="font-size:11px;color:#64748b">NIFTY spot. Open / High / Low from {source}.</div>')
                except Exception as error:
                    ohlc_html = f'<div class="card">NIFTY OHLC table not available: {error}</div>'
                self._remember_sf_open(data)
                try:   # intrinsic across the strikes (+-500 points) for the heat map; extra, never breaks the table
                    sample = profile.make_sample(datetime.now(sf.INDIA_TIME).strftime("%H:%M:%S"), data["spot"], data.get("synthetic"), data["chain"])
                    if sample and (not self._profile_samples or self._profile_samples[-1]["time"] != sample["time"]):
                        self._profile_samples.append(sample)
                        profile.update_highs(self._profile_highs, datetime.now(sf.INDIA_TIME).date().isoformat(), sample)
                        self.profile_view = {"table": profile.table_html(self._profile_samples, self._profile_highs), "last": sample,
                                             "count": len(self._profile_samples),
                                             "race": profile.races_html(self._profile_samples)}
                        if self.record and self.feed != "demo":
                            race_log.record(self._profile_samples)   # for the race study; never demo prices
                except Exception:
                    pass
                self._panel = {"panel": panel_extra.add_high_columns(panel.panel_html(data), data["chain"], data["atm"]), "ohlc": ohlc_html, "error": None, "data": data,
                               "at": time.time()}
            except Exception as error:   # network / API hiccups must not break the page
                self._panel = {**self._panel, "error": str(error)}
            self._stop.wait(1.0)
