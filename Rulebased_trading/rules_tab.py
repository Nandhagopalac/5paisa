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
    "Signals": [("buy_streak", "BUY signals needed in a row")],
    "Confirmation": [("use_top_stocks", "Top 5 stocks must agree"), ("top_stocks", "How many must agree"),
                     ("use_impact", "Top 5 impact must agree"), ("use_breadth", "Market breadth must agree"),
                     ("breadth_up_min", "Breadth stock count")],
    "Strike": [("use_itm", "Use in-the-money strike"), ("itm_points", "Points in the money"),
               ("itm_steps", "Strikes in the money (when points = 0)")],
    "Order": [("lots", "Number of lots"), ("lot_size", "Quantity in one lot"), ("intraday", "Intraday order")],
    "⚠️ Safety limits": [("confirm_order", "Ask for the Y key before each order"),
                         ("market_hours_only", "Real orders only in market hours"),
                         ("last_entry", "No new orders from (HH:MM)"), ("max_orders", "Maximum orders")],
}
LABELS = {name: label for items in GROUPS.values() for name, label in items}
MAXIMUMS = {"top_stocks": 5, "breadth_up_min": 50}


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
    rows += [[name, show(value), LABELS.get(name, "")] for name, value in pending.items()]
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
        os.replace(temp, path)  # the trader sees the old file or the new one, never a partial one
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
    st.subheader("Trading rules")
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
    if allowed:
        st.warning("A saved change applies at once, including to a running live trader. With confirmation "
                   "off, it can place a real order immediately. Stop the trader before changing rules.")
    else:
        st.info(f"View only: {reason}.")
    help_texts = descriptions(text)
    # widgets are rebuilt from the file whenever the file or the lock state changes
    version = f"{abs(hash((text, allowed)))}_{st.session_state.get('rules_reset', 0)}"
    new = {}
    columns = st.columns(3)
    for index, (group, items) in enumerate(GROUPS.items()):
        with columns[index % 3], st.container(border=True):
            st.markdown(f"**{group}**")
            for name, label in items:
                new[name] = _widget(name, label, current[name], help_texts.get(name), not allowed,
                                    f"rule_{name}_{version}")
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
