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
.rules-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:10px;align-items:start}
.rules-box{background:#fff;border-radius:10px;box-shadow:0 1px 4px rgba(20,33,61,.08);padding:10px 12px;display:flex;flex-direction:column;gap:12px}
.rules-box .q-field__control{min-height:40px !important;height:40px !important}
.rules-box .q-field__native{padding-top:0 !important;padding-bottom:0 !important}
.rules-pair{display:flex;gap:8px}.rules-pair>*{flex:1}
.rules-review td,.rules-review th{border:1px solid #dde5f0;padding:3px 10px;font-size:13px}
.rules-review th{background:#f1f5f9;text-align:left}
"""


def request_headers():
    try:
        return dict(ui.context.client.request.headers)
    except Exception:
        return None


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
        ui.html(core.summary_html(current))
        if allowed:
            ui.html('<div class="rules-note"><b>Saved changes apply at once.</b> Stop the live trader before changing rules. '
                    'With confirmation off, a change can lead to a real order immediately.</div>')
        else:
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

            if isinstance(value, bool):
                widget = ui.switch(label, value=value, on_change=changed)
            elif isinstance(value, int):
                widget = ui.number(label, value=value, min=config._INTS[name],
                                   max=(max(core.MAXIMUMS[name], value) if name in core.MAXIMUMS else None),
                                   step=1, precision=0, format="%d", on_change=changed).props("outlined dense stack-label")
            else:
                widget = ui.input(label, value=value, on_change=changed).props("outlined dense stack-label")
            if help_texts.get(name):
                widget.tooltip(help_texts[name]).style("max-width:420px")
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

        with ui.element("div").classes("rules-grid w-full"):
            for column in core.LAYOUT:
                with ui.column().classes("gap-2"):
                    for title, rows in column:
                        with ui.element("div").classes("rules-box"):
                            ui.html(f'<div class="rules-card">{title}</div>')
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
