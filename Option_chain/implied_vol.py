"""Implied volatility of a NIFTY option from its price (Black-76, forward = the synthetic future).

NIFTY options are European and priced off the future, so the forward is the synthetic future of the strike
(strike + CE - PE), which needs no guess of dividends or the interest rate beyond discounting. Time runs to
15:30 IST on the expiry date. Returns a percent (e.g. 11.4) or None when no volatility fits the price
(price at or below intrinsic value, no time left, bad input)."""
from datetime import datetime, time as dtime, timedelta, timezone
from math import erf, exp, log, sqrt

RATE = 0.065                          # annual risk-free rate used for discounting
DIVIDEND_YIELD = 0.012                # NIFTY's yearly dividend yield (about 1.2%), used for the spot-based forward
EXPIRY_TIME = dtime(15, 30)
INDIA_TIME = timezone(timedelta(hours=5, minutes=30))
YEAR_SECONDS = 365 * 24 * 3600


def _cdf(x):
    return 0.5 * (1.0 + erf(x / sqrt(2.0)))


def black76(forward, strike, years, vol, is_call, rate=RATE):
    discount = exp(-rate * years)
    if vol <= 0 or years <= 0:
        return discount * max(forward - strike if is_call else strike - forward, 0.0)
    spread = vol * sqrt(years)
    d1 = (log(forward / strike) + 0.5 * spread * spread) / spread
    d2 = d1 - spread
    if is_call:
        return discount * (forward * _cdf(d1) - strike * _cdf(d2))
    return discount * (strike * _cdf(-d2) - forward * _cdf(-d1))


def years_to_expiry(expiry, now=None):
    """Years from now to 15:30 IST on the expiry date (a date, or text like 2026-12-08)."""
    now = now or datetime.now(INDIA_TIME)
    if isinstance(expiry, str):
        expiry = datetime.fromisoformat(expiry[:10]).date()
    end = datetime.combine(expiry, EXPIRY_TIME, tzinfo=INDIA_TIME)
    return max((end - now).total_seconds(), 0.0) / YEAR_SECONDS


def implied_vol(price, forward, strike, years, is_call, rate=RATE):
    """Volatility in percent that makes Black-76 equal `price`, or None."""
    try:
        price, forward, strike = float(price), float(forward), float(strike)
    except (TypeError, ValueError):
        return None
    if price <= 0 or forward <= 0 or strike <= 0 or years <= 0:
        return None
    low, high = 1e-4, 5.0
    if not black76(forward, strike, years, low, is_call, rate) < price < black76(forward, strike, years, high, is_call, rate):
        return None
    for _ in range(80):
        middle = (low + high) / 2
        if black76(forward, strike, years, middle, is_call, rate) < price:
            low = middle
        else:
            high = middle
    return round((low + high) / 2 * 100, 2)


def strike_ivs(strike, ce, pe, expiry, now=None, spot=None):
    """(CE IV %, PE IV %) of one strike.

    With the NIFTY spot the forward comes from the market, spot * e^((rate - dividend yield) * time), so CE and PE
    get their own IV (they differ when the options' own forward, strike + CE - PE, differs from it).
    Without a spot the synthetic future strike + CE - PE is the forward and both legs give the same IV."""
    years = years_to_expiry(expiry, now)
    try:
        forward = float(spot) * exp((RATE - DIVIDEND_YIELD) * years) if spot else None
    except (TypeError, ValueError):
        forward = None
    if not forward or forward <= 0:
        forward = float(strike) + float(ce) - float(pe)
    return (implied_vol(ce, forward, strike, years, True), implied_vol(pe, forward, strike, years, False))


def reading_ivs(reading):
    """(CE IV %, PE IV %) of one saved 5-minute reading: a dict with recorded_at (IST text or datetime),
    expiry, spot, strike, ce and pe. (None, None) if anything is missing or unusable."""
    try:
        moment = reading["recorded_at"]
        if isinstance(moment, str):
            moment = datetime.fromisoformat(moment)
        moment = moment.replace(tzinfo=INDIA_TIME) if moment.tzinfo is None else moment
        return strike_ivs(float(reading["strike"]), float(reading["ce"]), float(reading["pe"]),
                          reading["expiry"], moment, spot=float(reading["spot"]))
    except (KeyError, TypeError, ValueError):
        return None, None


def explain_change(before, after):
    """Why the average IV moved between two saved readings (dicts as for reading_ivs).

    The move is split in three steps that add up to the total:
      time      = same prices and spot, only the clock moved on (less time left)
      spot      = same prices, the spot (so the forward) also moved
      repricing = the option prices themselves changed (the market paid more or less)
    Returns None when either reading has no IV. If the ATM strike or expiry changed the split would compare
    different options, so only the total is given (steps are None)."""
    ivs_before, ivs_after = reading_ivs(before), reading_ivs(after)
    if None in ivs_before or None in ivs_after:
        return None
    total = (sum(ivs_after) - sum(ivs_before)) / 2
    result = {"iv_before": sum(ivs_before) / 2, "iv_after": sum(ivs_after) / 2, "total": total,
              "time": None, "spot": None, "repricing": None}
    if float(before["strike"]) != float(after["strike"]) or str(before["expiry"]) != str(after["expiry"]):
        return result
    try:
        def moment(row):
            value = row["recorded_at"]
            value = datetime.fromisoformat(value) if isinstance(value, str) else value
            return value.replace(tzinfo=INDIA_TIME) if value.tzinfo is None else value
        strike, ce, pe = float(before["strike"]), float(before["ce"]), float(before["pe"])
        old_time, new_time = moment(before), moment(after)
        old_spot, new_spot = float(before["spot"]), float(after["spot"])
        after_time = strike_ivs(strike, ce, pe, before["expiry"], new_time, old_spot)
        after_spot = strike_ivs(strike, ce, pe, before["expiry"], new_time, new_spot)
    except (KeyError, TypeError, ValueError):
        return result
    if None in after_time or None in after_spot:
        return result
    result["time"] = (sum(after_time) - sum(ivs_before)) / 2
    result["spot"] = (sum(after_spot) - sum(after_time)) / 2
    result["repricing"] = (sum(ivs_after) - sum(after_spot)) / 2
    return result
