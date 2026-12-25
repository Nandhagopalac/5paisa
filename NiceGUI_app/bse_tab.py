"""The BSE tab: the 30 SENSEX stocks grouped by sector, live (content built by sensex_view)."""
import time

from nicegui import ui

from NiceGUI_app import bse_rules
from NiceGUI_app.live_tab import decision_html

from NiceGUI_app.sensex_view import (ALIASES, WEIGHTS_PATH, load_weights, page_html, sector_card, sensex_rows)  # noqa: F401


def build_bse(engine, active):
    cfg = bse_rules.load()
    state = {"version": None, "shown": 0.0, "last": None}
    decide = ui.html('<span class="flat">waiting for data...</span>').classes("card decide w-full")

    def changed(key, cast):
        def handler(event):
            if event.value is None:
                return
            cfg[key] = cast(event.value)
            bse_rules.save(cfg)
            cfg.update(bse_rules.load())
            state["version"] = None            # redraw at once
        return handler

    with ui.expansion("BSE rules · settings (saved as you change them)").props("dense").classes("w-full"):
        with ui.element("div").style("display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:6px 18px"):
            for on, text, number in (
                    ("use_top_green", "1 · Top stocks of TOP 5 NOW all green (CE) / all red (PE)", ("top_n", "How many (1-5)", int, 1, 5, 1)),
                    ("use_top_move", "2 · Each of them moved more than", ("top_move_pct", "% (e.g. 0.50)", float, 0, 20, 0.05)),
                    ("use_sensex_move", "3 · Sensex move (est.) positive = CE, negative = PE", None),
                    ("use_breadth", "4 · Market breadth: advancing stocks > (CE) / <= (PE)", ("breadth_up_min", "Stocks (of 30)", int, 0, 30, 1))):
                with ui.row().classes("items-center gap-2 no-wrap"):
                    ui.switch(text, value=cfg[on], on_change=changed(on, bool)).props("dense color=blue")
                    if number:
                        key, label, cast, low, high, step = number
                        ui.number(label=label, value=cfg[key], min=low, max=high, step=step, on_change=changed(key, cast)
                                  ).props("dense outlined").style("width:140px")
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
        decide.set_content(decision_html(bse_rules.decision(rows, cfg, market[0])))
        view.set_content(page_html(rows, market, source, note))

    ui.timer(0.5, refresh)
