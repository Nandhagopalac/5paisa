"""What the BSE trader window shows (same look as the NIFTY trader): the settings, how it works, and the conditions table.
Only text building here; nothing is sent."""
import os
import sys

RESET, BOLD, DIM, GREEN, RED = "\033[0m", "\033[1m", "\033[2m", "\033[32m", "\033[31m"


def colors_ok():
    if os.environ.get("NO_COLOR") or not sys.stdout.isatty():
        return False
    if os.name == "nt":
        os.system("")   # switches the Windows console to understand colour codes
    return True


def settings_lines(cfg, expiry=None, lot_size=25, auto_on=True, practice=False):
    """The settings the trader works with, one line each (plain words)."""
    rules = []
    n, lim, gap, m = cfg["top_n"], cfg["top_move_pct"], cfg["open_gap_points"], cfg["breadth_up_min"]
    if cfg["use_top_green"]:
        rules.append(f"Top {n} of TOP 5 NOW rule ON: CE needs all {n} green, PE all {n} red")
    if cfg["use_top_move"]:
        rules.append(f"Move-size rule ON: each of them above +{lim:.2f}% for CE, below -{lim:.2f}% for PE")
    if cfg["use_top_sectors"]:
        rules.append(f"Top-sectors rule ON: the sectors of those top {n} stocks all positive for CE, all negative for PE")
    if cfg["use_sensex_move"]:
        rules.append("Sensex move (est.) rule ON: CE needs it positive, PE negative")
    if cfg["use_breadth"]:
        rules.append(f"Breadth rule ON: CE needs more than {m} stocks up, PE {m} or fewer")
    if cfg["use_spot_open"]:
        rules.append("Spot-vs-open rule ON: CE needs the Sensex above today's open, PE not above it")
    if cfg["use_open_gap"]:
        rules.append(f"Open-gap rule ON: CE needs the Sensex more than {gap} points above the open, PE more than {gap} below")
    if cfg["use_candle"]:
        rules.append(f"Candle rule ON: CE needs the Sensex above the close of the last finished {cfg['candle_minutes']}-minute candle, PE not above it")
    if cfg["use_candle_high"]:
        rules.append(f"Higher-timeframe rule ON: the same with the last finished {cfg['candle_high_minutes']}-minute candle (the bigger direction)")
    lines = [f"Expiry: {expiry:%d %b %Y}" if expiry else "Expiry: next Sensex expiry",
             f"Quantity: {cfg['lots']} lot = {cfg['lots'] * lot_size} qty",
             f"Order type: market order · {'intraday (MIS)' if cfg['intraday'] else 'NRML'}",
             f"Strike: {cfg['itm_points']} pts ITM",
             f"Limit: max {cfg['max_orders']} orders/day",
             f"Time limit: last entry {cfg['end_at']}",
             f"Start: no order before {cfg['start_at']}"]
    lines += rules or ["Every BSE rule is switched OFF (orders would go out at once)"]
    if cfg["sl_enabled"]:
        lines.append(f"Stop loss ON: {cfg['sl_points']} pts below entry" + (" (trailing)" if cfg["sl_trail"] else "")
                     + " · " + (f"target +{cfg['sl_target']} pts" if cfg["sl_target"] else "no target")
                     + " · market sell if the stop cannot fill for 5 s")
    else:
        lines.append("Stop loss OFF (Trading Rules page): no stop is placed")
    lines.append(f"Max loss a day ON: Rs {cfg['max_loss']:,} (all Sensex option positions, booked + open) then SELL ALL at market, no new entry today"
                 if cfg["max_loss"] else "Max loss a day OFF (Trading Rules page)")
    lines.append(f"Max profit a day ON: Rs {cfg['max_profit']:,} (all Sensex option positions, booked + open) then SELL ALL at market, no new entry today"
                 if cfg["max_profit"] else "Max profit a day OFF (Trading Rules page)")
    lines.append(f"Automatic entry: {'ON' if auto_on else 'OFF'} (blue BSE switch) · {cfg['wait_minutes']} min between entries"
                 f" · all rules must pass 3 looks in a row" + (" · PRACTICE: nothing is sent" if practice else ""))
    return lines


HOW_IT_WORKS = ("Sends the BUY order by itself the moment every rule passes",
                "Real orders only in market hours, never after the last entry time",
                "Needs the NiceGUI app running (it feeds this window)",
                "Stops sending after max orders; switch TRADING ON - BSE off on the Trading Rules page to pause",
                "Keep the dashboard running · Ctrl+C to stop")


def table_text(general, sides, color=False, lean=None):
    """ONE table with every condition: the general ones (switch, time, orders, gap, live data, direction) and then each rule.
    general = [(ok, name, figures)], sides = {"CE": [(ok, rule, figures)], "PE": [...]} (same rules in the same order)."""
    paint = (lambda text, code: f"{code}{text}{RESET}") if color else (lambda text, code: text)
    word = lambda ok: paint("YES" if ok else " NO", GREEN if ok else RED)   # noqa: E731
    # only the side the market leans to is counted (a trade needs one side), so every rule counts once
    counted = sides.get(lean) or (next(iter(sides.values())) if sides else [])
    met = sum(ok for ok, _, _ in general) + sum(ok for ok, _, _ in counted)
    total = len(general) + len(counted)
    names = list(sides) or ["CE", "PE"]
    label_width = max([len(name) for _, name, _ in general] + [len(name) for rows in sides.values() for _, name, _ in rows] + [9])
    figure_width = 46
    rule = "  +" + "-" * (label_width + 2) + "".join("+-----" for _ in names) + "+" + "-" * (figure_width + 2) + "+"

    def line(label, marks, figures):
        figures = figures if len(figures) <= figure_width else figures[:figure_width - 1] + "~"
        return "  | " + label.ljust(label_width) + " |" + "|".join(" " + mark + " " for mark in marks) + "| " + figures.ljust(figure_width) + " |"

    lines = [paint(f"  {met}/{total} conditions met" + (f" (counting {lean})" if lean else ""), BOLD), rule,
             "  | " + paint("Condition".ljust(label_width), BOLD) + " |" + "|".join(paint(f"{n:^5}", BOLD) for n in names)
             + "| " + paint("Figures".ljust(figure_width), BOLD) + " |", rule]
    for ok, name, figures in general:
        lines.append(line(name, [word(ok)] * len(names), figures))
    if names and sides.get(names[0]):
        lines.append(rule)
        for index in range(len(sides[names[0]])):
            label = sides[names[0]][index][1]
            figures = next((sides[n][index][2] for n in names if not sides[n][index][0]), sides[names[0]][index][2])
            lines.append(line(label, [word(sides[n][index][0]) for n in names], figures))
    lines.append(rule)
    return "\n".join(lines)
