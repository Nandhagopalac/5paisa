"""Streamlit tab to view and edit entry_rules.csv.

The trader re-reads that file continuously, so a saved change applies at once. Therefore:
  * editing works when the dashboard is opened as localhost; other addresses and forwarded visits are
    view-only (set RULES_EDIT=0 before starting to make it view-only everywhere)
  * nothing is written until the old -> new values are reviewed, confirmed and saved
  * the new text is checked with the trader's own parser and replaces the file in one step
"""
import csv
import io
import os
import tempfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import streamlit as st

from Rulebased_trading import config

BACKUP_DIR = Path(__file__).resolve().parents[1] / "data" / "history" / "rules_backup"
EDIT_FLAG = "RULES_EDIT"

# group -> (rule, label)
GROUPS = {
    "Entry side": [("allow_ce", "Allow CE entries"), ("allow_pe", "Allow PE entries")],
    "Signal rule": [("signal_lookback", "Compare with the last N values"),
                    ("signal_buy_only", "Keep only BUY values in that list"),
                    ("signal_show_no_buy", "Show NO BUY rows in the table"),
                    ("signal_strike_trend", "CE only on rising strike, PE only on falling")],
    "Median": [("use_median", "CE: BUY only above today's median")],
    "Confirmation": [("use_top_stocks", "Top 5 stocks must agree"), ("top_stocks", "How many must agree"),
                     ("use_impact", "Top 5 impact must agree"), ("use_breadth", "Market breadth must agree"),
                     ("breadth_up_min", "Breadth stock count")],
    "Strike": [("use_itm", "Use in-the-money strike"), ("itm_points", "Points in the money"),
               ("itm_steps", "Strikes in the money (when points = 0)")],
    "Order": [("lots", "Number of lots"), ("lot_size", "Quantity in one lot"), ("intraday", "Intraday order")],
    "Range label": [("near_min_points", '"near min" up to this many points above MIN'),
                    ("near_max_pct", '"near maximum" starts at this % of MIN to MAX')],
    "⚠️ Safety limits": [("confirm_order", "Ask for the Y key before each order"),
                         ("market_hours_only", "Real orders only in market hours"),
                         ("last_entry", "No new orders from (HH:MM)"), ("max_orders", "Maximum orders")],
}
LABELS = {name: label for items in GROUPS.values() for name, label in items}
MAXIMUMS = {"top_stocks": 5, "breadth_up_min": 50, "signal_lookback": 100, "near_max_pct": 100}
HELP = {
    "use_median": "Off by default. CE entries only (PE is not checked). On: a CE order also needs the CE intrinsic value "
                  "(at the strike of the newest signal row) to be above the middle of today's lowest and highest value for that strike, "
                  "(MIN + MAX) / 2. Needs a few minutes of data: right at the start, MIN = MAX and nothing is above.",
    "near_min_points": "Red label in the strike range table only (it does not block any order). With 8 and MIN 0.50, "
                       "values up to 8.50 show near min. It wins over near maximum. 0 turns near min off.",
    "near_max_pct": "Label in the strike range table only (not a BUY rule). Today's MIN is 0% and MAX is 100%. "
                    "80 shows near maximum in the top 20%; 90 only in the top 10%; 100 only at the MAX.",
    "signal_strike_trend": "On: after the strike steps down (25900 to 25850) there is no CE BUY until it steps up "
                           "again. After a step up there is no PE BUY until it steps down. Before the first step "
                           "of the day both are allowed.",
    "signal_lookback": "BUY needs this second's intrinsic above each of the last N values in the list. "
                       "The first N non-zero values of the day only fill the list.",
    "signal_buy_only": "On: NO BUY values are skipped, so each new BUY must beat the previous BUY (N then mostly "
                       "sets the start-of-day warm-up). Off: every non-zero value enters, so the last N keep moving.",
    "signal_show_no_buy": "Display only. The saved log and the trader are not affected.",
}

