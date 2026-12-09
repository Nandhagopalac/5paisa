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
import logging
import time
from datetime import datetime

from nicegui import app, ui

from NiceGUI_app import legacy
from NiceGUI_app.engine import Engine
from Option_chain import quiet_py5paisa
from Option_chain import signal_cache
from Option_chain import synthetic_future_cum_intrinsic as ci
from Option_chain import synthetic_future_signal_history as history
from Option_chain.synthetic_future import INDIA_TIME

PORT = 8081
engine = None

FONT_LINK = ('<link rel="preconnect" href="https://fonts.googleapis.com">'
             '<link href="https://fonts.googleapis.com/css2?family=Source+Sans+3:wght@400;600;700;800&display=swap" rel="stylesheet">')
EXTRA_CSS = """
/* the font of the Streamlit dashboard (Source Sans), so letters look the same */
body,.q-field,.q-menu,.q-item,.q-table,.q-btn{font-family:"Source Sans 3","Source Sans Pro",-apple-system,"Segoe UI",Arial,sans-serif !important}
body{background:#eef2f8;margin:0;font-size:14px}
.nicegui-content{padding:6px 10px !important;gap:6px !important;align-items:stretch !important;max-width:100% !important}
.q-field__control{min-height:28px !important;height:28px !important}
.decide .verdict{font-weight:800;font-size:13px;padding:1px 8px;border-radius:5px;display:inline-block}
.v-go{background:#16a36a;color:#fff}.v-wait{background:#e2e8f0;color:#475569}.v-no{background:#fee2e2;color:#b91c1c}
.up{color:#059669}.dn{color:#dc2626}.flat{color:#64748b}
.rcs{display:flex;flex-wrap:wrap;gap:3px;margin-top:3px}.rc{font-size:11px;border-radius:4px;padding:0 6px}
.rok{background:#ecfdf5;color:#047857}.rno{background:#fee2e2;color:#b91c1c;font-weight:600}
.stack{display:flex;flex-direction:column;gap:6px;width:100%}
.b-status{order:0}.b-decide{order:1}.b-glance{display:none}.b-nifty{order:2}.b-nse{order:3}.b-card{order:4}.b-cum{order:5}.b-sig{order:6}
/* half-width window (split screen): the trading numbers first, the 50 stocks last, bigger text */
@media (max-width:1000px){
  .b-card{display:none}.b-glance{display:block;order:2}.b-cum{order:3}.b-sig{order:4}.b-nifty{order:5}.b-nse{order:6}
  .wrap{grid-template-columns:1fr !important}.side{order:-1;display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr))}
  .tables{grid-template-columns:repeat(2,1fr) !important}
  .topbar .chip{font-size:.8rem}
  table.tbl{font-size:12px !important}
}
@media (max-width:560px){.tables{grid-template-columns:1fr !important}}
"""


def decision_html(d):
    """The entry verdict plus one small chip per rule: ✔ passes, ✘ fails (with its numbers)."""
    if not d:
        return '<span class="flat">waiting for data...</span>'
    side = d["side"]
    if side is None:
        names = ", ".join(f"{sym} {pct:+.2f}%" for sym, pct in d["top"]) or "no data"
        return (f'<span class="verdict v-wait">WAIT</span> <span class="flat" style="font-size:12px">'
                f'top {d["top_stocks"]} stocks not all up or all down · {names}</span>')
    checks = d["checks"][side]
    ok = all(c[1] for c in checks)
    if ok and d["market_open"]:
        head = f'<span class="verdict v-go">{side} · ALL RULES OK</span>'
    elif ok:
        head = f'<span class="verdict v-wait">{side} · rules ok, market closed</span>'
    else:
        head = f'<span class="verdict v-no">{side} · rules not met</span>'
    chips = "".join(
        f'<span class="rc {"rok" if good else "rno"}">{"✔" if good else "✘"} {name}'
        f'{"" if good else " · " + str(detail)}</span>' for name, good, detail in checks)
    return f'{head}<div class="rcs">{chips}</div>'


