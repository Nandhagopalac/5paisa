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
import time

from Option_chain import quiet_py5paisa

quiet_py5paisa.quiet_streamlit()   # before the modules below import streamlit's cache helpers

from nicegui import Client, app, background_tasks, ui

from NiceGUI_app import autoreload, bse_tab, global_tab, sensex_update, history_tab, journal_tab, legacy, live_tab, rules_tab, theme
from NiceGUI_app.engine import Engine

PORT = 8081
engine = None


def build_page():
    ui.add_head_html(theme.FONT_LINK)
    ui.add_head_html(theme.KEEP_OPEN_SCRIPT)
    ui.add_head_html(RELOAD_SCRIPT)
    ui.add_css(legacy.page_css() + theme.EXTRA_CSS)
    with ui.tabs(value="live").props("dense no-caps") as tabs:
        live = ui.tab("live", label="📊 Nifty")
        bse = ui.tab("bse", label="🏛️ BSE Sensex")
        rules = ui.tab("rules", label="⚙️ Trading Rules")
        hist = ui.tab("history", label="🕘 History details")
        journ = ui.tab("journal", label="📒 Journal")
        world = ui.tab("world", label="🌍 Global markets")
    with ui.tab_panels(tabs, value="live").classes("w-full"):
        with ui.tab_panel(live):
            live_tab.build_live(engine, lambda: tabs.value == "live")
        with ui.tab_panel(bse):
            bse_tab.build_bse(engine, lambda: tabs.value == "bse")
        with ui.tab_panel(rules):
            rules_tab.build_rules(engine)
        with ui.tab_panel(hist):
            history_tab.build_history(engine, lambda: tabs.value == "history")
        with ui.tab_panel(journ):
            journal_tab.build_journal()
        with ui.tab_panel(world):
            global_tab.build_global(lambda: tabs.value == "world", engine)


@ui.page("/")
def index():
    build_page()


def refresh_pages():
    """Every connected browser page loads the new screen code."""
    for client in list(Client.instances.values()):
        if client.has_socket_connection:
            client.run_javascript("location.reload()")


START_ID = str(time.time())   # changes on every start of the program
WAIT_FOR_OLD_TAB_SECONDS = 6.0

# Pages reload themselves when the program restarts (checked every 2 s), so a tab that is already open just comes back to life.
RELOAD_SCRIPT = """<script>
(function(){var id=null,down=false;
setInterval(function(){fetch('/_alive',{cache:'no-store'}).then(function(r){return r.json();}).then(function(d){
 if(id===null){id=d.id;}else if(d.id!==id||down){location.reload();}down=false;}).catch(function(){down=true;});},2000);})();
</script>"""


async def open_browser_if_needed(url, connected, opener=None, wait=WAIT_FOR_OLD_TAB_SECONDS):
    """Open the dashboard in the browser only when no tab came back by itself. A tab that is already open reloads and
    reconnects within a few seconds of a restart; then nothing more is opened, so tabs never pile up."""
    import webbrowser
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if connected():
            print("Dashboard tab already open - it was refreshed; no new tab opened.")
            return False
        await asyncio.sleep(0.5)
    (opener or webbrowser.open)(url)
    return True


def wait_for_port(port, seconds=15.0, sleep=time.sleep, clock=time.monotonic):
    """True when nothing is using the port (after a restart the old copy needs a moment to let go of it)."""
    import socket
    deadline = clock() + seconds
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 0)
            try:
                probe.bind(("0.0.0.0", port))
                return True
            except OSError:
                pass
        if clock() >= deadline:
            return False
        sleep(0.5)


def main():
    global engine
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--feed", choices=("websocket", "rest", "demo"), default="websocket")
    parser.add_argument("--no-record", action="store_true", help="do not write the history files")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser automatically")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--auto-restart", action="store_true",
                        help="restart by itself when the program files change (use start_nicegui.cmd, which loops)")
    args = parser.parse_args()
    if not wait_for_port(args.port):
        print(f"\nPort {args.port} is already in use: another copy of this dashboard is still running.\n"
              f"Close its window (or run NiceGUI_app\\start_nicegui.cmd, which closes it for you), then start again.")
        raise SystemExit(1)
    quiet_py5paisa.quiet()   # no 'Success' line for every request
    logging.getLogger("streamlit").setLevel(logging.ERROR)   # the 'No runtime found' notice is harmless
    engine = Engine(feed=args.feed, record=False if (args.no_record or args.feed == "demo") else None)
    async def quiet_resets():
        asyncio.get_running_loop().set_exception_handler(quiet_py5paisa.ignore_connection_reset)

    @app.get("/_alive")
    def alive():
        return {"id": START_ID}

    def any_tab():
        return any(client.has_socket_connection for client in Client.instances.values())

    if not args.no_browser:
        url = f"http://localhost:{args.port}"
        app.on_startup(lambda: background_tasks.create(open_browser_if_needed(url, any_tab)))

    app.on_startup(quiet_resets)
    app.on_startup(engine.start)
    if args.feed != "demo":
        app.on_startup(lambda: background_tasks.create(sensex_update.daily_loop()))   # Sensex weights, once a day
    app.on_shutdown(engine.stop)
    if args.auto_restart:
        app.on_startup(lambda: background_tasks.create(autoreload.hot_reload_loop(engine.stop, refresh_pages)))
    ui.run(port=args.port, title="NIFTY · NiceGUI", reload=False, show=False)


if __name__ in {"__main__", "__mp_main__"}:
    main()
