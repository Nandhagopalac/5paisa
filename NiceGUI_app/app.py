"""NiceGUI front end. Run from the project folder:

    python -m NiceGUI_app.app                 # WebSocket first, REST fallback (like the Streamlit app)
    python -m NiceGUI_app.app --feed rest     # REST only, to compare speed
    python -m NiceGUI_app.app --feed demo     # made-up prices, to look at the screen
    python -m NiceGUI_app.app --no-record     # show only: do not write the history files

Open http://localhost:8081 . The Streamlit dashboard (port 8501) is not touched and can run too, but only one of
the two should record (write the history files): by default this app does not record if it sees the Streamlit
dashboard writing."""
import argparse
import logging
import time

from nicegui import app, ui

from NiceGUI_app.engine import Engine
from Option_chain import quiet_py5paisa

PORT = 8081
engine = None

CSS = """
body{background:#f4f6fb}
.up{color:#059669}.dn{color:#dc2626}.flat{color:#64748b}
.buy-ce{background:#dcfce7;color:#15803d;font-weight:700;padding:0 6px;border-radius:4px}
.buy-pe{background:#fee2e2;color:#b91c1c;font-weight:700;padding:0 6px;border-radius:4px}
.nobuy{color:#94a3b8}
.q-table th,.q-table td{padding:1px 5px !important;font-size:12px;height:22px}
.q-table__container{max-height:340px;overflow:auto}
.sections{display:flex;flex-wrap:wrap;gap:8px;width:100%}
.sec{flex:1 1 360px;min-width:0;display:flex;flex-direction:column;gap:4px}
.card{background:#fff;border:1px solid #dde5f0;border-radius:8px;padding:6px 8px}
.top{position:sticky;top:0;z-index:5}
.cells{display:grid;grid-template-columns:repeat(auto-fit,minmax(78px,1fr));gap:4px 10px}
.cells .l{font-size:9px;color:#64748b}.cells .v{font-size:15px;font-weight:700;font-variant-numeric:tabular-nums}
.chk{font-size:12px;line-height:1.5}.chk b{display:inline-block;width:16px}
.verdict{font-weight:800;font-size:14px;padding:1px 8px;border-radius:5px}
.v-go{background:#16a36a;color:#fff}.v-wait{background:#e2e8f0;color:#475569}.v-no{background:#fee2e2;color:#b91c1c}
@media (max-width:760px){.wide{display:none}}
"""


def tone(value):
    return "up" if value and value > 0 else "dn" if value and value < 0 else "flat"


def money(value, digits=2):
    return "-" if value is None else f"{value:,.{digits}f}"


def badge(label, value):
    css = ("buy-ce" if label == "CE" else "buy-pe") if value == "BUY" else "nobuy"
    return f'{label} <span class="{css}">{value}</span>'


def cell(label, value, css=""):
    return f'<div><div class="l">{label}</div><div class="v {css}">{value}</div></div>'


def decision_html(d):
    """The entry verdict and the checks of the side the market points to."""
    if not d:
        return '<span class="flat">waiting for data...</span>'
    side = d["side"]
    if side is None:
        names = ", ".join(f"{sym} {pct:+.2f}%" for sym, pct in d["top"]) or "no data"
        return (f'<span class="verdict v-wait">WAIT</span> &nbsp;top {d["top_stocks"]} stocks are not all positive '
                f'or all negative<br><span class="flat" style="font-size:11px">{names}</span>')
    checks = d["checks"][side]
    ok = all(c[1] for c in checks)
    if ok and d["market_open"]:
        head = f'<span class="verdict v-go">{side} · ALL RULES OK</span>'
    elif ok:
        head = f'<span class="verdict v-wait">{side} · rules ok, market closed</span>'
    else:
        head = f'<span class="verdict v-no">{side} · rules not met</span>'
    lines = "".join(f'<div><b class="{"up" if good else "dn"}">{"✔" if good else "✘"}</b>{name} '
                    f'<span class="flat" style="font-size:11px">{detail}</span></div>' for name, good, detail in checks)
    return f'{head}<div class="chk" style="margin-top:4px">{lines}</div>'


