"""Today's lowest / highest CE and PE intrinsic value per strike, read from the one-line-per-second signal log.

Pure file reading (no Streamlit), so the trader can use it too. Zeros (that leg is not in the money) are left out.
"""
import csv
import os


def add_row(found, row):
    """Fold one log row (a dict with time, strike, ce_intrinsic, pe_intrinsic) into `found`."""
    try:
        strike, when = float(row["strike"]), row["time"]
        values = {leg: float(row[f"{leg}_intrinsic"]) for leg in ("ce", "pe")}
    except (KeyError, TypeError, ValueError):
        return                                   # a half-written or damaged line
    entry = found.setdefault(strike, {"ce": None, "pe": None, "first": when, "last": when})
    entry["last"] = when
    for leg, value in values.items():
        if value <= 0:
            continue
        if entry[leg] is None:
            entry[leg] = {"min": (value, when), "max": (value, when)}
        # strict comparisons: a repeated high or low keeps the FIRST time it was reached
        elif value < entry[leg]["min"][0]:
            entry[leg]["min"] = (value, when)
        elif value > entry[leg]["max"][0]:
            entry[leg]["max"] = (value, when)


def strike_ranges(path):
    """{strike: {"ce": {"min": (v, t), "max": (v, t)} or None, "pe": ..., "first": t, "last": t}} for a whole log."""
    found = {}
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                add_row(found, row)
    except OSError:
        pass
    return found


class DayRanges:
    """The same result, kept up to date by reading only the lines added since the last call (fast enough to
    call every second, or on a key press)."""

    def __init__(self, path):
        self.path = path
        self.found, self._offset, self._header, self._tail = {}, 0, None, b""

    def update(self):
        try:
            size = os.path.getsize(self.path)
            if size < self._offset:                      # the file was replaced: start again
                self.found, self._offset, self._header, self._tail = {}, 0, None, b""
            with open(self.path, "rb") as handle:
                handle.seek(self._offset)
                data = self._tail + handle.read()
                self._offset = handle.tell()
        except OSError:
            return self.found
        lines = data.split(b"\n")
        self._tail = lines.pop()                          # an unfinished last line waits for the next call
        for raw in lines:
            parts = next(csv.reader([raw.decode("utf-8", "ignore").rstrip("\r")]), [])
            if not parts:
                continue
            if self._header is None:
                self._header = parts
                continue
            if len(parts) == len(self._header):
                add_row(self.found, dict(zip(self._header, parts)))
        return self.found


def median_status(entry, now):
    """(median, text) for one leg: the middle of today's MIN and MAX, and where the current value sits.

    Text is "above median", "below median" or "at median". The live value counts as part of the range.
    Returns None when there is nothing to work with.
    """
    lows = ([entry["min"][0]] if entry else []) + ([now] if now else [])
    highs = ([entry["max"][0]] if entry else []) + ([now] if now else [])
    if not lows:
        return None
    low, high = min(lows), max(highs)
    middle = round((low + high) / 2, 2)
    if not now:
        return middle, ""
    gap = round(now - middle, 2)
    return middle, "above median" if gap > 0 else "below median" if gap < 0 else "at median"
