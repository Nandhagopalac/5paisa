"""The BSE tab: the 30 SENSEX stocks grouped by sector, live (content built by sensex_view)."""
import time

from nicegui import ui

from NiceGUI_app.sensex_view import (ALIASES, WEIGHTS_PATH, load_weights, page_html, sector_card, sensex_rows)  # noqa: F401


def build_bse(engine, active):
    view = ui.html('<div class="card">Waiting for stock prices...</div>').classes("w-full")
    state = {"version": None, "shown": 0.0}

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
        view.set_content(page_html(rows, snap.get("market") or (False, "-"), source, note))

    ui.timer(0.5, refresh)
