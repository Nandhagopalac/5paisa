"""The Trading Rules tab: the same cards, switches and numbers as the Streamlit tab, the same review -> confirm -> save
flow and the same file handling (it uses Rulebased_trading/rules_tab.py for everything that is not drawing:
descriptions, validation, backup, atomic save, the edit lock). Saved changes apply at once, as there."""
import re
import time
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from nicegui import ui

from NiceGUI_app import bse_rules, live_tab

from Rulebased_trading import config, hotkey, rules_log, trader
from Rulebased_trading import rules_tab as core

CSS = "".join(rule + "}" for rule in core.STYLE.replace("<style>", "").replace("</style>", "").split("}")
              if re.match(r"\s*\.rules-", rule)) + """
.rules-sections{display:grid;grid-template-columns:repeat(auto-fit,minmax(330px,1fr));gap:12px;width:100%;align-items:start}
.rules-col{display:flex;flex-direction:column;gap:6px;min-width:0}
.rules-stack{display:flex;flex-direction:column;gap:8px}
.rules-section{font-size:14px;font-weight:800;color:#14213d;margin:2px 0 0;padding-bottom:2px;border-bottom:2px solid #cbd5e1;width:100%}
/* compact: every setting fits on one screen */
.rules-box{padding:6px 10px}
.rules-line{min-height:28px;padding:0 2px}
.rules-box .q-toggle{min-height:24px;height:24px;padding:0}
.rules-name{font-size:13px}
.rules-field{width:78px}
.rules-box .q-field__control{min-height:28px !important;height:28px !important}
.rules-box .q-field__native{font-size:14px !important}
.rules-card{font-size:.9rem;padding-bottom:2px}
.big-note .q-btn{color:#fff !important;font-weight:700;border:1px solid #fff}
.big-note{font-size:18px !important;font-weight:600;min-width:420px;max-width:90vw;padding:16px 20px !important}
.rules-sub{display:none}
.rules-master{padding:3px 12px;margin:0}.rules-master .big{font-size:17px}.rules-master .small{font-size:12px}
.rules-chip{padding:2px 8px;font-size:.68rem}.rules-chip b{font-size:.82rem}
.rules-sentence{display:none}
.rules-live{padding:3px 10px;font-size:12px;display:flex;flex-wrap:wrap;gap:0 18px;align-items:baseline}.rules-live .gates{margin-top:0}
.bse-box .rules-line{min-height:30px;padding:1px 2px}.rules-box.bse-box .q-field__control{min-height:28px !important;height:28px !important}
.rules-box .q-field{padding-bottom:0 !important}.rules-box .q-field__bottom{display:none}
.rules-presets{margin:-2px 0}
.rules-sub{font-size:12px;color:#64748b;margin:-2px 0 4px}
.rules-chip.auto-on{background:#b91c1c;color:#fff}.rules-chip.auto-off{background:#e2e8f0;color:#334155}
.rules-chip.plain{background:#475569;color:#fff}
.rules-master{display:flex;align-items:center;gap:16px;border-radius:10px;padding:10px 16px;margin:4px 0}
.rules-master.bse-on{background:#1d4ed8;color:#fff}.rules-master.bse-off{background:#dbeafe;color:#1e3a8a}
.rules-master.on{background:#047857;color:#fff}.rules-master.off{background:#e2e8f0;color:#1e293b}
.rules-master .big{font-size:22px;font-weight:800;letter-spacing:.5px}.rules-master .small{font-size:13px;opacity:.95}
.rules-warn{border-left:4px solid #b91c1c;background:#fef2f2;color:#7f1d1d;border-radius:6px;padding:7px 12px;font-size:14px}
.rules-box{background:#fff;border-radius:10px;box-shadow:0 1px 4px rgba(20,33,61,.08);padding:10px 12px;display:flex;flex-direction:column;gap:2px}
.rules-box .q-field__control{min-height:34px !important;height:34px !important;background:#fff}
.rules-box .q-field__native{padding:0 8px !important;font-size:15px !important;font-weight:700 !important;color:#0f172a !important;text-align:right}
.rules-box .q-field--outlined .q-field__control:before{border-color:#94a3b8}
.rules-field{width:96px;flex:none}
.rules-line{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:5px 2px;border-bottom:1px solid #eef2f7;min-height:40px}
.rules-line:last-child{border-bottom:0}
.rules-name{font-size:14px;color:#1e293b;line-height:1.2}
.rules-pair{display:block}
.rules-box{width:100%;box-sizing:border-box}
.rules-sentence{background:#eef2ff;border-left:4px solid #4338ca;color:#1e1b4b;border-radius:6px;padding:7px 12px;font-size:14px;line-height:1.45}
.rules-sentence small{color:#4b5563}
.rules-warns{background:#fffbeb;border-left:4px solid #d97706;color:#78350f;border-radius:6px;padding:6px 12px;font-size:13px}
.rules-live{background:#fff;border-radius:10px;box-shadow:0 1px 4px rgba(20,33,61,.08);padding:8px 12px;font-size:13px}
.rules-live .gates{margin-top:6px;color:#334155}
.rules-live .g-ok{color:#0f766e;font-weight:700}.rules-live .g-no{color:#b91c1c;font-weight:700}
.rules-sticky{position:fixed;left:50%;transform:translateX(-50%);bottom:0;width:min(900px,96vw);z-index:2000;background:#fff;
  border-top:3px solid #4338ca;box-shadow:0 -4px 14px rgba(20,33,61,.25);padding:8px 14px;max-height:45vh;overflow:auto;
  border-radius:10px 10px 0 0}
.rules-box .q-expansion-item__content{padding:0}
.rules-box .q-expansion-item .q-item{padding:0 !important}
.rules-presets{display:flex;gap:6px;align-items:center;flex-wrap:wrap;font-size:13px;color:#475569}
.rules-box .q-expansion-item__container>.q-item{min-height:30px;padding:0}
.rules-log td{padding:2px 10px;font-size:12px;border-bottom:1px solid #eef2f7}
.rules-review td,.rules-review th{border:1px solid #dde5f0;padding:3px 10px;font-size:13px}
.rules-review th{background:#f1f5f9;text-align:left}
"""


