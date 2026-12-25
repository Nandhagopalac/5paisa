"""The BSE tab: the 30 SENSEX stocks grouped by sector, live (content built by sensex_view)."""
import time

from nicegui import ui

from NiceGUI_app import bse_rules
from NiceGUI_app.live_tab import decision_html

from NiceGUI_app.sensex_view import (ALIASES, WEIGHTS_PATH, load_weights, page_html, sector_card, sensex_rows)  # noqa: F401


def build_bse(engine, active):
    state = {"version": None, "shown": 0.0, "last": None}
    decide = ui.html('<span class="flat">waiting for data...</span>').classes("card decide w-full")

    view = ui.html('<div class="card">Waiting for stock prices...</div>').classes("w-full")

    def refresh():
        if not active():
            return
        snap = engine.snapshot()
        if snap["version"] == state["version"] and time.monotonic() - state["shown"] < 5:
            return
        state["version"], state["shown"] = snap["version"], time.monotonic()
        weights, note = load_weights()
        rows = sensex_rows(snap.get("stocks"), weights)
        if not rows:
            view.set_content('<div class="card">Waiting for stock prices...</div>')
            return
        source = ("Saved " + snap["stocks_asof"]) if snap.get("stocks_asof") else "Live (NSE prices of the same 30 companies)"
        market = snap.get("market") or (False, "-")
        decide.set_content(decision_html(bse_rules.decision(rows, bse_rules.load(), market[0])))
        view.set_content(page_html(rows, market, source, note))

    ui.timer(0.5, refresh)