# screen layout: one list per card column, each entry is (card title, [rows]); a tuple row is side by side
LAYOUT = [
    [("🎯 Entry and strike", ["allow_ce", "allow_pe", "use_itm", ("itm_points", "itm_steps")])],
    [("✅ Entry checks", ["use_top_stocks", "top_stocks", "use_impact",
                          "use_breadth", "breadth_up_min", "use_median"])],
    [("🧾 Order", [("lots", "lot_size"), "intraday"]),
     ("📶 BUY signal rule", ["signal_lookback", "signal_buy_only", "signal_strike_trend", "signal_show_no_buy"])],
    [("🛡️ Safety limits", ["confirm_order", "market_hours_only", ("last_entry", "max_orders")]),
     ("📏 Range table labels", ["near_min_points", "near_max_pct"])],
]
SHORT_LABELS = {"near_min_points": "Near min up to (points)", "near_max_pct": "Near maximum from (%)", "signal_lookback": "Last N values", "signal_buy_only": "Compare with BUY values only",
                "signal_show_no_buy": "Show NO BUY rows",
                "signal_strike_trend": "Follow strike direction", "itm_points": "ITM points", "itm_steps": "ITM strikes", "lot_size": "Qty per lot",
                "last_entry": "Stop at (HH:MM)", "max_orders": "Max orders"}

STYLE = """
<style>
.st-key-rules_page { max-width: 1500px; }
.st-key-rules_page [class*="st-key-rules_card"] {
    background: #ffffff; border-radius: 10px; box-shadow: 0 1px 4px rgba(20,33,61,.08); }
.st-key-rules_page [data-testid="stWidgetLabel"] p { color: #1e293b; font-size: .85rem; font-weight: 600; }
.st-key-rules_page input { color: #0f172a; font-weight: 700; }
.st-key-rules_page [data-testid="stVerticalBlock"] { gap: .55rem; }
/* Streamlit 1.45 puts the key inside the bordered box: paint the outer box and keep the inner one plain */
.st-key-rules_page [data-testid="stVerticalBlockBorderWrapper"]:has(> [class*="st-key-rules_card"]) {
    background: #ffffff; border-radius: 10px; box-shadow: 0 1px 4px rgba(20,33,61,.08); }
.st-key-rules_page [data-testid="stVerticalBlockBorderWrapper"] > [class*="st-key-rules_card"] {
    background: transparent; box-shadow: none; }
/* custom blocks must keep their own height, otherwise the next element overlaps them */
.st-key-rules_page [data-testid="stMarkdownContainer"] { margin-bottom: 0 !important; }
.st-key-rules_page .rules-card { margin-bottom: 2px; }
.rules-head { font-size: 1.15rem; font-weight: 700; color: #14213d; }
.rules-card { font-size: .95rem; font-weight: 700; color: #311698; border-bottom: 2px solid #e5e9f5;
    padding-bottom: 4px; }
.rules-strip { display: flex; flex-wrap: wrap; gap: 6px; }
.rules-chip { border-radius: 8px; padding: 4px 12px; background: #14213d; color: #cbd5e1; font-size: .74rem; }
.rules-chip b { display: block; color: #ffffff; font-size: .92rem; }
.rules-chip.on { background: #065f46; color: #d1fae5; }
.rules-chip.off { background: #b91c1c; color: #fee2e2; }
.rules-note { border-left: 4px solid #d97706; background: #fffbeb; color: #78350f; border-radius: 6px;
    padding: 6px 12px; font-size: .82rem; }
</style>
"""


# ---------------- file handling (no Streamlit) ----------------
def show(value):
    return ("yes" if value else "no") if isinstance(value, bool) else str(value)


def descriptions(text):
    rows = csv.reader(io.StringIO(text.lstrip("﻿")))
    return {r[0].strip().lower(): r[2].strip() for r in rows if len(r) > 2}


def changed_values(old, new):
    """{rule: (old, new)} for the rules that differ."""
    return {name: (old[name], value) for name, value in new.items() if value != old[name]}


