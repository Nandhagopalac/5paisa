"""The BSE Sensex entry rules: the settings (kept in data/history/bse_rules.json) and the live check of every rule.

These rules only show what the Sensex says right now (CE or PE, and which rule passes). They send no order."""
import json
from pathlib import Path

from Option_chain import nifty_sectors as sectors

LOT_SIZE = 25   # SENSEX option lot (display only: the order uses the lot size Kite gives)
PATH = Path(__file__).resolve().parent.parent / "data" / "history" / "bse_rules.json"

DEFAULTS = {
    "use_top_green": True, "top_n": 3,          # 1. top N of TOP 5 NOW all up (CE) or all down (PE)
    "use_top_move": True, "top_move_pct": 0.50,  # 2. and each of them moved more than this % the same way
    "use_top_sectors": True,                     # 2b. the sectors of those top stocks: positive for CE, negative for PE
    "use_sensex_move": True,                     # 3. Sensex move (est.) above 0 = CE, below 0 = PE
    "use_breadth": True, "breadth_up_min": 5,    # 4. advancing stocks > N for CE, <= N for PE
    "use_spot_open": True,                       # 5. Sensex spot above today's open = CE, otherwise PE
    "use_open_gap": True, "open_gap_points": 30,  # 6. spot more than N points above the open = CE, more than N below = PE
    "use_candle": True, "candle_minutes": 5,     # 7. spot above the close of the last finished N-minute candle = CE, otherwise PE (timing)
    "use_candle_high": True, "candle_high_minutes": 15,   # 8. the same with a higher timeframe (direction)
    # the orders (used by kite/bse/auto.py)
    "itm_points": 500,        # strike distance in-the-money from the Sensex (a multiple of 100)
    "lots": 1,
    "max_orders": 2,          # per day (a failed order counts too)
    "start_at": "09:20", "end_at": "15:15",
    "wait_minutes": 1,        # between two entries
    "intraday": True,         # MIS (closes by itself at the broker's cut-off) instead of NRML
    # stop loss and profit, in option-price points (kite/stoploss.py runs inside the BSE trader window)
    "sl_enabled": False,      # off = the watcher places and changes nothing
    "sl_points": 50,          # stop trigger = entry price - this many points
    "sl_target": 100,         # sell at market this many points above the entry (0 = no target)
    "max_loss": 1000,         # Rs: when the day's loss on the Sensex option positions reaches this, everything is sold at market (0 = off)
    "max_profit": 0,          # Rs: when the day's profit on the Sensex option positions reaches this, everything is sold at market (0 = off)
    "sl_trail": True,         # the stop follows the highest price up, sl_points behind it (never down)
}


def valid_time(text):
    try:
        hour, minute = (int(x) for x in str(text).split(":"))
        return 0 <= hour < 24 and 0 <= minute < 60 and len(str(text)) == 5
    except ValueError:
        return False


