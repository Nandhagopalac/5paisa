"""Reads Rulebased_trading/entry_rules.csv (rule, value, what it does) - open it in Excel or Notepad.

yes/no switches a rule on or off; numbers are plain numbers. A switched-off rule is skipped."""
import csv
import io
from dataclasses import dataclass
from pathlib import Path

RULES_PATH = Path(__file__).with_name("entry_rules.csv")
NAME = "entry_rules.csv"


@dataclass(frozen=True)
class Settings:
    allow_ce: bool = True
    allow_pe: bool = True
    use_top_stocks: bool = True
    use_impact: bool = True
    use_breadth: bool = True
    use_itm: bool = True
    use_oi: bool = False               # OI rule (seller view): CE entry needs PE OI above CE OI, PE entry needs CE OI above PE OI
    oi_min_diff_lakh: int = 0          # ... by more than this many lakh (cumulative OI of ATM +- 3 strikes)
    use_top20: bool = False            # Top-20 contracts rule: CE entry needs more CE than PE volume, PE entry the opposite
    use_sf_open: bool = False          # synthetic future rule: CE entry needs it above the day's open, PE entry below it
    use_sectors: bool = False          # sector rule: CE needs at least sectors_min sectors up, PE at least sectors_min sectors down
    sectors_min: int = 8               # how many of the sectors (the grouped rows of the stock table) must agree
    use_ws_volume: bool = False        # WebSocket volume rule: CE needs more CE than PE contracts traded in the last minute, PE the opposite
    use_top5_move: bool = False        # any one of the TOP 5 NOW stocks moved more than 1%: above +1% for CE, below -1% for PE
    use_bse: bool = False              # master switch of the separate BSE Sensex rules (no BSE rule is defined yet: it changes nothing)
    use_strike_dir: bool = False       # strike direction rule: no CE entry after the strike stepped down, no PE entry after it stepped up
    use_median: bool = False           # BUY only while the leg's intrinsic is above today's median (MIN + MAX) / 2
    intraday: bool = False
    market_hours_only: bool = True
    confirm_order: bool = True
    top_stocks: int = 3
    breadth_up_min: int = 15
    itm_steps: int = 1
    itm_points: int = 200
    lots: int = 1
    lot_size: int = 65
    last_entry: str = "15:15"
    start_at: str = "00:00"            # no order starts before this time (HH:MM); 00:00 = no limit of its own
    max_orders: int = 3
    signal_lookback: int = 10          # the next three drive the dashboard's BUY / NO BUY signal
    signal_buy_only: bool = True
    signal_show_no_buy: bool = False
    signal_strike_trend: bool = True
    auto_entry: bool = False           # only the automatic trader (auto.py) reads these two; off = it sends nothing
    order_gap_on: bool = False          # automatic trader: wait order_gap_minutes after an entry before the next one
    order_gap_minutes: int = 15
    auto_gap_seconds: int = 1          # automatic trader: least seconds between two orders
    add_step_points: int = 0           # automatic trader: the synthetic future must be this many points beyond the last entry's (same side)
    sl_enabled: bool = False           # stop-loss watcher (stoploss.py) places a stop for every long option position; off = it sends nothing
    sl_points: int = 20                # stop trigger = entry price - this many points
    sl_gap: int = 2                    # stop limit price = trigger - this many points (a stop-loss LIMIT order)
    sl_target: int = 100               # Zerodha watcher (kite/stoploss.py): sell at market this many points above entry (0 = no target)
    sl_trail: bool = True              # Zerodha watcher: the stop follows the highest price up, sl_points behind it
    near_min_points: int = 8           # range table label only: "near min" up to this many points above MIN (0 = off)
    near_max_pct: int = 80             # range table label only: "near maximum" from this % of MIN to MAX


_BOOLS = {"allow_ce", "allow_pe", "use_top_stocks", "use_impact", "use_breadth", "use_itm", "use_median", "use_oi", "use_top20", "use_sf_open", "use_sectors", "use_ws_volume", "use_bse", "use_top5_move", "use_strike_dir", "order_gap_on", "intraday", "market_hours_only", "confirm_order",
          "signal_buy_only", "signal_show_no_buy", "auto_entry", "sl_enabled", "sl_trail",
          "signal_strike_trend"}
_INTS = {"top_stocks": 1, "breadth_up_min": 0, "itm_steps": 1, "itm_points": 0, "lots": 1, "lot_size": 1,
         "max_orders": 1, "signal_lookback": 1, "near_max_pct": 1, "near_min_points": 0, "auto_gap_seconds": 1, "order_gap_minutes": 1, "sectors_min": 1,
         "add_step_points": 0, "oi_min_diff_lakh": 0, "sl_points": 1, "sl_gap": 0, "sl_target": 0}
_RETIRED = {"buy_streak"}   # BUY-in-a-row rule was removed; an old line in entry_rules.csv is ignored
_YES = {"yes", "y", "true", "1", "on"}
_NO = {"no", "n", "false", "0", "off"}


def parse(text):
    """Settings from the file text. A wrong line raises ValueError instead of silently using a default."""
    values = {}
    for number, row in enumerate(csv.reader(io.StringIO(text.lstrip("﻿"))), start=1):
        cells = [cell.strip() for cell in row]
        if not any(cells) or cells[0].lower() == "rule":
            continue
        name, raw = cells[0].lower(), (cells[1] if len(cells) > 1 else "")
        where = f"{NAME} line {number}"
        if name in _BOOLS:
            if raw.lower() in _YES:
                values[name] = True
            elif raw.lower() in _NO:
                values[name] = False
            else:
                raise ValueError(f"{where}: {name} must be yes or no, got '{raw}'")
        elif name in _INTS:
            try:
                value = int(float(raw))
            except ValueError:
                raise ValueError(f"{where}: {name} must be a whole number, got '{raw}'") from None
            if value < _INTS[name]:
                raise ValueError(f"{where}: {name} must be at least {_INTS[name]}, got {value}")
            if name == "near_max_pct" and value > 100:
                raise ValueError(f"{where}: {name} must be at most 100, got {value}")
            values[name] = value
        elif name in _RETIRED:
            continue   # old line from an earlier version of the file: ignored
        elif name in ("last_entry", "start_at"):
            try:
                hour, minute = (int(part) for part in raw.split(":")[:2])
                assert 0 <= hour <= 23 and 0 <= minute <= 59 and ":" in raw
            except (ValueError, AssertionError):
                raise ValueError(f"{where}: {name} must look like 15:15, got '{raw}'") from None
            values[name] = f"{hour:02d}:{minute:02d}"
        else:
            raise ValueError(f"{where}: unknown rule '{name}'")
    return Settings(**values)


def load_settings(path=RULES_PATH):
    return parse(Path(path).read_text(encoding="utf-8"))