def request_headers():
    try:
        return dict(ui.context.client.request.headers)
    except Exception:
        return None


# The strike range table with near min / near maximum labels is not in this app any more (the median bubble replaced it).
HIDDEN_ROWS = {"near_min_points", "near_max_pct"}


# Automatic entry: settings that only the automatic trader (Rulebased_trading/auto.py) reads. Shown on this page only.
core.LABELS.setdefault("auto_entry", "Send the order by itself")
core.LABELS.setdefault("order_gap_on", "Wait between entries")
core.LABELS.setdefault("order_gap_minutes", "Wait (minutes)")
core.HELP.setdefault("order_gap_on", "Automatic trader only: after an entry, no new entry until the wait below has passed (both sides count; "
                                     "a restart does not forget it).")
core.HELP.setdefault("order_gap_minutes", "How many minutes to wait after an automatic entry before the next one (when the switch above is on).")
core.LABELS.setdefault("auto_gap_seconds", "Least seconds between orders")
core.LABELS.setdefault("add_step_points", "Next entry: synthetic future must move (pts)")
core.HELP.setdefault("auto_entry", "Only for the automatic trader (start_live_auto.cmd). On: it sends the real BUY order the moment every "
                                   "rule passes, with no key press. It still obeys Max orders, Stop at and market hours. Off: it sends nothing.")
core.HELP.setdefault("add_step_points", "Automatic trader, second and later entries of the same side. CE: the synthetic future (strike + CE - PE) must be above the "
                                        "last CE entry's value by at least this many points; PE: below the last PE entry's. 0 = any move in your favour. "
                                        "Every other rule must pass again too.")
core.HELP.setdefault("auto_gap_seconds", "Automatic trader only: the least wait between two orders (1 = as soon as the rules pass again; Max orders still caps the day).")
core.SHORT_LABELS.setdefault("order_gap_on", "Wait between entries")
core.SHORT_LABELS.setdefault("order_gap_minutes", "Wait (minutes)")
core.SHORT_LABELS.setdefault("add_step_points", "Min move before next entry (pts)")
core.LABELS.setdefault("use_oi", "OI must agree (seller view)")
core.LABELS.setdefault("oi_min_diff_lakh", "Least OI gap (lakh)")
core.HELP.setdefault("use_oi", "Option sellers' view of the cumulative OI of ATM +- 3 strikes (the OPEN INTEREST box on the Live tab). More PUT OI than "
                               "CALL OI = put writers dominate = support = only CE entries. More CALL OI than PUT OI = call writers dominate = "
                               "resistance = only PE entries. It does not choose the side; it must agree with it. Needs the NiceGUI app running "
                               "(the Streamlit dashboard does not share OI).")
core.HELP.setdefault("oi_min_diff_lakh", "OI rule only: the gap between PE OI and CE OI must be larger than this many lakh (0 = any gap).")
core.SHORT_LABELS.setdefault("use_oi", "OI must agree (seller view)")
core.SHORT_LABELS.setdefault("oi_min_diff_lakh", "Least OI gap (lakh)")
core.LABELS.setdefault("use_top20", "Top-20 contracts must agree")
core.LABELS.setdefault("use_strike_dir", "Follow strike direction")
core.LABELS.setdefault("use_sectors", "Sectors must agree")
core.LABELS.setdefault("sectors_min", "How many sectors")
core.LABELS.setdefault("use_ws_volume", "WebSocket volume must agree (last minute)")
core.LABELS.setdefault("use_top5_move", "Any top-5 stock moves more than 1%")
core.LABELS.setdefault("use_sf_open", "Synthetic future vs its day-open value")
core.SHORT_LABELS.setdefault("use_top20", "Top-20 CE/PE must agree")
core.SHORT_LABELS.setdefault("use_strike_dir", "Follow strike direction")
core.SHORT_LABELS.setdefault("use_sectors", "Sectors up / down")
core.SHORT_LABELS.setdefault("sectors_min", "Sectors needed")
core.SHORT_LABELS.setdefault("use_ws_volume", "WebSocket volume CE/PE")
core.SHORT_LABELS.setdefault("use_top5_move", "Any top-5 stock over 1%")
core.SHORT_LABELS.setdefault("use_sf_open", "SF vs day open")
core.HELP.setdefault("use_top20", "NSE Top-20 contracts volume (the TOP 20 CONTRACTS bars on the Live tab): a CE entry needs more CALL volume than "
                                  "PUT volume, a PE entry needs more PUT volume than CALL volume. Needs the NiceGUI app running.")
core.HELP.setdefault("use_sf_open", "The NIFTY synthetic future (ATM strike + CE - PE) against its own first value of the day (saved by the NiceGUI app from 09:15): a CE "
                                    "entry needs it ABOVE that value, a PE entry needs it BELOW. If the app is started late, the first value it saw is used. Needs the NiceGUI app running.")
core.HELP.setdefault("use_ws_volume", "The new WebSocket volume box on the Live tab: how many contracts the NIFTY options ATM +- 3 traded in the LAST MINUTE, CE side against PE side "
                                        "(the live chart). A CE entry needs more CALL contracts traded than PUT, a PE entry more PUT than CALL. Needs the NiceGUI app running and the WebSocket connected.")
core.HELP.setdefault("use_top5_move", "Looks at the five stocks in TOP 5 NOW (Chg%): a CE entry needs at least ONE of them above +1%, a PE entry needs at least ONE "
                                      "below -1%. The others do not matter. Separate from 'Top stocks agree' (all must move the same way). Needs the NiceGUI app running.")
core.HELP.setdefault("use_sectors", "Counts the sectors in the stock table (the coloured heading rows, each one a weight-averaged Chg%). A CE entry needs at least "
                                    "'How many sectors' of them UP, a PE entry at least that many DOWN. No sector is singled out. Needs the NiceGUI app running.")
