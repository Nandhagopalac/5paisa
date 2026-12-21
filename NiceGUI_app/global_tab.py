"""The Global markets tab: prices from global_markets, refreshed every 30 s while the tab is open."""
import time
from datetime import datetime

from nicegui import run, ui

from NiceGUI_app import gift_nifty, global_markets as gm

REFRESH_SECONDS = 15


def build_global(active, engine=None):
    with ui.column().classes("w-full gap-1"):
        ui.label("Global markets").style("font-size:20px;font-weight:800;color:#14213d")
        gift = ui.html(gift_nifty.badge_html(gift_nifty.current())).classes("self-start")   # GIFT Nifty (information only)
        note = ui.label("Prices from Yahoo Finance (free, can lag a few minutes). Refreshes every 15 seconds; a market marked "delayed" is open but Yahoo shows its price a few minutes late.").style(
            "font-size:12px;color:#64748b")
        view = ui.html("<i>loading...</i>").classes("w-full")
    state = {"quotes": {}, "at": 0.0, "busy": False}

    async def refresh():
        if not active() or state["busy"] or time.monotonic() - state["at"] < REFRESH_SECONDS:
            return
        state["busy"] = True
        try:
            state["quotes"] = await run.io_bound(gm.fetch_all, state["quotes"])
            state["at"] = time.monotonic()
            view.set_content(gm.render(state["quotes"]))
            note.set_text(f"Prices from Yahoo Finance (free, can lag a few minutes) · updated {datetime.now(gm.INDIA):%H:%M:%S} IST · "
                          f"refreshes every {REFRESH_SECONDS} s")
        except Exception as error:   # never break the page
            note.set_text(f"Could not update ({error}); trying again.")
        finally:
            state["busy"] = False

    async def refresh_gift():
        """Read the GIFT Nifty page in a worker thread (at most once every 30 s for all browsers), then redraw its box."""
        if not active():
            return
        await run.io_bound(gift_nifty.refresh)
        try:
            spot = (engine.snapshot() or {}).get("spot") if engine else None
        except Exception:
            spot = None
        gift.set_content(gift_nifty.badge_html(gift_nifty.current(), spot))

    ui.timer(2.0, refresh)
    ui.timer(3.0, refresh_gift)
