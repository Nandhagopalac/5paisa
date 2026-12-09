"""Reuses the Streamlit dashboard's own HTML code, so the NiceGUI page has the same details and colours.

The Streamlit script cannot be imported (it draws the page when imported), so the few pure pieces we need are taken
out of its source with `ast` and run here: the style sheet, the stock tables, the top-5 chart and the small helpers.
The live synthetic card is taken from Option_chain/synthetic_future_view.py the same way, with the day's intrinsic
ranges supplied by this app instead of a file read. Nothing in those files is changed or duplicated: when the
Streamlit look changes, this page follows."""
import ast
import inspect
import textwrap
from datetime import datetime, timedelta
from html import escape
from pathlib import Path

import pandas as pd

from Option_chain import nifty_sectors as sectors
from Option_chain.nse_equity_derivatives_volume import format_indian

SCRIPT = Path(__file__).resolve().parents[1] / "Streaming" / "nifty50_streamlit_app.py"
_VALUES = ("ROW_FONT_PX", "TABLE_COLUMNS", "DERIVATIVES_REFRESH_SECONDS", "TABLE_ONLY", "PALETTE", "NOTES_TEXT",
           "NIFTY50_WEIGHT_ESTIMATES", "WEIGHT_ESTIMATE_AS_OF", "CSS")
_FUNCTIONS = ("chip", "tone_class", "render_tables_html", "render_chart_svg")


def _load():
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    space = {"escape": escape, "pd": pd, "datetime": datetime, "timedelta": timedelta, "format_indian": format_indian,
             **{name: getattr(sectors, name) for name in
                ("SHORT_NAMES", "group_by_sector", "listed_rows", "load_sectors", "shade", "split_columns")}}
    for node in tree.body:
        if isinstance(node, (ast.Assign, ast.AnnAssign)):
            target = node.targets[0] if isinstance(node, ast.Assign) else node.target
            if getattr(target, "id", None) in _VALUES:
                exec(compile(ast.Module([node], []), str(SCRIPT), "exec"), space)
        elif isinstance(node, ast.FunctionDef) and node.name in _FUNCTIONS:
            exec(compile(ast.Module([node], []), str(SCRIPT), "exec"), space)
    return space


_space = _load()
chip, tone_class = _space["chip"], _space["tone_class"]
render_tables_html, render_chart_svg = _space["render_tables_html"], _space["render_chart_svg"]
PALETTE, NOTES_TEXT, TABLE_ONLY = _space["PALETTE"], _space["NOTES_TEXT"], _space["TABLE_ONLY"]
WEIGHTS = _space["NIFTY50_WEIGHT_ESTIMATES"]
DERIVATIVES_REFRESH_SECONDS = _space["DERIVATIVES_REFRESH_SECONDS"]


def page_css():
    """The dashboard's style sheet, without the <style> tags and the Streamlit-only selectors."""
    css = _space["CSS"].replace("<style>", "").replace("</style>", "")
    return css.replace('[data-testid="stMarkdownContainer"] ', "")


def live_card_function(view, ranges_of):
    """Option_chain.synthetic_future_view._live_card with strike_ranges() answered from `ranges_of(day)`."""
    source = textwrap.dedent(inspect.getsource(view._live_card))
    space = dict(vars(view))
    space["strike_ranges"] = ranges_of
    exec(compile(source, "synthetic_future_view._live_card", "exec"), space)
    return space["_live_card"]