core.HELP.setdefault("sectors_min", "How many sectors must be up (CE) or down (PE). There are about 15 sectors, so 8 means a simple majority.")
core.HELP.setdefault("use_strike_dir", "After the strike steps DOWN (25900 to 25850) there is no CE entry until it steps up again. After a step UP there is no PE entry "
                                       "until it steps down. Before the first step of the day both sides are allowed. Needs the NiceGUI app running.")
core.LABELS.setdefault("use_bse", "BSE Sensex rules on / off")
core.SHORT_LABELS.setdefault("use_bse", "BSE Sensex rules")
core.HELP.setdefault("use_bse", "Master switch of the BSE Sensex rules, kept apart from the NIFTY checks above. The BSE rules are in the blue box on this page and their live check is on the BSE Sensex tab. While this is ON, kite/bse/auto.py sends real Kite orders.")
core.LABELS.setdefault("sl_enabled", "Place a stop-loss for every buy")
core.LABELS.setdefault("sl_points", "Stop trigger: points below entry")
core.LABELS.setdefault("sl_gap", "Limit price: points below trigger")
core.SHORT_LABELS.setdefault("sl_enabled", "Stop-loss on")
core.SHORT_LABELS.setdefault("sl_points", "Trigger: pts below entry")
core.SHORT_LABELS.setdefault("sl_gap", "Limit: pts below trigger")
core.HELP.setdefault("sl_enabled", "Needs the stop-loss window running (start_stoploss.cmd, can run all day). For every long option position it places a "
                                   "SELL stop-loss LIMIT order right after the buy fills, and checks every few tenths of a second that no open position "
                                   "is without one. Off: it places nothing. Close All cancels these stops before it sells.")
core.HELP.setdefault("sl_points", "Trigger = the entry (fill) price minus this many points. Example: bought at 260, 20 points: the stop triggers at 240.")
core.HELP.setdefault("sl_gap", "The stop order is a LIMIT order: its price = trigger minus this. Example: trigger 240, 2 points: limit price 238. "
                               "A bigger gap fills more surely in a fast fall; 0 = limit at the trigger.")
core.LABELS.setdefault("start_at", "No orders before (HH:MM)")
core.SHORT_LABELS.setdefault("start_at", "Start at (HH:MM)")
core.HELP.setdefault("start_at", "Safety: no real order starts before this time, whatever the rules say (checked on every order, also when market hours "
                                 "only is off). 00:00 = no start limit of its own. Stop at works the other way: no new orders from that time.")

# One flat list of cards, in the order a trader needs them. The page flows them into as many columns as fit (no empty gaps).
CARDS = {"auto": ("🤖 Automatic entry", ["auto_entry", "order_gap_on", "order_gap_minutes", "auto_gap_seconds", "add_step_points"],
                  "Sends real BUY orders by itself when every rule passes")}
for _column in core.LAYOUT:
    for _title, _rows in _column:
        for _key, _word in (("safety", "Safety"), ("checks", "Entry checks"), ("entry", "Entry and strike"),
                            ("order", "Order"), ("signal", "BUY signal")):
            if _word in _title:
                CARDS[_key] = (_title, _rows, "")
_checks = list(CARDS["checks"][1])
_checks.insert(_checks.index("breadth_up_min") + 1 if "breadth_up_min" in _checks else len(_checks), "use_oi")
_checks.insert(_checks.index("use_oi") + 1, "oi_min_diff_lakh")
_checks.insert(_checks.index("oi_min_diff_lakh") + 1, "use_top20")
_checks.insert(_checks.index("use_top20") + 1, "use_sf_open")
_checks.insert(_checks.index("use_sf_open") + 1, "use_sectors")
_checks.insert(_checks.index("use_sectors") + 1, "sectors_min")
_checks.insert(_checks.index("sectors_min") + 1, "use_ws_volume")
_checks.insert(_checks.index("use_ws_volume") + 1, "use_top5_move")
_checks.insert(_checks.index("use_top5_move") + 1, "use_strike_dir")
CARDS["checks"] = (CARDS["checks"][0], _checks, "Every enabled check must pass for an entry")
CARDS["signal"] = (*CARDS["signal"][:2], "Drives the BUY / NO BUY badges on the Live tab only, not the orders")
_safety = [row for item in CARDS["safety"][1] for row in (item if isinstance(item, tuple) else (item,))]
_safety.insert(_safety.index("last_entry"), "start_at")
CARDS["safety"] = (CARDS["safety"][0], _safety, "Limits that apply to every real order")
CARDS["stoploss"] = ("🛑 Stop loss", ["sl_enabled", "sl_points", "sl_gap"],
                     "Entry 260 with 20 / 2 gives trigger 240 and limit price 238")
# The cards, grouped the way a trader thinks: when to buy, what to buy, and the limits and protection around it.
# The BUY signal card (Live-tab badges only, not orders) is no longer shown here; its saved values stay in the rules file.
SECTIONS = [("1 · When to buy", ["checks"]),
            ("2 · What to buy", ["entry", "order"]),
            ("3 · Limits", ["safety", "auto"]),
            ("4 · Protection", ["stoploss"])]
ORDER = [key for _, keys in SECTIONS for key in keys]


def summary_chips(values):
    """The status strip of the SAVED rules (this app's own version: automatic entry first, no red chip for a setting the
    automatic trader does not use)."""
    sides = " + ".join(n for n, key in (("CE", "allow_ce"), ("PE", "allow_pe")) if values[key]) or "None"
    strike = ("ATM" if not values["use_itm"] else
              f"{values['itm_points']} pts ITM" if values["itm_points"] else f"{values['itm_steps']} ITM")
    chips = [("Automatic entry", "ON" if values["auto_entry"] else "OFF", "auto-on" if values["auto_entry"] else "auto-off"),
             ("Entries", sides, ""), ("Strike", strike, ""),
             ("Quantity per order", f"{values['lots']} × {values['lot_size']} = {values['lots'] * values['lot_size']}", ""),
             ("Product", "Intraday" if values["intraday"] else "Delivery (NRML)", ""),
             ("Max orders", values["max_orders"], ""),
             ("Most per day", f"{values['max_orders'] * values['lots'] * values['lot_size']} qty", ""),
             ("Next entry needs", f"{values['add_step_points']}+ pts move", ""),
             ("Market-hours limit", "ON" if values["market_hours_only"] else "OFF", "on" if values["market_hours_only"] else "off"),
             ("Start at", values["start_at"], ""),
             ("Stop at", values["last_entry"], ""),
             ("Y-key confirm (plain trader)", "ON" if values["confirm_order"] else "OFF", "plain")]
    return '<div class="rules-strip">' + "".join(
        f'<div class="rules-chip {kind}">{title}<b>{value}</b></div>' for title, value, kind in chips) + "</div>"