def load(path=None):
    cfg = dict(DEFAULTS)
    try:
        saved = json.loads(Path(path or PATH).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    for key, default in DEFAULTS.items():
        if key in saved:
            try:
                cfg[key] = (bool(saved[key]) if isinstance(default, bool)
                            else int(saved[key]) if isinstance(default, int)
                            else str(saved[key]) if isinstance(default, str) else float(saved[key]))
            except (TypeError, ValueError):
                pass
    cfg["top_n"] = min(max(int(cfg["top_n"]), 1), 5)
    cfg["top_move_pct"] = max(float(cfg["top_move_pct"]), 0.0)
    cfg["breadth_up_min"] = min(max(int(cfg["breadth_up_min"]), 0), 30)
    cfg["open_gap_points"] = min(max(int(cfg["open_gap_points"]), 0), 2000)
    cfg["itm_points"] = min(max(int(round(cfg["itm_points"] / 100.0)) * 100, 0), 5000)
    cfg["lots"] = min(max(int(cfg["lots"]), 1), 50)
    cfg["max_orders"] = min(max(int(cfg["max_orders"]), 1), 50)
    cfg["wait_minutes"] = min(max(int(cfg["wait_minutes"]), 0), 120)
    cfg["candle_minutes"] = min(max(int(cfg["candle_minutes"]), 1), 60)
    cfg["candle_high_minutes"] = min(max(int(cfg["candle_high_minutes"]), 1), 120)
    cfg["sl_points"] = min(max(int(cfg["sl_points"]), 1), 5000)
    cfg["sl_target"] = min(max(int(cfg["sl_target"]), 0), 10000)
    cfg["max_loss"] = min(max(int(cfg["max_loss"]), 0), 10000000)
    cfg["max_profit"] = min(max(int(cfg["max_profit"]), 0), 10000000)
    for key in ("start_at", "end_at"):
        if not valid_time(cfg[key]):
            cfg[key] = DEFAULTS[key]
    return cfg


def save(cfg, path=None):
    path = Path(path or PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({k: cfg[k] for k in DEFAULTS}, indent=1), encoding="utf-8")


def top_sectors(rows, top):
    """[(sector, weighted change %)] for the sectors of the given top stocks, in their order (None change without data)."""
    out, seen = [], set()
    for stock in top:
        name = stock.get("sector")
        if not name or name in seen:
            continue
        seen.add(name)
        members = [r for r in rows if r.get("sector") == name]
        weight = sum(r["wt"] for r in members)
        out.append((name, sum(r["imp"] for r in members) / weight * 100 if weight else None))
    return out


def checks_for(side, rows, cfg, spot=None, need_spot=False):
    """[(rule, passed, detail)] for CE or PE. rows = the 30 Sensex stocks, heaviest first (the top 5 are rows[:5]).
    spot = {"ltp", "open"} of the Sensex index (the trader gets it from Kite). The dashboard has no index price: it passes
    need_spot=False and the rule is left out of its line; the trader passes need_spot=True and never orders without it."""
    ce = side == "CE"
    out = []
    top = rows[:cfg["top_n"]]
    names = ", ".join(f"{r['sym']} {r['pct']:+.2f}%" for r in top)
    if cfg["use_top_green"]:
        good = bool(top) and all((r["pct"] > 0) if ce else (r["pct"] < 0) for r in top)
        out.append((f"Top {cfg['top_n']} of TOP 5 NOW {'green' if ce else 'red'}", good, names or "no data"))
    if cfg["use_top_move"]:
        limit = cfg["top_move_pct"]
        good = bool(top) and all((r["pct"] > limit) if ce else (r["pct"] < -limit) for r in top)
        out.append((f"Top {cfg['top_n']} each {'>' if ce else '<'} {'+' if ce else '-'}{limit:.2f}%", good, names or "no data"))
    if cfg["use_top_sectors"]:
        found = top_sectors(rows, top)
        short = lambda n: sectors.SHORT_NAMES.get(n, n)   # noqa: E731
        good = (len(found) > 0 and all(p is not None for _, p in found) and len({r.get("sector") for r in top}) == len(found)
                and all((p > 0) if ce else (p < 0) for _, p in found))
        out.append((f"Sectors of top {cfg['top_n']} {'positive' if ce else 'negative'}", good,
                    ", ".join(f"{short(n)} {p:+.2f}%" for n, p in found if p is not None) or "no sector data"))
    if cfg["use_sensex_move"]:
        net = sum(r["imp"] for r in rows)
        out.append((f"Sensex move (est.) {'positive' if ce else 'negative'}", net > 0 if ce else net < 0, f"{net:+.3f} pp"))
    if cfg["use_breadth"]:
        up = sum(1 for r in rows if r["pct"] > 0)
        out.append((f"Market breadth: up {'>' if ce else '<='} {cfg['breadth_up_min']}",
                    up > cfg["breadth_up_min"] if ce else up <= cfg["breadth_up_min"], f"up is {up}"))
    have = bool(spot and spot.get("ltp") and spot.get("open"))
    ltp, day_open = (float(spot["ltp"]), float(spot["open"])) if have else (0.0, 0.0)
    shown = f"{ltp:.0f} vs open {day_open:.0f}"
    if cfg["use_spot_open"] and (spot or need_spot):
        name = f"Sensex spot {'above' if ce else 'not above'} today's open"
        out.append((name, (ltp > day_open if ce else ltp <= day_open) if have else False,
                    shown if have else "Sensex price or open not available"))
    if cfg["use_open_gap"] and (spot or need_spot):
        gap = cfg["open_gap_points"]
        name = f"Sensex {'>' if ce else '<'} open {'+' if ce else '-'}{gap} pts"
        out.append((name, (ltp - day_open > gap if ce else day_open - ltp > gap) if have else False,
                    f"{ltp - day_open:+.0f} pts from the open" if have else "Sensex price or open not available"))
    for use, minutes, field in (("use_candle", "candle_minutes", "candle_close"),
                                ("use_candle_high", "candle_high_minutes", "candle_close_high")):
        if cfg[use] and (spot or need_spot):
            n = cfg[minutes]
            close = spot.get(field) if spot else None
            name = f"Sensex spot {'above' if ce else 'not above'} the last {n}-min candle close"
            if have and close:
                out.append((name, ltp > close if ce else ltp <= close, f"{ltp:.0f} vs close {close:.0f}"))
            else:
                out.append((name, False, f"no finished {n}-min candle yet" if have else "Sensex price not available"))
    return out


def rule_names(cfg, with_spot=True):
    """Short side-free names of the switched-on rules, in the order checks_for lists them (for the trader window's table)."""
    out = []
    if cfg["use_top_green"]:
        out.append(f"Top {cfg['top_n']} agree")
    if cfg["use_top_move"]:
        out.append(f"Top {cfg['top_n']} move > {cfg['top_move_pct']:.2f}%")
    if cfg["use_top_sectors"]:
        out.append(f"Sectors of top {cfg['top_n']}")
    if cfg["use_sensex_move"]:
        out.append("Sensex move (est.)")
    if cfg["use_breadth"]:
        out.append(f"Breadth ({cfg['breadth_up_min']})")
    if with_spot and cfg["use_spot_open"]:
        out.append("Spot vs open")
    if with_spot and cfg["use_open_gap"]:
        out.append(f"Open gap {cfg['open_gap_points']} pts")
    if with_spot and cfg["use_candle"]:
        out.append(f"Spot vs {cfg['candle_minutes']}-min candle")
    if with_spot and cfg["use_candle_high"]:
        out.append(f"Spot vs {cfg['candle_high_minutes']}-min candle")
    return out


def decision(rows, cfg, market_open, spot=None, need_spot=False):
    """The same shape the Live tab uses for its rules line. The side leans the way the Sensex move (est.) points;
    exactly 0 falls back to the top stocks, then to the market breadth."""
    if not rows:
        return None
    net = sum(r["imp"] for r in rows)
    if net:
        side = "CE" if net > 0 else "PE"
    else:
        top = rows[:cfg["top_n"]]
        up = sum(1 for r in rows if r["pct"] > 0)
        side = ("CE" if all(r["pct"] > 0 for r in top) else "PE" if all(r["pct"] < 0 for r in top)
                else "CE" if up > cfg["breadth_up_min"] else "PE")
    return {"side": side, "checks": {s: checks_for(s, rows, cfg, spot, need_spot) for s in ("CE", "PE")}, "market_open": market_open,
            "top_stocks": cfg["top_n"], "top": [(r["sym"], r["pct"]) for r in rows[:cfg["top_n"]]]}


def table_html(cfg):
    """'BSE rules in force right now': what each switched-on rule needs for a CE and for a PE."""
    n, lim, m = cfg["top_n"], cfg["top_move_pct"], cfg["breadth_up_min"]
    rows = []
    if cfg["use_top_green"]:
        rows.append((f"Top {n} of TOP 5 NOW agree", f"all {n} green", f"all {n} red"))
    if cfg["use_top_move"]:
        rows.append((f"Top {n} move size", f"each above +{lim:.2f}%", f"each below -{lim:.2f}%"))
    if cfg["use_top_sectors"]:
        rows.append((f"Sectors of the top {n} stocks", "all positive", "all negative"))
    if cfg["use_sensex_move"]:
        rows.append(("Sensex move (est.)", "positive", "negative"))
    if cfg["use_breadth"]:
        rows.append(("Market breadth (stocks up)", f"more than {m}", f"{m} or fewer"))
    if cfg["use_spot_open"]:
        rows.append(("Sensex spot vs today's open", "above the open", "not above the open"))
    if cfg["use_open_gap"]:
        g = cfg["open_gap_points"]
        rows.append(("Sensex distance from the open", f"more than +{g} pts", f"more than -{g} pts"))
    if cfg["use_candle"]:
        rows.append((f"Sensex vs last {cfg['candle_minutes']}-min candle close", "spot above it", "spot not above it"))
    if cfg["use_candle_high"]:
        rows.append((f"Sensex vs last {cfg['candle_high_minutes']}-min candle close", "spot above it", "spot not above it"))
    cell = 'style="padding:1px 28px 1px 0;text-align:left;font-size:12.5px;white-space:nowrap"'
    head = ('<tr><th style="padding:3px 28px 3px 0;text-align:left;font-size:12px;color:#64748b">Entry rule (enabled)</th>'
            '<th style="text-align:left;font-size:12px;color:#16a34a">CE needs</th>'
            '<th style="text-align:left;font-size:12px;color:#dc2626">PE needs</th></tr>')
    body = "".join(f"<tr><td {cell}>{a}</td><td {cell}>{b}</td><td {cell}>{c}</td></tr>" for a, b, c in rows)
    off = [label for key, label in (("use_top_green", "Top stocks"), ("use_top_move", "Move size"),
                                   ("use_top_sectors", "Top sectors"), ("use_sensex_move", "Sensex move"), ("use_breadth", "Breadth"),
                                   ("use_spot_open", "Spot vs open"), ("use_open_gap", "Open gap"),
                                   ("use_candle", "Candle close"), ("use_candle_high", "Higher candle")) if not cfg[key]]
    orders = (f'<div style="font-size:12px;color:#475569;margin-top:6px">Strike {cfg["itm_points"]} pts ITM · '
              f'{cfg["lots"]} lot ({cfg["lots"] * LOT_SIZE} qty) · max {cfg["max_orders"]} orders a day · window {cfg["start_at"]} - {cfg["end_at"]} · '
              f'wait {cfg["wait_minutes"]} min between entries · {"intraday (MIS)" if cfg["intraday"] else "NRML"}</div>')
    if cfg["sl_enabled"]:
        orders += (f'<div style="font-size:12px;color:#475569;margin-top:2px">Stop loss ON: {cfg["sl_points"]} pts below entry'
                   f'{" (trailing)" if cfg["sl_trail"] else ""} · '
                   f'{"target +" + str(cfg["sl_target"]) + " pts" if cfg["sl_target"] else "no target"}</div>')
    else:
        orders += '<div style="font-size:12px;color:#94a3b8;margin-top:2px">Stop loss OFF: no stop is placed</div>'
    orders += (f'<div style="font-size:12px;color:#b91c1c;margin-top:2px">Max loss a day: Rs {cfg["max_loss"]:,} then CLOSE ALL at market</div>'
               if cfg["max_loss"] else
               '<div style="font-size:12px;color:#94a3b8;margin-top:2px">Max loss a day: OFF</div>')
    orders += (f'<div style="font-size:12px;color:#15803d;margin-top:2px">Max profit a day: Rs {cfg["max_profit"]:,} then CLOSE ALL at market</div>'
               if cfg["max_profit"] else
               '<div style="font-size:12px;color:#94a3b8;margin-top:2px">Max profit a day: OFF</div>')
    tail = orders + (f'<div style="font-size:12px;color:#94a3b8;margin-top:4px">Switched off: {", ".join(off)}</div>' if off else "")
    return f"<table>{head}{body}</table>{tail}" if rows else '<i style="font-size:12px;color:#64748b">every BSE rule is switched off</i>'


def decision_html(d):
    """The BSE rules line (same look as the Live tab's). All rules met while the market is open: a blinking
    BUY CALL (green) or BUY PUT (red) signal."""
    if not d:
        return '<span class="flat">waiting for data...</span>'
    side = d["side"]
    checks = d["checks"][side]
    ok = bool(checks) and all(c[1] for c in checks)
    if ok and d["market_open"]:
        cls, text = ("v-call", "BUY CALL SIGNAL") if side == "CE" else ("v-put", "BUY PUT SIGNAL")
        head = f'<span class="verdict {cls} blink">{side} · {text}</span>'
    elif ok:
        head = f'<span class="verdict v-wait">{side} · rules ok, market closed</span>'
    else:
        head = f'<span class="verdict v-no">{side} · rules not met</span>'
    chips = "".join(f'<span class="rc {"rok" if good else "rno"}">{"✔" if good else "✘"} {name}'
                    f'{"" if good else " · " + str(detail)}</span>' for name, good, detail in checks)
    return f'{head}<div class="rcs">{chips}</div>'
