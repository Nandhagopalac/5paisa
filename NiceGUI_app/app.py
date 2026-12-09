"""NiceGUI front end. Run from the project folder:

    python -m NiceGUI_app.app                 # WebSocket first, REST fallback (like the Streamlit app)
    python -m NiceGUI_app.app --feed rest     # REST only, to compare speed
    python -m NiceGUI_app.app --feed demo     # made-up prices, to look at the screen
    python -m NiceGUI_app.app --no-record     # show only: do not write the history files

Open http://localhost:8081 . The Streamlit dashboard (port 8501) is not touched and can run too, but only one of
the two should record (write the history files): by default this app does not record if it sees the Streamlit
dashboard writing."""
import argparse
import time

from nicegui import app, ui

from NiceGUI_app.engine import Engine

PORT = 8081
engine = None

CSS = """
body{background:#f4f6fb}
.num{font-variant-numeric:tabular-nums;text-align:right}
.up{color:#059669}.dn{color:#dc2626}.flat{color:#64748b}
.buy-ce{background:#dcfce7;color:#15803d;font-weight:700;padding:0 6px;border-radius:4px}
.buy-pe{background:#fee2e2;color:#b91c1c;font-weight:700;padding:0 6px;border-radius:4px}
.nobuy{color:#94a3b8}
.q-table th,.q-table td{padding:2px 6px !important;font-size:12px}
.q-table__container{max-height:430px;overflow:auto}
"""


def tone(value):
    return "up" if value and value > 0 else "dn" if value and value < 0 else "flat"


def money(value, digits=2):
    return "-" if value is None else f"{value:,.{digits}f}"


def build_page():
    ui.add_css(CSS)
    with ui.row().classes("w-full items-center gap-4 bg-white rounded p-2 shadow-sm"):
        ui.label("NIFTY · NiceGUI").classes("text-lg font-bold")
        spot = ui.label("-").classes("text-xl font-bold num")
        info = ui.label("").classes("text-xs text-slate-500")
        speed = ui.label("").classes("text-xs text-slate-500")
        buy = ui.html("").classes("text-sm")
    warn = ui.label("").classes("text-red-600 text-sm")

    with ui.row().classes("w-full no-wrap items-start gap-3"):
        with ui.column().classes("gap-2").style("flex:3;min-width:0"):
            ui.label("ATM synthetic future").classes("font-bold text-sm")
            atm_cols = [{"name": n, "label": l, "field": n, "align": "right"} for n, l in (
                ("mode", "Mode"), ("strike", "Strike"), ("ce", "CE"), ("pe", "PE"), ("synthetic", "Synthetic"),
                ("basis", "Basis"), ("ce_iv", "CE IV %"), ("pe_iv", "PE IV %"),
                ("ce_intrinsic", "CE intrinsic"), ("pe_intrinsic", "PE intrinsic"))]
            atm = ui.table(columns=atm_cols, rows=[], row_key="mode").props("dense flat").classes("w-full")
            ui.label("Signals (newest first)").classes("font-bold text-sm")
            sig_cols = [{"name": n, "label": l, "field": n, "align": "right"} for n, l in (
                ("time", "Time"), ("spot", "NIFTY"), ("strike", "Strike"), ("ce", "CE"), ("pe", "PE"),
                ("ce_intrinsic", "CE intr."), ("pe_intrinsic", "PE intr."), ("ce_signal", "CE signal"),
                ("pe_signal", "PE signal"), ("cum_ce", "Cum CE"), ("cum_pe", "Cum PE"))]
            sig = ui.table(columns=sig_cols, rows=[], row_key="time").props("dense flat").classes("w-full")
            sig.add_slot("body-cell-ce_signal", '<q-td :props="props" class="text-right">'
                         '<span :class="props.value==\'BUY\'?\'buy-ce\':\'nobuy\'">{{props.value}}</span></q-td>')
            sig.add_slot("body-cell-pe_signal", '<q-td :props="props" class="text-right">'
                         '<span :class="props.value==\'BUY\'?\'buy-pe\':\'nobuy\'">{{props.value}}</span></q-td>')
        with ui.column().classes("gap-2").style("flex:2;min-width:0"):
            top = ui.label("Stocks by weight").classes("font-bold text-sm")
            st_cols = [{"name": n, "label": l, "field": n, "align": "left" if n == "sym" else "right"} for n, l in (
                ("sym", "Stock"), ("wt", "Wt %"), ("ltp", "LTP"), ("pct", "Chg %"), ("imp", "Impact"))]
            stocks = ui.table(columns=st_cols, rows=[], row_key="sym").props("dense flat").classes("w-full")
            stocks.add_slot("body-cell-pct", '<q-td :props="props" class="text-right">'
                            '<span :class="props.value>0?\'up\':props.value<0?\'dn\':\'flat\'">{{props.value}}</span></q-td>')

    state = {"version": -1, "sig": None}

    def refresh():
        snap = engine.snapshot()
        if snap["version"] == state["version"]:
            age = time.time() - snap["updated"] if snap["updated"] else None
            speed.set_text(f"cycle {snap['cycle_ms']:.0f} ms · data {age:.1f}s old" if age is not None and snap.get("cycle_ms") else "")
            return
        state["version"] = snap["version"]
        spot.set_text(money(snap["spot"]))
        info.set_text(f"expiry {snap['expiry']} · feed {snap['feed']} · websocket {snap['ws']} · "
                      f"{'recording' if snap['record'] else 'not recording (another app records, or --no-record)'}")
        speed.set_text(f"cycle {snap['cycle_ms']:.0f} ms · data 0.0s old" if snap.get("cycle_ms") else "")
        warn.set_text(snap.get("error") or "")
        rows = [{**r, **{k: money(r[k]) for k in ("ce", "pe", "synthetic", "basis", "ce_intrinsic", "pe_intrinsic")},
                 "strike": f"{r['strike']:,.0f}", "ce_iv": money(r.get("ce_iv"), 1), "pe_iv": money(r.get("pe_iv"), 1)}
                for r in snap["rows"]]
        if atm.rows != rows:
            atm.rows = rows
            atm.update()
        signals = snap.get("signals") or {}
        ce, pe = signals.get("last", ("-", "-"))
        buy.set_content(f'CE <span class="{"buy-ce" if ce == "BUY" else "nobuy"}">{ce}</span> &nbsp; '
                        f'PE <span class="{"buy-pe" if pe == "BUY" else "nobuy"}">{pe}</span>')
        key = (signals.get("summary", {}).get("seconds"), len(signals.get("rows", [])))
        if key != state["sig"]:
            state["sig"] = key
            sig.rows = [{**r, "time": r["time"], "strike": f"{r['strike']:,.0f}",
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
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()
    engine = Engine(feed=args.feed, record=False if (args.no_record or args.feed == "demo") else None)
    app.on_startup(engine.start)
    app.on_shutdown(engine.stop)
    ui.run(port=args.port, title="NIFTY · NiceGUI", reload=False, show=False)


if __name__ in {"__main__", "__mp_main__"}:
    main()
