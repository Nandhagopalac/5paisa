"""Your entry rules as plain, testable functions (no orders are placed here).

Direction comes from the market. With "Top 5 stocks must agree" on, the top N of TOP 5 NOW decide: all
positive = CE, all negative = PE, mixed = wait. With that rule off, Top-5 impact decides (above 0 = CE,
below 0 = PE; exactly 0 falls back to market breadth). There is no BUY-signal-in-a-row rule any more. The other rules must agree:

              CALL (CE) entry                    PUT (PE) entry
  top 3       top 3 of TOP 5 NOW all positive    top 3 of TOP 5 NOW all negative
  impact      Top-5 impact > 0                   Top-5 impact < 0
  breadth     advancing stocks  > 15             advancing stocks <= 15
  median      (optional, off) CE only: the CE intrinsic must be above today's median for that strike

Strike is always one step in the money, quantity always 1 lot, order type always market.
"""
import math
from dataclasses import dataclass
from datetime import datetime

from Option_chain.intrinsic_ranges import median_status
from Rulebased_trading.config import Settings

LOT_SIZE = 65          # NIFTY lot size (same default as Order/market/market.ps1)
LOTS = 1
STRIKE_STEP = 50
ITM_STEPS = 1          # 1 = the first strike in the money
BREADTH_UP_MIN = 15    # CE needs more than this many advancing stocks, PE needs this many or fewer
TOP_N = 3              # how many of the top-5 stocks must agree
MAX_SIGNAL_AGE = 5.0   # seconds; older signal rows mean the dashboard stopped


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


def seconds_of_day(text):
    hour, minute, second = (int(part) for part in str(text).split(":")[:3])
    return hour * 3600 + minute * 60 + second


def itm_strike(spot, side, step=STRIKE_STEP, steps=ITM_STEPS, points=0):
    """In-the-money strike: below spot for CE, above spot for PE.

    points > 0: the strike nearest to spot -/+ points (CE: spot - points, PE: spot + points), e.g. spot 25607
    with 200 points -> CE 25400, PE 25800. points = 0: `steps` strikes inside, counted from the spot."""
    spot = float(spot)
    if points > 0:
        target = spot - points if side == "CE" else spot + points
        return int(math.floor(target / step + 0.5) * step)
    if side == "CE":
        return int((math.ceil(spot / step) - 1) * step - (steps - 1) * step)
    return int((math.floor(spot / step) + 1) * step + (steps - 1) * step)


def median_check(side, rows, ranges):
    """Is the leg's intrinsic value, at the strike of the newest signal row, above the middle of today's
    lowest and highest value for that strike? ranges = Option_chain.intrinsic_ranges result for today."""
    name = f"{side} intrinsic above today's median"
    if not rows or ranges is None:
        return Check(name, False, "no range data for today")
    leg = "ce" if side == "CE" else "pe"
    try:
        strike, value = float(rows[-1]["strike"]), float(rows[-1][f"{leg}_intrinsic"])
    except (KeyError, TypeError, ValueError):
        return Check(name, False, "newest signal row is unreadable")
    if value <= 0:
        return Check(name, False, f"{side} intrinsic is 0 at {strike:.0f} (not in the money)")
    middle, text = median_status((ranges.get(strike) or {}).get(leg), value)
    return Check(name, text == "above median", f"{strike:.0f}: now {value:.2f}, median {middle:.2f} ({text})")


