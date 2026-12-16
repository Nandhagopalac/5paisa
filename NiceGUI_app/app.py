"""NiceGUI front end. Run from the project folder:

    python -m NiceGUI_app.app                 # WebSocket first, REST fallback (like the Streamlit app)
    python -m NiceGUI_app.app --feed rest     # REST only, to compare speed
    python -m NiceGUI_app.app --feed demo     # made-up prices, to look at the screen
    python -m NiceGUI_app.app --no-record     # show only: do not write the history files
    python -m NiceGUI_app.app --no-browser    # do not open the browser automatically

The page opens at http://localhost:8081 and looks like the Streamlit Live tab (it reuses its HTML and colours).
The Streamlit dashboard (port 8501) is not touched and can run too, but only one of the two should record (write
the history files): by default this app does not record if it sees the Streamlit dashboard writing."""
import argparse
import asyncio
import logging

from Option_chain import quiet_py5paisa

quiet_py5paisa.quiet_streamlit()   # before the modules below import streamlit's cache helpers

from nicegui import Client, app, background_tasks, ui

from NiceGUI_app import autoreload, history_tab, journal_tab, legacy, live_tab, rules_tab, theme
from NiceGUI_app.engine import Engine

PORT = 8081
engine = None


def build_page():
    ui.add_head_html(theme.FONT_LINK)
    ui.add_head_html(theme.KEEP_OPEN_SCRIPT)
    ui.add_css(legacy.page_css() + theme.EXTRA_CSS)
    with ui.tabs(value="live").props("dense no-caps") as tabs:
        live = ui.tab("live", label="📊 Live")
        rules = ui.tab("rules", label="⚙️ Trading Rules")
        hist = ui.tab("history", label="🕘 History details")
        journ = ui.tab("journal", label="📒 Journal")
    with ui.tab_panels(tabs, value="live").classes("w-full"):
        with ui.tab_panel(live):
            live_tab.build_live(engine, lambda: tabs.value == "live")
        with ui.tab_panel(rules):
            rules_tab.build_rules(engine)
        with ui.tab_panel(hist):
            history_tab.build_history(engine, lambda: tabs.value == "history")
        with ui.tab_panel(journ):
            journal_tab.build_journal()


@ui.page("/")
def index():
    build_page()


def refresh_pages():
    """Every connected browser page loads the new screen code."""
    for client in list(Client.instances.values()):
        if client.has_socket_connection:
            client.run_javascript("location.reload()")


def main():
    global engine
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--feed", choices=("websocket", "rest", "demo"), default="websocket")
    parser.add_argument("--no-stoploss", action="store_true", help="do not run the stop-loss watcher inside this app")
    parser.add_argument("--no-record", action="store_true", help="do not write the history files")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser automatically")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--auto-restart", action="store_true",
                        help="restart by itself when the program files change (use start_nicegui.cmd, which loops)")
    args = parser.parse_args()
    quiet_py5paisa.quiet()   # no 'Success' line for every request
    logging.getLogger("streamlit").setLevel(logging.ERROR)   # the 'No runtime found' notice is harmless
    engine = Engine(feed=args.feed, record=False if (args.no_record or args.feed == "demo") else None)
    async def quiet_resets():
        asyncio.get_running_loop().set_exception_handler(quiet_py5paisa.ignore_connection_reset)

    app.on_startup(quiet_resets)
    app.on_startup(engine.start)

    def start_stoploss():
        """The stop-loss watcher lives in this always-on window (real feed only; the demo has no broker)."""
        import threading
        from Rulebased_trading import stoploss
        if args.feed == "demo" or args.no_stoploss:
            return
        if not stoploss.single_instance():
            print("[STOP-LOSS] another stop-loss watcher is already running on this PC - not started here")
            return
        threading.Thread(target=stoploss.watch, kwargs={"say": lambda text: print(f"[STOP-LOSS] {text}"), "heartbeat": False},
                         daemon=True).start()
        print("[STOP-LOSS] watcher running inside this window (places stops only while Stop-loss is switched on in Trading Rules)")

    app.on_startup(start_stoploss)
    app.on_shutdown(engine.stop)
    if args.auto_restart:
        app.on_startup(lambda: background_tasks.create(autoreload.hot_reload_loop(engine.stop, refresh_pages)))
    ui.run(port=args.port, title="NIFTY · NiceGUI", reload=False, show=not args.no_browser)


if __name__ in {"__main__", "__mp_main__"}:
    main()
