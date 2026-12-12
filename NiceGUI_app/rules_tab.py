"""The Trading Rules tab: the same cards, switches and numbers as the Streamlit tab, the same review -> confirm -> save
flow and the same file handling (it uses Rulebased_trading/rules_tab.py for everything that is not drawing:
descriptions, validation, backup, atomic save, the edit lock). Saved changes apply at once, as there."""
import re
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from nicegui import ui

from Rulebased_trading import config
from Rulebased_trading import rules_tab as core

CSS = "".join(rule + "}" for rule in core.STYLE.replace("<style>", "").replace("</style>", "").split("}")
              if re.match(r"\s*\.rules-", rule)) + """
.rules-masonry{column-width:330px;column-gap:10px;width:100%}
.rules-masonry .rules-box{break-inside:avoid;margin-bottom:10px}
.rules-sub{font-size:12px;color:#64748b;margin:-2px 0 4px}
.rules-chip.auto-on{background:#b91c1c;color:#fff}.rules-chip.auto-off{background:#e2e8f0;color:#334155}
.rules-chip.plain{background:#475569;color:#fff}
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
core.LABELS.setdefault("auto_gap_seconds", "Least seconds between orders")
core.LABELS.setdefault("add_step_points", "Next entry: synthetic future must move (pts)")
core.HELP.setdefault("auto_entry", "Only for the automatic trader (start_live_auto.cmd). On: it sends the real BUY order the moment every "
                                   "rule passes, with no key press. It still obeys Max orders, Stop at and market hours. Off: it sends nothing.")
core.HELP.setdefault("add_step_points", "Automatic trader, second and later entries of the same side. CE: the synthetic future (strike + CE - PE) must be above the "
                                        "last CE entry's value by at least this many points; PE: below the last PE entry's. 0 = any move in your favour. "
                                        "Every other rule must pass again too.")
core.HELP.setdefault("auto_gap_seconds", "Automatic trader only: the least wait between two orders (1 = as soon as the rules pass again; Max orders still caps the day).")
core.SHORT_LABELS.setdefault("add_step_points", "Min move before next entry (pts)")
core.LABELS.setdefault("start_at", "No orders before (HH:MM)")
core.SHORT_LABELS.setdefault("start_at", "Start at (HH:MM)")
core.HELP.setdefault("start_at", "Safety: no real order starts before this time, whatever the rules say (checked on every order, also when market hours "
                                 "only is off). 00:00 = no start limit of its own. Stop at works the other way: no new orders from that time.")

# One flat list of cards, in the order a trader needs them. The page flows them into as many columns as fit (no empty gaps).
CARDS = {"auto": ("🤖 Automatic entry", ["auto_entry", "auto_gap_seconds", "add_step_points"],
                  "Sends real BUY orders by itself when every rule passes")}
for _column in core.LAYOUT:
    for _title, _rows in _column:
        for _key, _word in (("safety", "Safety"), ("checks", "Entry checks"), ("entry", "Entry and strike"),
                            ("order", "Order"), ("signal", "BUY signal")):
            if _word in _title:
                CARDS[_key] = (_title, _rows, "")
CARDS["checks"] = (*CARDS["checks"][:2], "Every enabled check must pass for an entry")
CARDS["signal"] = (*CARDS["signal"][:2], "Drives the BUY / NO BUY badges on the Live tab only, not the orders")
_safety = [row for item in CARDS["safety"][1] for row in (item if isinstance(item, tuple) else (item,))]
_safety.insert(_safety.index("last_entry"), "start_at")
CARDS["safety"] = (CARDS["safety"][0], _safety, "Limits that apply to every real order")
ORDER = ["auto", "safety", "checks", "entry", "order", "signal"]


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
             ("Next entry needs", f"{values['add_step_points']}+ pts move", ""),
             ("Market-hours limit", "ON" if values["market_hours_only"] else "OFF", "on" if values["market_hours_only"] else "off"),
             ("Start at", values["start_at"], ""),
             ("Stop at", values["last_entry"], ""),
             ("Y-key confirm (plain trader)", "ON" if values["confirm_order"] else "OFF", "plain")]
    return '<div class="rules-strip">' + "".join(
        f'<div class="rules-chip {kind}">{title}<b>{value}</b></div>' for title, value, kind in chips) + "</div>"


def build_rules():
    ui.add_css(CSS)
    holder = ui.column().classes("w-full gap-2")
    state = {"text": None}

    def rebuild(message=None):
        holder.clear()
        with holder:
            draw(message)

    def draw(message):
        ui.html('<div class="rules-head">Trading rules</div>')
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
        ui.html(summary_chips(current))
        if allowed and current.get("auto_entry"):
            ui.html('<div class="rules-warn"><b>Automatic entry is ON.</b> The automatic trader (start_live_auto.cmd) sends real BUY orders by '
                    'itself when every rule passes. Saved changes apply at once.</div>')
        elif allowed:
            ui.html('<div class="rules-note"><b>Saved changes apply at once.</b> Stop the live trader before changing rules.</div>')
        elif current.get("auto_entry"):
            ui.html('<div class="rules-warn"><b>Automatic entry is ON.</b> The automatic trader sends real BUY orders by itself when every rule passes.</div>')
        if not allowed:
            ui.label(f"View only: {reason}.").classes("text-sm text-slate-600")
        help_texts = {**core.HELP, **core.descriptions(text)}
        new = dict(current)
        widgets = {}
        review_box = ui.column().classes("w-full gap-1")

        def refresh_state():
            for name, widget in widgets.items():
                widget.set_enabled(allowed and not core.unused(name, new))
            changes = core.changed_values(current, new)
            review_box.clear()
            with review_box:
                review(changes)

        def make(name):
            label = core.SHORT_LABELS.get(name, core.LABELS[name])
            value = current[name]

            def changed(event, name=name, number=isinstance(value, int) and not isinstance(value, bool)):
                new[name] = int(event.value) if number and event.value is not None else \
                    (event.value.strip() if isinstance(event.value, str) else event.value)
                refresh_state()

            with ui.element("div").classes("rules-line") as line:
                ui.label(label).classes("rules-name")
                if isinstance(value, bool):
                    widget = ui.switch(value=value, on_change=changed)
                elif isinstance(value, int):
                    widget = ui.number(value=value, min=config._INTS[name],
                                       max=(max(core.MAXIMUMS[name], value) if name in core.MAXIMUMS else None),
                                       step=1, precision=0, format="%d", on_change=changed).props("outlined dense").classes("rules-field")
                else:
                    widget = ui.input(value=value, on_change=changed).props("outlined dense").classes("rules-field")
            if help_texts.get(name):
                line.tooltip(help_texts[name]).style("max-width:420px")
            widgets[name] = widget

        def review(changes):
            if not allowed:
                return
            if not changes:
                ui.label("No unsaved changes.").classes("text-xs text-slate-500")
                return
            ui.html('<b>Review changes (not saved yet)</b>')
            rows = "".join(f"<tr><td>{core.LABELS[n]}</td><td>{core.show(o)}</td><td><b>{core.show(v)}</b></td></tr>"
                           for n, (o, v) in changes.items())
            ui.html(f'<table class="rules-review" style="border-collapse:collapse"><tr><th>Rule</th><th>Now</th><th>New</th></tr>{rows}</table>')
            confirm = ui.checkbox("I checked these values and understand they apply immediately")
            with ui.row():
                save_button = ui.button("💾 Save", on_click=lambda: save(changes)).props("color=primary").classes("normal-case")
                save_button.bind_enabled_from(confirm, "value")
                ui.button("Discard", on_click=lambda: rebuild()).props("flat").classes("normal-case")

        def save(changes):
            try:
                core.save({name: pair[1] for name, pair in changes.items()}, state["text"])
            except (ValueError, OSError) as error:
                ui.notify(f"Not saved: {error}", type="negative")
            else:
                rebuild(f"Saved {len(changes)} change(s) at {datetime.now():%H:%M:%S}.")

        with ui.element("div").classes("rules-masonry"):
            for key in ORDER:
                title, rows, subtitle = CARDS[key]
                if set(rows) <= HIDDEN_ROWS:   # settings this page no longer uses (the Streamlit page still shows them)
                    continue
                with ui.element("div").classes("rules-box"):
                    ui.html(f'<div class="rules-card">{title}</div>')
                    if subtitle:
                        ui.html(f'<div class="rules-sub">{subtitle}</div>')
                    for row in rows:
                        if isinstance(row, tuple):
                            with ui.element("div").classes("rules-pair"):
                                for name in row:
                                    make(name)
                        else:
                            make(row)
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