def evaluate(side, rows, snapshot, now_seconds, settings=None, ranges=None):
    """All rule checks for one side. The entry is allowed only when every check is ok.

    A rule unticked in entry_rules.csv is shown as 'skipped' and counts as passed (next step)."""
    cfg = settings or Settings()
    sign = 1 if side == "CE" else -1
    allowed = cfg.allow_ce if side == "CE" else cfg.allow_pe
    checks = [Check(f"{side} entries switched on", allowed, "on" if allowed else "OFF in entry_rules.csv")]
    if cfg.use_median:
        # CE only: a PE entry is not judged by the median
        checks.append(median_check(side, rows, ranges) if side == "CE"
                      else Check("Median rule", True, "CE only (not used for PE)"))
    needs_data = (cfg.use_top_stocks or cfg.use_impact or cfg.use_breadth or cfg.use_oi or cfg.use_top20
                  or cfg.use_sf_open or cfg.use_strike_dir or cfg.use_top5_move or cfg.use_sectors or cfg.use_ws_volume)
    if snapshot is None and needs_data:
        checks.append(Check("Live dashboard data (< 5 s old)", False, "no fresh data - is the dashboard running?"))
        return checks
    snapshot = snapshot or {}
    word = "positive" if side == "CE" else "negative"
    if cfg.use_top_stocks:
        first = (snapshot.get("top5") or [])[:cfg.top_stocks]
        ok_top = len(first) == cfg.top_stocks and all(sign * float(item["pct"]) > 0 for item in first)
        checks.append(Check(f"Top {cfg.top_stocks} of TOP 5 NOW {word}", ok_top,
                            ", ".join(f'{item["sym"]} {float(item["pct"]):+.2f}%' for item in first) or "no data"))
    else:
        checks.append(Check("Top stocks of TOP 5 NOW", True, "skipped (unticked)"))
    net = float(snapshot.get("net_impact", 0.0))
    if cfg.use_impact:
        checks.append(Check(f"Top-5 impact {'> 0' if side == 'CE' else '< 0'}", sign * net > 0, f"{net:+.3f} pp"))
    else:
        checks.append(Check("Top-5 impact", True, "skipped (unticked)"))
    up = int(snapshot.get("gainers", 0))
    if cfg.use_breadth:
        ok_breadth = up > cfg.breadth_up_min if side == "CE" else up <= cfg.breadth_up_min
        checks.append(Check(f"Market breadth: up {'>' if side == 'CE' else '<='} {cfg.breadth_up_min}", ok_breadth,
                            f"{up} up / {int(snapshot.get('losers', 0))} down"))
    else:
        checks.append(Check("Market breadth", True, "skipped (unticked)"))
    if cfg.use_oi:
        checks.append(oi_check(side, snapshot.get("oi"), cfg.oi_min_diff_lakh))
    if cfg.use_top20:
        checks.append(top20_check(side, snapshot.get("top20")))
    if cfg.use_sf_open:
        checks.append(sf_open_check(side, snapshot.get("sf"), snapshot.get("day_open"), snapshot.get("day_open_at")))
    if cfg.use_sectors:
        checks.append(sectors_check(side, snapshot.get("sectors"), cfg.sectors_min))
    if cfg.use_ws_volume:
        checks.append(ws_volume_check(side, snapshot.get("ws_volume")))
    if cfg.use_top5_move:
        checks.append(top5_move_check(side, snapshot.get("top5")))
    if cfg.use_strike_dir:
        checks.append(strike_dir_check(side, snapshot.get("strike_dir")))
    return checks


def top20_check(side, top20):
    """NSE's Top-20 contracts volume (the TOP 20 CONTRACTS bars on the Live tab): a CE entry needs more CALL volume
    than PUT volume, a PE entry needs more PUT volume than CALL volume."""
    name = "Top-20 contracts: CE volume above PE" if side == "CE" else "Top-20 contracts: PE volume above CE"
    try:
        ce, pe = float(top20["ce"]), float(top20["pe"])
    except (KeyError, TypeError, ValueError):
        return Check(name, False, "no Top-20 data from the dashboard (is the NiceGUI app running?)")
    lead = (ce - pe) if side == "CE" else (pe - ce)
    return Check(name, lead > 0, f"CE {ce:,.0f} · PE {pe:,.0f} · {side} lead {lead:+,.0f}")


def sf_open_check(side, sf, day_open, opened_at=None):
    """The NIFTY synthetic future (strike + CE - PE at the ATM strike) against ITS OWN first value of the day (saved by the
    NiceGUI app at 09:15): CE entry needs it above that value, PE entry needs it below. opened_at = the time of that
    first value; after 09:20 it is only the first value the app saw (it was started late) and the detail says so."""
    name = "Synthetic future above its day-open value" if side == "CE" else "Synthetic future below its day-open value"
    try:
        future, opened = float(sf), float(day_open)
    except (TypeError, ValueError):
        return Check(name, False, "no synthetic future / its day-open value from the dashboard (is the NiceGUI app running?)")
    gap = future - opened
    late = f" (first seen {opened_at}: app started late)" if opened_at and str(opened_at) > "09:20:00" else ""
    return Check(name, (gap > 0) if side == "CE" else (gap < 0), f"SF {future:,.2f} · open {opened:,.2f} · {gap:+,.2f}{late}")


def ws_volume_check(side, volume):
    """The WebSocket volume box on the Live tab: contracts traded in the LAST MINUTE by the NIFTY options ATM +- 3 (live, from the
    5paisa WebSocket). A CE entry needs more CALL contracts traded than PUT, a PE entry more PUT than CALL. volume = {"ce", "pe"}."""
    name = "WebSocket volume: CE traded above PE (last minute)" if side == "CE" else "WebSocket volume: PE traded above CE (last minute)"
    try:
        ce, pe = float(volume["ce"]), float(volume["pe"])
    except (KeyError, TypeError, ValueError):
        return Check(name, False, "no live volume from the dashboard (is the NiceGUI app running and the WebSocket connected?)")
    lead = (ce - pe) if side == "CE" else (pe - ce)
    return Check(name, lead > 0, f"CE {ce:,.0f} · PE {pe:,.0f} traded in the last minute")


TOP5_MOVE_PCT = 1.0   # percent: one big mover among the TOP 5 NOW stocks is enough