def rules_table(values, saved=None):
    """Quick summary of the rules in force, as a table: what each ENABLED entry rule needs for a CE and for a PE entry, then
    the order and limit settings. Rules switched off are listed in one line. A row marked * differs from what is saved."""
    saved = saved or values
    star = lambda *keys: ' <b style="color:#b45309" title="not saved yet">*</b>' if any(values.get(k) != saved.get(k) for k in keys) else ""
    v = values
    rows = []
    if v["use_top_stocks"]:
        n = v["top_stocks"]
        rows.append((f"Top {n} stocks agree" + star("use_top_stocks", "top_stocks"), f"all {n} up", f"all {n} down"))
    if v["use_impact"]:
        rows.append(("Top-5 impact" + star("use_impact"), "above 0", "below 0"))
    if v["use_breadth"]:
        m = v["breadth_up_min"]
        rows.append(("Market breadth (stocks up)" + star("use_breadth", "breadth_up_min"), f"more than {m}", f"{m} or fewer"))
    if v["use_oi"]:
        gap = f" by {v['oi_min_diff_lakh']} L+" if v["oi_min_diff_lakh"] else ""
        rows.append(("OI (sellers)" + star("use_oi", "oi_min_diff_lakh"), f"PE OI above CE OI{gap}", f"CE OI above PE OI{gap}"))
    if v["use_top20"]:
        rows.append(("Top-20 contracts volume" + star("use_top20"), "CE above PE", "PE above CE"))
    if v["use_sf_open"]:
        rows.append(("Synthetic future vs its day open" + star("use_sf_open"), "above", "below"))
    if v["use_sectors"]:
        rows.append((f"Sectors must agree ({v['sectors_min']})" + star("use_sectors"), f"{v['sectors_min']}+ sectors up", f"{v['sectors_min']}+ sectors down"))
    if v["use_ws_volume"]:
        rows.append(("WebSocket volume (last minute)" + star("use_ws_volume"), "CE traded above PE", "PE traded above CE"))
    if v["use_top5_move"]:
        rows.append(("Any top-5 stock moves over 1%" + star("use_top5_move"), "one above +1%", "one below -1%"))
    if v["use_strike_dir"]:
        rows.append(("Follow strike direction" + star("use_strike_dir"), "not after a step down", "not after a step up"))
    if v["use_median"]:
        rows.append(("Intrinsic vs median" + star("use_median"), "above median", "not used"))
    on = lambda key: (' style="color:#16a34a;font-weight:700"' if v[key] else ' style="color:#94a3b8"')
    rows.insert(0, ("Entries switched on" + star("allow_ce", "allow_pe"), f'<span{on("allow_ce")}>{"ON" if v["allow_ce"] else "OFF"}</span>',
                    f'<span{on("allow_pe")}>{"ON" if v["allow_pe"] else "OFF"}</span>'))
    cell = 'style="padding:1px 28px 1px 0;text-align:left;font-size:13px;white-space:nowrap"'
    body = "".join(f"<tr><td {cell}>{a}</td><td {cell}>{b}</td><td {cell}>{c}</td></tr>" for a, b, c in rows)
    off = [label for key, label in (("use_top_stocks", "Top stocks"), ("use_impact", "Impact"), ("use_breadth", "Breadth"),
                                   ("use_oi", "OI"), ("use_top20", "Top-20"), ("use_sf_open", "Synthetic future"), ("use_sectors", "Sectors"), ("use_ws_volume", "WebSocket volume"), ("use_top5_move", "Top-5 mover"), ("use_strike_dir", "Strike direction"),
                                   ("use_median", "Median")) if not v[key]]
    strike = ("ATM" if not v["use_itm"] else f"{v['itm_points']} pts ITM" if v["itm_points"] else f"{v['itm_steps']} ITM")
    facts = [("Automatic entry", "ON" if v["auto_entry"] else "OFF", "auto_entry"), ("Strike", strike, "use_itm itm_points itm_steps"),
             ("Qty / order", f"{v['lots']} x {v['lot_size']} = {v['lots'] * v['lot_size']}", "lots lot_size"),
             ("Max orders", v["max_orders"], "max_orders"), ("Window", f"{v['start_at']} - {v['last_entry']}" if v["market_hours_only"] else "no time limit",
                                                            "start_at last_entry market_hours_only"),
             ("Next entry needs", f"{v['add_step_points']}+ pts", "add_step_points"),
             ("Wait between entries", f"{v['order_gap_minutes']} min" if v["order_gap_on"] else "OFF", "order_gap_on order_gap_minutes"),
             ("Stop-loss", f"{v['sl_points']} / {v['sl_gap']} pts" if v["sl_enabled"] else "OFF", "sl_enabled sl_points sl_gap")]
    chips = "".join(f'<span style="display:inline-block;margin:2px 18px 2px 0;font-size:13px;color:#475569">{k} <b>{val}</b>{star(*keys.split())}</span>'
                    for k, val, keys in facts)
    head = 'style="padding:1px 28px 1px 0;text-align:left;font-size:12px;color:#64748b;font-weight:600"'
    return (
            f'<table style="border-collapse:collapse"><tr><th {head}>Entry rule (enabled)</th><th {head.replace("#64748b", "#16a34a")}>CE needs</th>'
            f'<th {head.replace("#64748b", "#dc2626")}>PE needs</th></tr>{body}</table>'
            f'<div style="margin-top:4px">{chips}</div>'
            + (f'<div style="font-size:12px;color:#94a3b8;margin-top:2px">Switched off: {", ".join(off)}</div>' if off else ""))