def build_page():
    ui.add_css(CSS)
    with ui.element("div").classes("card top w-full"):
        with ui.row().classes("items-center gap-3 no-wrap"):
            ui.label("NIFTY").classes("font-bold")
            spot = ui.label("-").classes("text-xl font-bold").style("font-variant-numeric:tabular-nums")
            buy = ui.html("").classes("text-sm")
            verdict = ui.html("").classes("text-sm")
        status = ui.label("").classes("text-xs text-slate-500")
        warn = ui.label("").classes("text-red-600 text-xs")

    with ui.element("div").classes("sections"):
        with ui.element("div").classes("sec"):
            ui.label("Entry decision").classes("font-bold text-sm")
            decision = ui.html("").classes("card")
            ui.label("ATM synthetic future").classes("font-bold text-sm")
            cells = ui.html("").classes("card")
            ui.label("Signals (newest first)").classes("font-bold text-sm")
            sig_cols = [{"name": n, "label": l, "field": n, "align": "right",
                         "classes": "wide" if n in ("spot", "cum_ce", "cum_pe") else "",
                         "headerClasses": "wide" if n in ("spot", "cum_ce", "cum_pe") else ""} for n, l in (
                ("time", "Time"), ("spot", "NIFTY"), ("strike", "Strike"), ("ce", "CE"), ("pe", "PE"),
                ("ce_intrinsic", "CE intr."), ("pe_intrinsic", "PE intr."), ("ce_signal", "CE sig"),
                ("pe_signal", "PE sig"), ("cum_ce", "Cum CE"), ("cum_pe", "Cum PE"))]
            sig = ui.table(columns=sig_cols, rows=[], row_key="time").props("dense flat").classes("w-full")
            sig.add_slot("body-cell-ce_signal", '<q-td :props="props" class="text-right">'
                         '<span :class="props.value==\'BUY\'?\'buy-ce\':\'nobuy\'">{{props.value}}</span></q-td>')
            sig.add_slot("body-cell-pe_signal", '<q-td :props="props" class="text-right">'
                         '<span :class="props.value==\'BUY\'?\'buy-pe\':\'nobuy\'">{{props.value}}</span></q-td>')
        with ui.element("div").classes("sec"):
            top = ui.label("Stocks by weight").classes("font-bold text-sm")
            st_cols = [{"name": n, "label": l, "field": n, "align": "left" if n == "sym" else "right",
                        "classes": "wide" if n in ("wt", "ltp") else "",
                        "headerClasses": "wide" if n in ("wt", "ltp") else ""} for n, l in (
                ("sym", "Stock"), ("wt", "Wt %"), ("ltp", "LTP"), ("pct", "Chg %"), ("imp", "Impact"))]
            stocks = ui.table(columns=st_cols, rows=[], row_key="sym").props("dense flat").classes("w-full")
            stocks.add_slot("body-cell-pct", '<q-td :props="props" class="text-right">'
                            '<span :class="props.value>0?\'up\':props.value<0?\'dn\':\'flat\'">{{props.value}}</span></q-td>')

    state = {"version": -1, "sig": None}

    def refresh():
        snap = engine.snapshot()
        age = time.time() - snap["updated"] if snap["updated"] else None
        speed = f"cycle {snap['cycle_ms']:.0f} ms · data {age:.1f}s old" if age is not None and snap.get("cycle_ms") else ""
        if snap["version"] == state["version"]:
            if age is not None:
                status.set_text(state.get("info", "") + speed)
            return
        state["version"] = snap["version"]
        spot.set_text(money(snap["spot"]))
        state["info"] = (f"{snap['expiry']} · {snap['feed']} · ws {snap['ws']} · "
                         f"{'recording' if snap['record'] else 'not recording'} · ")
        status.set_text(state["info"] + speed)
        warn.set_text(snap.get("error") or "")
        atm_row = next((r for r in snap["rows"] if r["mode"] == "ATM"), None)
        if atm_row:
            cells.set_content('<div class="cells">' + cell("Strike", f"{atm_row['strike']:,.0f}")
                              + cell("CE", money(atm_row["ce"])) + cell("PE", money(atm_row["pe"]))
                              + cell("Synthetic", money(atm_row["synthetic"]))
                              + cell("Basis", money(atm_row["basis"]), tone(atm_row["basis"]))
                              + cell("CE IV %", money(atm_row.get("ce_iv"), 1))
                              + cell("PE IV %", money(atm_row.get("pe_iv"), 1))
                              + cell("CE intrinsic", money(atm_row["ce_intrinsic"]))
                              + cell("PE intrinsic", money(atm_row["pe_intrinsic"])) + '</div>')
        signals = snap.get("signals") or {}
        ce, pe = signals.get("last", ("-", "-"))
        buy.set_content(badge("CE", ce) + " &nbsp; " + badge("PE", pe))
        d = snap.get("decision")
        decision.set_content(decision_html(d))
        if d and d["side"]:
            good = all(c[1] for c in d["checks"][d["side"]]) and d["market_open"]
            verdict.set_content(f'<span class="verdict {"v-go" if good else "v-no"}">{d["side"]} {"GO" if good else "no"}</span>')
        else:
            verdict.set_content('<span class="verdict v-wait">WAIT</span>')
        key = (signals.get("summary", {}).get("seconds"), len(signals.get("rows", [])))
        if key != state["sig"]:
            state["sig"] = key
            sig.rows = [{**r, "strike": f"{r['strike']:,.0f}",
                         **{k: money(r[k]) for k in ("spot", "ce", "pe", "ce_intrinsic", "pe_intrinsic", "cum_ce", "cum_pe")}}
                        for r in signals.get("rows", [])]
            sig.update()
        stock_rows = [{"sym": r["sym"], "wt": money(r["wt"]), "ltp": money(r["ltp"]), "pct": round(r["pct"], 2),
                       "imp": "-" if r["imp"] is None else f"{r['imp']:+.3f}"} for r in snap["stocks"]]
        if stocks.rows != stock_rows:
            stocks.rows = stock_rows
            stocks.update()
        net = sum(r["imp"] or 0 for r in [x for x in snap["stocks"] if x["wt"] is not None][:5])
        top.set_text(f"Stocks by weight · top-5 impact {net:+.3f} pp")

    ui.timer(0.25, refresh)


@ui.page("/")
def index():
    ui.query("body").classes("p-2")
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