def top5_move_check(side, top5, limit=TOP5_MOVE_PCT):
    """Any ONE of the TOP 5 NOW stocks (the five heaviest movers on the dashboard) up more than +limit % supports a CE entry; any one
    down more than -limit % supports a PE entry. The other stocks do not matter here (the 'Top stocks agree' rule is separate)."""
    name = f"Any top-5 stock above +{limit:g}%" if side == "CE" else f"Any top-5 stock below -{limit:g}%"
    try:
        moves = [(str(item["sym"]), float(item["pct"])) for item in top5 or []]
    except (KeyError, TypeError, ValueError):
        moves = []
    if not moves:
        return Check(name, False, "no TOP 5 NOW data from the dashboard (is the NiceGUI app running?)")
    hits = [m for m in moves if (m[1] > limit if side == "CE" else m[1] < -limit)]
    shown = ", ".join(f"{sym} {pct:+.2f}%" for sym, pct in (hits or moves))
    return Check(name, bool(hits), shown)


def sectors_check(side, sectors, minimum):
    """Sector rule: CE needs at least `minimum` sectors up (Chg% above 0), PE at least `minimum` sectors down. A sector's Chg% is the
    weight-averaged change of its stocks (the heading rows of the stock table). sectors = {"up": n, "down": n, "total": n}."""
    name = f"Sectors: at least {minimum} up" if side == "CE" else f"Sectors: at least {minimum} down"
    try:
        up, down, total = int(sectors["up"]), int(sectors["down"]), int(sectors["total"])
    except (KeyError, TypeError, ValueError):
        return Check(name, False, "no sector data from the dashboard (is the NiceGUI app running?)")
    return Check(name, (up if side == "CE" else down) >= minimum, f"{up} up · {down} down of {total} sectors")


def strike_dir_check(side, direction):
    """Follow the strike direction (the same rule as the dashboard's BUY badges): after the strike stepped DOWN (25900 to 25850)
    there is no CE entry until it steps up again; after a step UP there is no PE entry until it steps down. Before the first
    step of the day both sides are allowed. direction = 1 (last step up), -1 (last step down), 0 (no step yet), None (no data)."""
    name = "Strike direction: last step up (CE)" if side == "CE" else "Strike direction: last step down (PE)"
    if direction is None:
        return Check(name, False, "no strike direction from the dashboard (is the NiceGUI app running?)")
    words = {1: "last strike step was UP", -1: "last strike step was DOWN", 0: "no strike step yet today"}
    return Check(name, direction != (-1 if side == "CE" else 1), words.get(direction, str(direction)))


def oi_check(side, oi, min_diff_lakh=0):
    """Option sellers' view of the cumulative OI (ATM +- 3 strikes): more PUT OI than CALL OI means put writers
    (support) dominate -> CE entry; more CALL OI than PUT OI means call writers (resistance) dominate -> PE entry.
    The gap must be larger than min_diff_lakh lakh (0 = any gap)."""
    name = ("OI: PE OI above CE OI (put writers dominate)" if side == "CE"
            else "OI: CE OI above PE OI (call writers dominate)")
    try:
        ce, pe = float(oi["ce"]), float(oi["pe"])
    except (KeyError, TypeError, ValueError):
        return Check(name, False, "no OI data from the dashboard (is the NiceGUI app running and is OI in the feed?)")
    gap = (pe - ce) if side == "CE" else (ce - pe)
    shown = f"CE {ce / 1e5:.2f} L · PE {pe / 1e5:.2f} L · gap {gap / 1e5:+.2f} L"
    return Check(name, gap > max(0, min_diff_lakh) * 1e5, shown + (f" (needs more than {min_diff_lakh} L)" if min_diff_lakh else ""))


def market_side(snapshot, breadth_up_min=BREADTH_UP_MIN, top_stocks=0):
    """Direction of the entry.

    top_stocks > 0 (the "Top 5 stocks must agree" rule is on): the first N stocks of TOP 5 NOW decide.
    All N positive -> CE, all N negative -> PE, mixed (or a zero) -> None (wait).
    top_stocks = 0 (rule off): Top-5 impact decides (positive -> CE, negative -> PE);
    if it is exactly 0, market breadth decides."""
    if not snapshot:
        return None
    if top_stocks > 0:
        first = [float(item["pct"]) for item in (snapshot.get("top5") or [])[:top_stocks]]
        if len(first) < top_stocks:
            return None
        return "CE" if all(p > 0 for p in first) else "PE" if all(p < 0 for p in first) else None
    net = float(snapshot.get("net_impact", 0.0))
    if net != 0:
        return "CE" if net > 0 else "PE"
    return "CE" if int(snapshot.get("gainers", 0)) > breadth_up_min else "PE"


def now_seconds(moment=None):
    moment = moment or datetime.now()
    return moment.hour * 3600 + moment.minute * 60 + moment.second