def master_html(on):
    """The big bar that says whether the whole system may place orders."""
    if on:
        return ('<div class="rules-master on"><span class="big">TRADING ON · NIFTY</span><span class="small">Real BUY orders are sent by itself '
                'when every NIFTY rule passes.</span></div>')
    return ('<div class="rules-master off"><span class="big">TRADING OFF · NIFTY</span><span class="small">Nothing is sent by itself; '
            'the Nifty tab only watches.</span></div>')


def announce(text, kind="positive"):
    """A big message at the top of the page: green = saved, red = NOT saved / failed, orange = needs your attention.
    Green ones go away by themselves; red and orange stay until you press OK."""
    ui.notify(text, type=kind, position="top", multi_line=True, close_button="OK", classes="big-note",
              timeout=5000 if kind == "positive" else 0)


def confirm(title, text, on_yes, on_no):
    """Yes / No dialog. Closing it any other way counts as No."""
    decided = {"yes": False}
    with ui.dialog() as dialog, ui.card():
        ui.label(title).classes("text-lg font-bold")
        ui.label(text)
        with ui.row():
            ui.button("No", on_click=dialog.close).props("flat")
            ui.button("Yes", on_click=lambda: (decided.update(yes=True), dialog.close(), on_yes())).props("color=primary")
    dialog.on("hide", lambda: None if decided["yes"] else on_no())
    dialog.open()


def bse_master_html(on):
    """The blue bar at the bottom: the switch of the separate BSE Sensex rules."""
    if on:
        return ('<div class="rules-master bse-on"><span class="big">TRADING ON · BSE</span><span class="small">Real Kite orders are sent by '
                'kite/bse/auto.py while this is ON. Rules: blue box below.</span></div>')
    return ('<div class="rules-master bse-off"><span class="big">TRADING OFF · BSE</span><span class="small">Nothing is sent from BSE. '
            'Rules: blue box below.</span></div>')


PRESETS = {"Safe test (1 lot, 1 order)": {"lots": 1, "max_orders": 1}}
COLLAPSED = {"signal"}   # only the display-only card starts closed; everything that decides an order is in view


def plain_summary(values):
    """One sentence that says what the traders will do with these values, including the most they can buy in a day."""
    if not (values["allow_ce"] or values["allow_pe"]):
        return "No orders: both CE and PE entries are switched off."
    sides = " / ".join(n for n, key in (("CE", "allow_ce"), ("PE", "allow_pe")) if values[key])
    strike = ("ATM" if not values["use_itm"] else
              f"{values['itm_points']} pts ITM" if values["itm_points"] else f"{values['itm_steps']} strike(s) ITM")
    per_order = values["lots"] * values["lot_size"]
    window = f"{values['start_at']} to {values['last_entry']}" if values["market_hours_only"] else \
        f"any time from {values['start_at']} (market-hours limit OFF)"
    who = "The automatic trader BUYS" if values["auto_entry"] else "Nothing is sent by itself; the key-press traders BUY"
    again = (f"; the next entry of a side needs a {values['add_step_points']} pt move" if values["auto_entry"] else "")
    return (f"{who} {sides} {strike}, {values['lots']} lot{'s' if values['lots'] != 1 else ''} = {per_order} qty per order, "
            f"up to {values['max_orders']} order{'s' if values['max_orders'] != 1 else ''} "
            f"(<b>at most {per_order * values['max_orders']} qty a day</b>), {window}{again}.")


def warnings(values):
    """Things that are probably a mistake, from the values on screen (saved or not)."""
    out = []
    if not (values["allow_ce"] or values["allow_pe"]):
        out.append("Both CE and PE entries are off: no order will ever be sent.")
    if values["start_at"] >= values["last_entry"] and values["market_hours_only"]:
        out.append(f"Start at ({values['start_at']}) is not before Stop at ({values['last_entry']}): no order can be sent.")
    if values["auto_entry"] and not values["market_hours_only"]:
        out.append("Automatic entry is ON and the market-hours limit is OFF: real orders can be sent at any time of day "
                   "(only Start at limits them).")
    if not (values["use_top_stocks"] or values["use_impact"] or values["use_breadth"]):
        out.append("All market checks (top stocks, impact, breadth) are OFF: nothing decides the direction.")
    if values["auto_entry"] and values["add_step_points"] == 0 and values["max_orders"] > 1:
        out.append("Automatic entry with no minimum move: the next order of a side can follow after any small favourable move.")
    if values["auto_entry"] and values["confirm_order"]:
        out.append("Y-key confirm is ON, but the automatic trader never asks for a key.")
    return out


def live_status_html(decision, values, now, used):
    """'Right now': what each rule says this second and the gates the traders apply (time window, orders used)."""
    if not decision:
        verdict = '<span class="flat">waiting for data...</span>'
    else:
        verdict = live_tab.decision_html(decision)
    allowed, why = trader.entry_allowed_now(now, values["last_entry"], values["market_hours_only"], values["start_at"])
    gates = [("Time window", allowed, f"{values['start_at']} to {values['last_entry']}" if allowed else why),
             ("Orders today", used < values["max_orders"], f"{used} of {values['max_orders']} used"),
             ("Automatic entry", bool(values["auto_entry"]), "ON" if values["auto_entry"] else "OFF (nothing is sent by itself)")]
    gate_html = " · ".join(f'<span class="{"g-ok" if ok else "g-no"}">{"✔" if ok else "✘"} {name}</span> ({detail})'
                           for name, ok, detail in gates)
    return f'<b>Right now</b> (saved rules)<div>{verdict}</div><div class="gates">Gates: {gate_html}</div>'


def changes_html(rows):
    if not rows:
        return '<div class="rules-sub">No rule changes saved from this page yet.</div>'
    body = "".join(f"<tr><td>{r['time']}</td><td>{core.LABELS.get(r['rule'], r['rule'])}</td><td>{r['old']}</td>"
                   f"<td><b>{r['new']}</b></td></tr>" for r in rows)
    return f'<table class="rules-log" style="border-collapse:collapse"><tr><th>When (IST)</th><th>Rule</th><th>Was</th><th>Now</th></tr>{body}</table>'