def build_page():
    ui.add_head_html(FONT_LINK)
    ui.add_css(legacy.page_css() + EXTRA_CSS)
    with ui.element("div").classes("stack"):
        status = ui.label("").classes("text-xs text-slate-500 b-status")
        decision = ui.html("").classes("card decide w-full b-decide")
        nifty = ui.html("").classes("w-full b-nifty")
        nse = ui.html("").classes("w-full b-nse")
        card = ui.html("").classes("w-full b-card")
        glance = ui.html("").classes("w-full b-glance")
        cum = ui.html("").classes("w-full b-cum")
        with ui.element("div").classes("b-sig"):
            ui.label("Second by second (newest first)").style("font-size:12px;font-weight:700;color:#334155")
            rows_choice = ui.select([300, 1000, 5000, "All"], value=300).props("dense outlined").style("width:110px")
            signals = ui.html("").classes("w-full")

    state = {"version": -1, "shown": {}, "sig": None, "info": ""}

    def put(name, element, html):
        if state["shown"].get(name) != html:
            state["shown"][name] = html
            element.set_content(html)

    def refresh():
        snap = engine.snapshot()
        age = time.time() - snap["updated"] if snap["updated"] else None
        speed = (f"updated {time.strftime('%H:%M:%S', time.localtime(snap['updated']))} ({age:.1f} s ago)"
                 f" · cycle {snap['cycle_ms']:.0f} ms") if age is not None and snap.get("cycle_ms") else ""
        status.set_text(state["info"] + speed)
        if snap["version"] == state["version"]:
            return
        state["version"] = snap["version"]
        try:
            expiry = datetime.fromisoformat(snap["expiry"]).strftime("%d-%b-%Y")
        except ValueError:
            expiry = snap["expiry"]
        state["info"] = (f"Option expiry {expiry} · feed {snap['feed']} · ws {snap['ws']} · "
                         f"{'recording' if snap['record'] else 'not recording'}"
                         f"{' · ' + snap['error'] if snap.get('error') else ''} · ")
        blocks = snap.get("html") or {}
        put("decision", decision, decision_html(snap.get("decision")))
        put("nifty", nifty, blocks.get("nifty", '<div class="card">Waiting for stock prices...</div>'))
        put("nse", nse, blocks.get("nse", ""))
        put("glance", glance, blocks.get("glance", ""))
        put("card", card, blocks.get("card", '<div class="card">Waiting for prices...</div>'))
        put("cum", cum, blocks.get("cum", ""))
        day = datetime.now(INDIA_TIME).date().isoformat()
        cache = signal_cache.get(day)
        key = (cache.count, rows_choice.value, ci.SHOW_NO_BUY)
        if key != state["sig"]:
            state["sig"] = key
            if not cache.count:
                put("signals", signals, '<div class="card">No signals recorded today yet. Seconds are recorded '
                                        'between 09:15 and 15:30 while an app is recording.</div>')
            else:
                limit = None if rows_choice.value == "All" else int(rows_choice.value)
                put("signals", signals, history._table(cache.newest(limit, buy_only=not ci.SHOW_NO_BUY)))

    ui.timer(0.1, refresh)


@ui.page("/")
def index():
    build_page()


def main():
    global engine
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--feed", choices=("websocket", "rest", "demo"), default="websocket")
    parser.add_argument("--no-record", action="store_true", help="do not write the history files")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser automatically")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    quiet_py5paisa.quiet()   # no 'Success' line for every request
    logging.getLogger("streamlit").setLevel(logging.ERROR)   # the 'No runtime found' notice is harmless
    engine = Engine(feed=args.feed, record=False if (args.no_record or args.feed == "demo") else None)
    app.on_startup(engine.start)
    app.on_shutdown(engine.stop)
    ui.run(port=args.port, title="NIFTY · NiceGUI", reload=False, show=not args.no_browser)


if __name__ in {"__main__", "__mp_main__"}:
    main()
