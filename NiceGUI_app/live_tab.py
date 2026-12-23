"""The Live tab of the NiceGUI page (same blocks as the Streamlit Live tab)."""
import time
from datetime import datetime

from nicegui import ui

from NiceGUI_app import legacy  # noqa: F401  (page_css is added by the app)
from NiceGUI_app import profile
from Option_chain import signal_cache
from Option_chain import synthetic_future_cum_intrinsic as ci
from Option_chain import synthetic_future_signal_history as history
from Option_chain.synthetic_future import INDIA_TIME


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


def build_live(engine, active):
    """active() tells whether the Live tab is showing; nothing is redrawn while another tab is open."""
    with ui.element("div").classes("stack"):
        status = ui.label("").classes("text-xs text-slate-500 b-status")
        decision = ui.html("").classes("card decide w-full b-decide")
        nifty = ui.html("").classes("w-full b-nifty")
        with ui.element("div").classes("w-full b-nse").style("display:flex;flex-wrap:wrap;gap:10px;align-items:flex-start"):
            nse = ui.html("").style("flex:1 1 360px;min-width:0")   # old: NSE website, Top 20 contracts
            wsvol = ui.html("").style("flex:1 1 360px;min-width:0")  # new: 5paisa WebSocket volume of the NIFTY options
        card = ui.html("").classes("w-full b-card")
        glance = ui.html("").classes("w-full b-glance")
        with ui.element("div").classes("w-full b-pair").style("display:flex;flex-wrap:wrap;gap:10px;align-items:flex-start"):
            with ui.column().classes("gap-2").style("flex:1 1 420px;min-width:0"):
                strip = ui.html("").classes("card w-full")
                race_box = ui.html("").classes("w-full")
            with ui.element("div").classes("card b-prof").style("padding:8px 12px;flex:0 0 360px;max-width:100%"):
                ui.label("Intrinsic by strike (spot ± 500)").style("font-size:12px;font-weight:700;color:#334155")
                prof_line = ui.html("").style("font-size:12px;margin:1px 0 3px")
                prof_table = ui.html("").classes("w-full")
        with ui.expansion("More: cumulative intrinsic and second by second (closed unless you open it)").props("dense").classes("w-full b-more") as more:
            cum = ui.html("").classes("w-full b-cum")
            with ui.element("div").classes("b-sig"):
                ui.label("Second by second (newest first)").style("font-size:12px;font-weight:700;color:#334155")
                rows_choice = ui.select([300, 1000, 5000, "All"], value=300).props("dense outlined").style("width:110px")
                signals = ui.html("").classes("w-full")
        with ui.element("div").classes("b-panel"):
            with ui.row().classes("items-center gap-2"):
                ui.label("Synthetic future · expiry").style("font-size:12px;font-weight:700;color:#334155")
                options = {e.isoformat(): f"{e:%a %d %b %Y}" for e in engine.expiries}
                ui.select(options, value=engine.panel_expiry.isoformat() if engine.panel_expiry else None,
                          on_change=lambda e: engine.set_panel_expiry(datetime.fromisoformat(e.value).date())
                          ).props("dense outlined").style("width:170px")
            panel_error = ui.label("").classes("text-red-600 text-xs")
            with ui.element("div").classes("panel-row"):
                panel = ui.html("").classes("panel-left")
                ohlc = ui.html("").classes("panel-right")

    state = {"prof": None, "version": -1, "shown": {}, "sig": None, "info": ""}

    def put(name, element, html):
        if state["shown"].get(name) != html:
            state["shown"][name] = html
            element.set_content(html)

    def refresh_profile():
        view = engine.profile_view
        if view is None or (view["table"], view["race"]) == state["prof"]:
            return
        state["prof"] = (view["table"], view["race"])
        race_box.set_content(view["race"])
        prof_table.set_content(view["table"])
        prof_line.set_content(profile.side_line(view["last"]))

    def refresh():
        if not active():
            return
        refresh_profile()
        snap = engine.snapshot()
        age = time.time() - snap["updated"] if snap["updated"] else None
        speed = (f"updated {time.strftime('%H:%M:%S', time.localtime(snap['updated']))} ({age:.1f} s ago)"
                 f" · cycle {snap['cycle_ms']:.0f} ms") if age is not None and snap.get("cycle_ms") else ""
        status.set_text(state["info"] + speed)
        if snap["version"] == state["version"]:
            return
        state["version"] = snap["version"]
        if "expiry" not in snap:   # the first price cycle has not finished yet (start-up, or no connection yet)
            state["info"] = f"Starting... waiting for the first prices{' · ' + snap['error'] if snap.get('error') else ''} · "
            return
        try:
            expiry = datetime.fromisoformat(snap["expiry"]).strftime("%d-%b-%Y")
        except ValueError:
            expiry = snap["expiry"]
        state["info"] = (f"Option expiry {expiry} · feed {snap.get('feed', '-')} · ws {snap.get('ws', '-')} · "
                         f"{'recording' if snap.get('record') else 'not recording'}"
                         f"{' · stock prices are the last saved ones (' + snap['stocks_asof'] + ')' if snap.get('stocks_asof') else ''}"
                         f"{' · stock prices traded ' + snap['stocks_time'] if snap.get('stocks_time') and not snap.get('stocks_asof') else ''}"
                         f"{' · ' + snap['error'] if snap.get('error') else ''} · ")
        blocks = snap.get("html") or {}
        put("decision", decision, decision_html(snap.get("decision")))
        put("nifty", nifty, blocks.get("nifty", '<div class="card">Waiting for stock prices...</div>'))
        put("nse", nse, blocks.get("nse", ""))
        put("wsvol", wsvol, blocks.get("wsvol", ""))
        put("glance", glance, blocks.get("glance", ""))
        put("strip", strip, blocks.get("strip", ""))
        put("card", card, blocks.get("card", '<div class="card">Waiting for prices...</div>'))
        put("cum", cum, blocks.get("cum", ""))
        put("panel", panel, blocks.get("panel") or '<div class="card">Waiting for prices...</div>')
        put("ohlc", ohlc, blocks.get("ohlc", ""))
        panel_error.set_text(blocks.get("panel_error", ""))
        day = datetime.now(INDIA_TIME).date().isoformat()
        cache = signal_cache.get(day)
        key = (cache.count, rows_choice.value, ci.SHOW_NO_BUY, bool(more.value))
        if more.value and key != state["sig"]:   # the big table is only built while it is open
            state["sig"] = key
            if not cache.count:
                put("signals", signals, '<div class="card">No signals recorded today yet. Seconds are recorded '
                                        'between 09:15 and 15:30 while an app is recording.</div>')
            else:
                limit = None if rows_choice.value == "All" else int(rows_choice.value)
                put("signals", signals, history._table(cache.newest(limit, buy_only=not ci.SHOW_NO_BUY)))

    ui.timer(0.1, refresh)