def build_rules(engine=None):
    ui.add_css(CSS)
    holder = ui.column().classes("w-full gap-2")
    state = {"text": None, "open": set()}

    def rebuild(message=None):
        holder.clear()
        with holder:
            draw(message)

    def draw(message):
        try:
            text = Path(config.RULES_PATH).read_text(encoding="utf-8")
            current = asdict(config.parse(text))
        except (OSError, ValueError) as error:
            ui.label(f"Cannot read the rules file: {error}").classes("text-red-600")
            return
        state["text"] = text
        if message:
            ui.label(message).classes("text-green-700 font-bold")
        headers = request_headers()
        allowed, reason = core.editing_allowed(headers) if headers is not None else (False, "could not tell where this page was opened from")
        new = dict(current)
        with ui.row().classes("w-full justify-end").style("margin:-4px 0 -6px"):
            ui.button("BSE rules ↓", on_click=lambda: ui.run_javascript(
                "document.getElementById('bse-rules').scrollIntoView({behavior:'smooth'})")).props("flat dense no-caps size=sm color=blue")
        master_row = ui.row().classes("items-center gap-4 w-full no-wrap")
        with master_row:
            ui.html(master_html(current["auto_entry"])).classes("grow")
        if allowed:
            def switch_trading(event):
                if bool(event.value) == bool(current["auto_entry"]) or master["busy"]:
                    return

                def revert():
                    master["busy"] = True
                    master_switch.set_value(bool(current["auto_entry"]))
                    master["busy"] = False

                pending = {n: pair for n, pair in core.changed_values(current, new).items() if n != "auto_entry"}
                if pending:
                    announce("Save or undo your other unsaved changes first, then switch trading.", "warning")
                    revert()
                    return

                def commit():
                    change = {"auto_entry": (current["auto_entry"], bool(event.value))}
                    try:
                        core.save({"auto_entry": bool(event.value)}, state["text"])
                    except (ValueError, OSError) as error:
                        announce(f"NOT CHANGED: {error}", "negative")
                        revert()
                        return
                    rules_log.log(change)
                    announce(f"NIFTY trading switched {'ON' if event.value else 'OFF'}.")
                    rebuild(f"Trading switched {'ON' if event.value else 'OFF'} at {datetime.now(trader.core.INDIA_TIME):%H:%M:%S} IST.")

                if not event.value:
                    commit()
                    return
                confirm("Switch NIFTY trading ON?",
                        "The automatic NIFTY trader will send REAL BUY orders by itself whenever every rule passes "
                        "(inside the time window, up to the max orders).", commit, revert)

            master = {"busy": False}
            with master_row:
                with ui.column().classes("items-center gap-0"):
                    master_switch = ui.switch(value=bool(current["auto_entry"]), on_change=switch_trading).props("size=lg color=green dense")
                    ui.label("saved at once").classes("text-xs text-slate-500").tooltip("Saved changes apply at once. Stop the live trader before changing other rules.")
        else:
            ui.label(f"View only: {reason}.").classes("text-sm text-slate-600")
        ui.html(summary_chips(current))
        help_texts = {**core.HELP, **core.descriptions(text)}
        widgets = {}
        refs = {}
        bulk = {"on": False}
        sentence = ui.html("").classes("rules-sentence w-full")
        warns = ui.html("").classes("w-full")
        if engine is not None:
            live = ui.html("").classes("rules-live w-full")
            cache = {"t": float("-inf"), "used": 0, "html": None}

            def update_live():
                moment = datetime.now(trader.core.INDIA_TIME)
                if time.monotonic() - cache["t"] > 5:
                    cache["t"] = time.monotonic()
                    try:
                        cache["used"] = hotkey.attempts_today(moment.date().isoformat())
                    except OSError:
                        pass
                html = live_status_html(engine.snapshot().get("decision"), current, moment, cache["used"])
                if html != cache["html"]:
                    cache["html"] = html
                    live.set_content(html)

            update_live()
            ui.timer(1.0, update_live)

        def refresh_state():
            for name, widget in widgets.items():
                widget.set_enabled(allowed and not core.unused(name, new))
            changes = core.changed_values(current, new)
            if "table" in refs:
                refs["table"].set_content(rules_table(new, current))
            changed = "<br><small>This is what the values on screen would do once saved.</small>" if changes else ""
            sentence.set_content(plain_summary(new) + changed)
            found = warnings(new)
            warns.set_content('<div class="rules-warns"><b>Check:</b><ul style="margin:2px 0 0 18px">'
                              + "".join(f"<li>{w}</li>" for w in found) + "</ul></div>" if found else "")
            box = refs["review"]
            box.clear()
            box.classes(add="rules-sticky" if (changes and allowed) else "", remove="" if (changes and allowed) else "rules-sticky")
            with box:
                review(changes)

        def make(name):
            label = core.SHORT_LABELS.get(name, core.LABELS[name])
            value = current[name]

            def changed(event, name=name, number=isinstance(value, int) and not isinstance(value, bool)):
                new[name] = int(event.value) if number and event.value is not None else \
                    (event.value.strip() if isinstance(event.value, str) else event.value)
                if isinstance(value, bool) and not bulk["on"]:   # a switch asks at once; a number or text asks when you leave the box
                    ask_changes(core.changed_values(current, new))

            def finished(event=None, name=name):
                if not bulk["on"]:
                    ask_changes({n: pair for n, pair in core.changed_values(current, new).items() if n == name})

            with ui.element("div").classes("rules-line") as line:
                ui.label(label).classes("rules-name")
                if isinstance(value, bool):
                    widget = ui.switch(value=value, on_change=changed).props("dense")
                elif isinstance(value, int):
                    widget = ui.number(value=value, min=config._INTS[name],
                                       max=(max(core.MAXIMUMS[name], value) if name in core.MAXIMUMS else None),
                                       step=1, precision=0, format="%d", on_change=changed).props("outlined dense").classes("rules-field")
                    for ev in ("blur", "keydown.enter"):
                        widget.on(ev, finished)
                else:
                    widget = ui.input(value=value, on_change=changed).props("outlined dense").classes("rules-field")
                    for ev in ("blur", "keydown.enter"):
                        widget.on(ev, finished)
            if help_texts.get(name):
                line.tooltip(help_texts[name]).style("max-width:420px")
            widgets[name] = widget

        def review(changes):
            """No review bar: every change asks Yes / No on its own (ask_changes)."""
            return

        nifty_asking = {"on": False}

        def ask_changes(changes):
            """Yes / No for the change(s) just made. Yes saves them at once, No puts the screen back."""
            if not changes or nifty_asking["on"] or not allowed:
                return
            nifty_asking["on"] = True
            lines = "; ".join(f"{core.LABELS[n]}: {core.show(o)} → {core.show(v)}" for n, (o, v) in changes.items())

            def yes():
                nifty_asking["on"] = False
                save(changes)

            def no():
                nifty_asking["on"] = False
                rebuild()

            confirm("Change this NIFTY rule?" if len(changes) == 1 else f"Change these {len(changes)} NIFTY rules?",
                    lines + ". It applies to live trading at once.", yes, no)

        def save(changes):
            try:
                core.save({name: pair[1] for name, pair in changes.items()}, state["text"])
            except (ValueError, OSError) as error:
                announce(f"NOT SAVED: {error}", "negative")
                rebuild()
            else:
                rules_log.log(changes)
                announce("NIFTY rule saved: " + "; ".join(f"{core.LABELS[n]}: {core.show(o)} → {core.show(v)}" for n, (o, v) in changes.items()))
                rebuild(f"Saved {len(changes)} change(s) at {datetime.now(trader.core.INDIA_TIME):%H:%M:%S} IST.")

        sections_row = ui.element("div").classes("rules-sections")
        for section, keys in SECTIONS:
            with sections_row, ui.element("div").classes("rules-col"):
                ui.html(f'<div class="rules-section">{section}</div>')
                with ui.element("div").classes("rules-stack"):
                    for key in keys:
                        title, rows, subtitle = CARDS[key]
                        if rows and set(rows) <= HIDDEN_ROWS:   # settings this page no longer uses (the Streamlit page still shows them)
                            continue

                        def card_rows(rows=rows):
                            for row in rows:
                                if row == "auto_entry":   # the big Trading switch at the top does this
                                    continue
                                if isinstance(row, tuple):
                                    with ui.element("div").classes("rules-pair"):
                                        for name in row:
                                            make(name)
                                else:
                                    make(row)

                        with ui.element("div").classes("rules-box"):
                            if key in COLLAPSED:
                                def remember(event, key=key):
                                    (state["open"].add if event.value else state["open"].discard)(key)

                                with ui.expansion(title.split(" ", 1)[-1], icon=None, value=key in state["open"],
                                                  on_value_change=remember).props("dense header-class=rules-card").classes("w-full"):
                                    if subtitle:
                                        ui.html(f'<div class="rules-sub">{subtitle}</div>')
                                    card_rows()
                            else:
                                ui.html(f'<div class="rules-card">{title}</div>')
                                if subtitle:
                                    ui.html(f'<div class="rules-sub">{subtitle}</div>')
                                card_rows()
        if allowed:
            with ui.element("div").classes("rules-presets"):
                ui.label("Quick fill (you confirm with Yes / No):")
                for label, values in PRESETS.items():
                    def apply(values=values):
                        bulk["on"] = True
                        try:
                            for name, value in values.items():
                                if name in widgets:
                                    widgets[name].set_value(value)
                        finally:
                            bulk["on"] = False
                        ask_changes(core.changed_values(current, new))
                    ui.button(label, on_click=apply).props("dense no-caps outline")
        with ui.column().classes("w-full rules-box gap-0").style("padding:8px 12px"):
            ui.label("Rules in force right now").style("font-weight:700;color:#14213d")
            refs["table"] = ui.html(rules_table(new, current))
        refs["review"] = ui.column().classes("w-full gap-1")
        bse_row = ui.row().classes("items-center gap-4 w-full no-wrap").props("id=bse-rules")
        with bse_row:
            ui.html(bse_master_html(current["use_bse"])).classes("grow")
        if allowed:
            def switch_bse(event):
                if bool(event.value) == bool(current["use_bse"]) or bse["busy"]:
                    return

                def revert():
                    bse["busy"] = True
                    bse_switch.set_value(bool(current["use_bse"]))
                    bse["busy"] = False

                if {n: pair for n, pair in core.changed_values(current, new).items() if n != "use_bse"}:
                    announce("Save or undo your other unsaved changes first, then switch BSE.", "warning")
                    revert()
                    return
                def commit():
                    try:
                        core.save({"use_bse": bool(event.value)}, state["text"])
                    except (ValueError, OSError) as error:
                        announce(f"NOT CHANGED: {error}", "negative")
                        revert()
                        return
                    announce(f"BSE trading switched {'ON' if event.value else 'OFF'}.")
                    rules_log.log({"use_bse": (current["use_bse"], bool(event.value))})
                    rebuild(f"BSE trading switched {'ON' if event.value else 'OFF'} at {datetime.now(trader.core.INDIA_TIME):%H:%M:%S} IST.")

                confirm(f"Switch BSE trading {'ON' if event.value else 'OFF'}?",
                        "The BSE Sensex rules will be switched on (kite/bse/auto.py then sends real Kite orders)." if event.value else "The BSE Sensex rules will stop being used.",
                        commit, revert)

            bse = {"busy": False}
            with bse_row:
                with ui.column().classes("items-center gap-0"):
                    bse_switch = ui.switch(value=bool(current["use_bse"]), on_change=switch_bse).props("size=lg color=blue dense")
                    ui.label("saved at once").classes("text-xs text-slate-500")
        bse_cfg = bse_rules.load()
        with ui.column().classes("w-full rules-box bse-box gap-0").style("padding:8px 12px;border-left:4px solid #1d4ed8"):
            ui.label("🏛️ BSE Sensex rules · every change asks Yes / No").style("font-weight:700;color:#1e3a8a")
            bse_view = ui.html(bse_rules.table_html(bse_cfg))

            asking = {"on": False}
            controls = {}

            def bse_changed(key, cast, text):
                def handler(event=None):
                    widget = controls[key]
                    if asking["on"] or widget.value is None or not allowed:
                        return
                    value = cast(widget.value)
                    old = bse_cfg[key]
                    if value == old:
                        return
                    if key in ("start_at", "end_at") and not bse_rules.valid_time(value):
                        announce("NOT SAVED: time must look like 09:20", "negative")
                        widget.set_value(old)
                        return
                    asking["on"] = True

                    def put_back():
                        widget.set_value(old)
                        asking["on"] = False

                    def commit():
                        try:
                            bse_cfg[key] = value
                            bse_rules.save(bse_cfg)
                            bse_cfg.update(bse_rules.load())
                        except (OSError, ValueError) as error:
                            bse_cfg[key] = old
                            asking["on"] = False
                            widget.set_value(old)
                            announce(f"NOT SAVED: {error}", "negative")
                            return
                        bse_view.set_content(bse_rules.table_html(bse_cfg))
                        rules_log.log({"bse_" + key: (old, value)})
                        asking["on"] = False
                        announce(f"BSE rule saved: {text}: {shown(old)} → {shown(bse_cfg[key])}")

                    shown = (lambda v: ("ON" if v else "OFF") if isinstance(v, bool) else v)
                    confirm("Change this BSE rule?", f"{text}: {shown(old)} → {shown(value)}." + (f" That is {value * bse_rules.LOT_SIZE} quantity per order." if key == "lots" else "")
                    + " The BSE trader uses it at once.",
                            commit, put_back)
                return handler

            with ui.element("div").classes("rules-sections").style("margin-top:6px"):
                with ui.element("div").classes("rules-col"):
                    ui.html('<div class="rules-card" style="color:#1e3a8a">Entry rules</div>')
                    for on, text, number in (
                            ("use_top_green", "Top stocks all green / all red", ("top_n", int, 1, 5, 1)),
                            ("use_top_move", "Each moved more than %", ("top_move_pct", float, 0, 20, 0.05)),
                            ("use_top_sectors", "Sectors of those top stocks positive / negative", None),
                            ("use_sensex_move", "Sensex move (est.) positive / negative", None),
                            ("use_breadth", "Breadth: stocks up (of 30)", ("breadth_up_min", int, 0, 30, 1)),
                            ("use_spot_open", "Sensex spot above today's open = CE, else PE", None),
                            ("use_open_gap", "Sensex points from the open (+ CE, - PE)", ("open_gap_points", int, 0, 2000, 5)),
                            ("use_candle", "Smaller timeframe: spot above last candle close (min) = CE, else PE", ("candle_minutes", int, 1, 60, 1)),
                            ("use_candle_high", "Higher timeframe: same, bigger direction (min)", ("candle_high_minutes", int, 1, 120, 1))):
                        with ui.element("div").classes("rules-line"):
                            ui.label(text).classes("rules-name")
                            with ui.row().classes("items-center gap-2 no-wrap"):
                                if number:
                                    key, cast, low, high, step = number
                                    controls[key] = ui.number(value=bse_cfg[key], min=low, max=high, step=step
                                                              ).props("outlined dense").classes("rules-field")
                                    for ev in ("blur", "keydown.enter"):
                                        controls[key].on(ev, bse_changed(key, cast, text))
                                controls[on] = ui.switch(value=bse_cfg[on]).props("dense color=blue")
                                controls[on].on_value_change(bse_changed(on, bool, text))
                with ui.element("div").classes("rules-col"):
                    ui.html('<div class="rules-card" style="color:#1e3a8a">Orders (Zerodha Kite)</div>')

                    def order_lines(items):
                        for key, text, kind in items:
                            with ui.element("div").classes("rules-line"):
                                ui.label(text).classes("rules-name")
                                if kind == "switch":
                                    controls[key] = ui.switch(value=bse_cfg[key]).props("dense color=blue")
                                    controls[key].on_value_change(bse_changed(key, bool, text))
                                    continue
                                if kind == "int":
                                    controls[key] = ui.number(value=bse_cfg[key], min=0, step=100 if key == "itm_points" else 1
                                                              ).props("outlined dense").classes("rules-field")
                                    cast = int
                                else:
                                    controls[key] = ui.input(value=bse_cfg[key]).props("outlined dense").classes("rules-field")
                                    cast = str
                                for ev in ("blur", "keydown.enter"):
                                    controls[key].on(ev, bse_changed(key, cast, text))

                    order_lines((
                        ("itm_points", "Strike: points ITM (x100)", "int"),
                        ("lots", f"Lots (1 lot = {bse_rules.LOT_SIZE} qty)", "int"),
                        ("max_orders", "Max orders a day", "int"),
                        ("start_at", "Start at", "text"),
                        ("end_at", "Stop at", "text"),
                        ("wait_minutes", "Wait between entries (min)", "int"),
                        ("intraday", "Intraday (MIS), off = NRML", "switch")))
                with ui.element("div").classes("rules-col"):
                    ui.html('<div class="rules-card" style="color:#b91c1c">Stop loss and profit (option points)</div>')
                    order_lines((
                        ("sl_enabled", "Stop loss ON", "switch"),
                        ("sl_points", "Stop points: below entry", "int"),
                        ("sl_target", "Profit target: points above entry (0 = none)", "int"),
                        ("sl_trail", "Trailing stop ON (follows the high)", "switch")))
        ui.element("div").style("height:70px")   # room under the fixed save bar
        refresh_state()

    rebuild()

    def watch():
        """Another program (or the trader's owner) changed the file: show the new values unless edits are pending."""
        try:
            text = Path(config.RULES_PATH).read_text(encoding="utf-8")
        except OSError:
            return
        if state["text"] is not None and text != state["text"]:
            rebuild()
    ui.timer(3.0, watch)
