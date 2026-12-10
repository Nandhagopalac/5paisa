"""Extra columns for the NiceGUI copy of the synthetic-future panel (the Streamlit panel is not changed):
a High column on each side, per strike, taken from the same market-feed quote ("High" = the day's high so far; outside
market hours it is the last session's high)."""
import re

from Option_chain import synthetic_future_panel as panel

CELL = ("padding:1px 2px;color:#fff;text-align:center;border:1px solid #fff;font-size:10px;line-height:1.2;white-space:nowrap;")
HIGH_BG = "#4b5563"


def install():
    """Make every leg of the panel carry the quote's High (affects this program only)."""
    if getattr(panel._leg, "_with_high", False):
        return
    original = panel._leg

    def leg(tick):
        out = original(tick)
        try:
            out["high"] = float((tick or {}).get("High") or 0) or None
        except (TypeError, ValueError):
            out["high"] = None
        return out
    leg._with_high = True
    panel._leg = leg


def _cell(value, background):
    return f'<td style="{CELL}background:{background}">{panel._n(value)}</td>'


def add_high_columns(html, chain, atm):
    """Put 'CE High' before CE Prev and 'PE High' after PE Prev in the strike table of panel_html's output."""
    start = html.find('<table style="border-collapse:collapse;width:100%;table-layout:fixed;margin:0"><tr>')
    if start < 0:
        start = html.rfind("<table")
    end = html.find("</table>", start)
    table = html[start:end]
    rows = re.findall(r"<tr>.*?</tr>", table, flags=re.S)
    if len(rows) != len(chain) + 2:
        return html
    new = []
    for index, row in enumerate(rows):
        if index == 0:       # CALL / PUT banner: each side gets one more column
            row = row.replace('colspan="3"', 'colspan="4"')
        elif index == 1:     # column names
            head = f'<td style="{CELL}background:#787b86">%s</td>'
            row = row.replace("<tr>", "<tr>" + head % "CE High", 1)
            row = row.replace("</tr>", head % "PE High" + "</tr>")
        else:
            data = chain[index - 2]
            background = panel.ORANGE if data["strike"] == atm else HIGH_BG
            row = row.replace("<tr>", "<tr>" + _cell(data["ce"].get("high"), background), 1)
            row = row.replace("</tr>", _cell(data["pe"].get("high"), background) + "</tr>")
        new.append(row)
    for old, replacement in zip(rows, new):
        table = table.replace(old, replacement, 1)
    return html[:start] + table + html[end:]
