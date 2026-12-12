"""Closing prices of the stocks from 5paisa's daily candles.

After market hours 5paisa's quote call can keep returning a price from some earlier moment (it is only refreshed while somebody is
streaming that stock), so the page showed an old early-session price. The daily candle is the real close: the last candle is the
latest session's close, the one before it is the previous close (the Chg% base)."""
import time
from datetime import timedelta

DAYS_BACK = 12


def last_two_closes(client, code, today):
    """(date, close, previous close) from the last two daily candles of one stock, or None."""
    frame = client.historical_data("N", "C", int(code), "1d", f"{today - timedelta(days=DAYS_BACK)}", f"{today}")
    if frame is None or len(frame) == 0:
        return None
    rows = []
    for _, row in frame.iterrows():
        try:
            close = float(row["Close"])
        except (KeyError, TypeError, ValueError):
            continue
        if close > 0:
            rows.append((str(row["Datetime"])[:10], close))
    rows = sorted(dict(rows).items())          # one candle per day, oldest first
    if len(rows) < 2:
        return None
    return rows[-1][0], rows[-1][1], rows[-2][1]


def fetch_closes(client, codes, today, pause=0.25, stop=None):
    """{code: {"LastRate": close, "PClose": previous close}} and the date of the newest candle. Slow on purpose (one call per stock)."""
    quotes, newest = {}, ""
    for code in codes:
        if stop is not None and stop.is_set():
            break
        try:
            found = last_two_closes(client, code, today)
        except Exception:   # one stock failing must not stop the rest
            found = None
        if found:
            day, close, previous = found
            quotes[int(code)] = {"LastRate": close, "PClose": previous}
            newest = max(newest, day)
        time.sleep(pause)
    return quotes, newest