def updated_text(text, changes):
    """The file text with only the changed values replaced (order and descriptions are kept)."""
    rows = list(csv.reader(io.StringIO(text.lstrip("﻿"))))
    pending = dict(changes)
    for row in rows:
        name = row[0].strip().lower() if row else ""
        if name in changes:  # every matching line, because the last one wins in the trader
            row[1:2] = [show(changes[name])]
            pending.pop(name, None)
    rows += [[name, show(value), HELP.get(name, LABELS.get(name, ""))] for name, value in pending.items()]
    out = io.StringIO()
    csv.writer(out, lineterminator="\n").writerows(rows)
    return out.getvalue()


def save(changes, original_text, path=config.RULES_PATH, backup_dir=BACKUP_DIR):
    """Validate and write the changes. Raises ValueError / OSError and leaves the file as it was."""
    path = Path(path)
    if path.read_text(encoding="utf-8") != original_text:
        raise ValueError("The rules file changed after you opened it. Reload and review again.")
    text = updated_text(original_text, changes)
    settings = asdict(config.parse(text))
    wrong = [name for name, value in changes.items() if settings[name] != value]
    if wrong:
        raise ValueError(f"Invalid value for: {', '.join(wrong)}")
    Path(backup_dir).mkdir(parents=True, exist_ok=True)
    backup = Path(backup_dir) / f"entry_rules_{datetime.now():%Y%m%d_%H%M%S_%f}.csv"
    backup.write_text(original_text, encoding="utf-8")
    handle, temp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        try:
            os.replace(temp, path)  # the trader sees the old file or the new one, never a partial one
        except OSError:             # a file shared into a Docker container cannot be replaced, only written in place
            path.write_text(text, encoding="utf-8")
    finally:
        if os.path.exists(temp):
            os.remove(temp)
    return backup


def editing_allowed(headers, env=None):
    """(allowed, reason). On by default for a direct localhost visit; RULES_EDIT=0 locks it."""
    env = os.environ if env is None else env
    if env.get(EDIT_FLAG) == "0":
        return False, f"editing is locked ({EDIT_FLAG} is set to 0)"
    lower = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
    host = lower.get("host", "").rsplit(":", 1)[0]
    if host not in ("localhost", "127.0.0.1"):
        return False, "open the dashboard as http://localhost on this PC to edit"
    if any(k == "forwarded" or k.startswith("x-forwarded") for k in lower):
        return False, "this visit came through a proxy or shared link"
    return True, ""


# ---------------- tab ----------------
def summary_html(values):
    """Status strip for the SAVED rules; safety settings that are off are shown in red."""
    sides = " + ".join(n for n, key in (("CE", "allow_ce"), ("PE", "allow_pe")) if values[key]) or "None"
    strike = ("ATM" if not values["use_itm"] else
              f"{values['itm_points']} pts ITM" if values["itm_points"] else f"{values['itm_steps']} ITM")
    chips = [("Entries", sides, ""), ("Strike", strike, ""),
             ("Quantity per order", f"{values['lots']} × {values['lot_size']} = "
                                    f"{values['lots'] * values['lot_size']}", ""),
             ("Product", "Intraday" if values["intraday"] else "Delivery (NRML)", ""),
             ("Max orders", values["max_orders"], ""),
             ("BUY signal", f"Last {values['signal_lookback']} · "
                            f"{'BUY values only' if values['signal_buy_only'] else 'all values'}", "")]
    for title, key in (("Y-key confirm (not arrow keys)", "confirm_order"),
                       ("Market-hours limit", "market_hours_only")):
        chips.append((title, "ON" if values[key] else "OFF", "on" if values[key] else "off"))
    return '<div class="rules-strip">' + "".join(
        f'<div class="rules-chip {kind}">{title}<b>{value}</b></div>' for title, value, kind in chips) + "</div>"


def unused(name, values):
    """True when another setting means this one has no effect."""
    return ((name == "top_stocks" and not values["use_top_stocks"])
            or (name == "breadth_up_min" and not values["use_breadth"])
            or (name in ("itm_points", "itm_steps") and not values["use_itm"])
            or (name == "itm_steps" and values.get("itm_points", 0) > 0)
            or (name == "oi_min_diff_lakh" and not values.get("use_oi")))


def _widget(name, label, value, help_text, disabled, key):
    if isinstance(value, bool):
        return st.toggle(label, value=value, help=help_text, disabled=disabled, key=key)
    if isinstance(value, int):
        lowest = config._INTS[name]
        highest = MAXIMUMS.get(name)
        if highest is not None:
            highest = max(highest, value)
        return int(st.number_input(label, min_value=lowest, max_value=highest, value=value, step=1,
                                   help=help_text, disabled=disabled, key=key))
    return st.text_input(label, value=value, help=help_text, disabled=disabled, key=key).strip()


def render_rules_tab(path=config.RULES_PATH):
    with st.container(key="rules_page"):
        _render(path)


def _render(path):
    st.markdown(STYLE + '<div class="rules-head">Trading rules</div>', unsafe_allow_html=True)
    try:
        text = Path(path).read_text(encoding="utf-8")
        current = asdict(config.parse(text))
    except (OSError, ValueError) as error:
        st.error(f"Cannot read the rules file: {error}")
        return
    message = st.session_state.pop("rules_saved", None)
    if message:
        st.success(message)
    allowed, reason = editing_allowed(getattr(getattr(st, "context", None), "headers", None))
    st.markdown(summary_html(current), unsafe_allow_html=True)
    if allowed:
        st.markdown('<div class="rules-note"><b>Saved changes apply at once.</b> Stop the live trader before '
                    'changing rules. With confirmation off, a change can lead to a real order immediately.</div>',
                    unsafe_allow_html=True)
    else:
        st.info(f"View only: {reason}.")
    help_texts = {**HELP, **descriptions(text)}
    # widgets are rebuilt from the file whenever the file or the lock state changes
    version = f"{abs(hash((text, allowed)))}_{st.session_state.get('rules_reset', 0)}"
    new = {}

    def draw(name):
        values = {**current, **new}
        new[name] = _widget(name, SHORT_LABELS.get(name, LABELS[name]), current[name], help_texts.get(name),
                            not allowed or unused(name, values), f"rule_{name}_{version}")

    for index, (column, cards) in enumerate(zip(st.columns(len(LAYOUT)), LAYOUT)):
        titles = [title for title, _ in cards]
        with column:
            for title, rows in cards:
                with st.container(border=True, key=f"rules_card_{index}_{titles.index(title)}"):
                    st.markdown(f'<div class="rules-card">{title}</div>', unsafe_allow_html=True)
                    for row in rows:
                        if isinstance(row, tuple):
                            for cell, name in zip(st.columns(len(row)), row):
                                with cell:
                                    draw(name)
                        else:
                            draw(row)
    changes = changed_values(current, new)
    if not allowed or not changes:
        if allowed:
            st.caption("No unsaved changes.")
        return
    st.markdown("**Review changes (not saved yet)**")
    st.table([{"Rule": LABELS[name], "Now": show(old), "New": show(value)}
              for name, (old, value) in changes.items()])
    token = f"{version}_{abs(hash(tuple(sorted((k, show(v[1])) for k, v in changes.items()))))}"
    confirmed = st.checkbox("I checked these values and understand they apply immediately",
                            key=f"rules_ok_{token}")
    left, right, _ = st.columns([1, 1, 4])
    if left.button("💾 Save", type="primary", disabled=not confirmed, key="rules_save"):
        try:
            save({name: pair[1] for name, pair in changes.items()}, text, path)
        except (ValueError, OSError) as error:
            st.error(f"Not saved: {error}")
        else:
            st.session_state.rules_saved = f"Saved {len(changes)} change(s) at {datetime.now():%H:%M:%S}."
            st.session_state.rules_reset = st.session_state.get("rules_reset", 0) + 1
            st.rerun()

    def discard():
        st.session_state.rules_reset = st.session_state.get("rules_reset", 0) + 1

    right.button("Discard", on_click=discard, key="rules_discard")
