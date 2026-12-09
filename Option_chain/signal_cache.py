"""The per-second signal log, read and judged incrementally.

The dashboard used to re-read the whole day's CSV and recompute every BUY / NO BUY from the first second, every
2 seconds, in two places. That grows all day (about 22,000 rows by the close). DaySignals reads only the bytes added
since the last call and applies the same rule (the functions of synthetic_future_cum_intrinsic) to the new rows only,
keeping the running state. It gives the same answers as `apply_rule`, `summarize` and `shown_rows`."""
import csv
import io
import threading

import pandas as pd

from Option_chain import synthetic_future_cum_intrinsic as ci

_NUMBERS = ("spot", "strike", "ce", "pe", "ce_intrinsic", "pe_intrinsic", "cum_ce", "cum_pe")


def _number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return 0.0 if number != number else number     # NaN counts as 0, like fillna(0.0)


class DaySignals:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self._reset()

    def _reset(self):
        self.offset, self.columns, self.rows = 0, None, []
        self.ce_signal, self.pe_signal, self.buy_rows = [], [], []
        self.trend, self.window = ci.NO_TREND, {"CE": [], "PE": []}
        self.ce_buys = self.pe_buys = self.both = 0
        self.slots = {}
        self.rule = None

    @property
    def count(self):
        return len(self.rows)

    def update(self):
        """Read what was added to the file since the last call. Returns the number of rows."""
        with self._lock:
            ci.refresh_settings()
            rule = (ci.LOOKBACK, ci.REFERENCE_ROWS, ci.STRIKE_TREND)
            if rule != self.rule:          # the signal rule changed: judge the whole day again with it
                self._reset()
                self.rule = rule
            try:
                size = self.path.stat().st_size
            except OSError:
                self._reset()
                self.rule = rule
                return 0
            if size < self.offset:         # file replaced or emptied
                self._reset()
                self.rule = rule
            if size == self.offset:
                return self.count
            with open(self.path, "rb") as handle:
                handle.seek(self.offset)
                chunk = handle.read()
            end = chunk.rfind(b"\n")
            if end < 0:                    # only a half-written line so far
                return self.count
            self.offset += end + 1
            for line in csv.reader(io.StringIO(chunk[:end + 1].decode("utf-8", "replace"))):
                self._add(line)
            return self.count

    def _add(self, line):
        if not line:
            return
        if self.columns is None:
            self.columns = [c.strip() for c in line]
            self._pos = {name: i for i, name in enumerate(self.columns)}
            return
        if len(line) > len(self.columns):  # a bad line: skipped, as pandas did
            return
        line = line + [""] * (len(self.columns) - len(line))
        get = lambda name: line[self._pos[name]] if name in self._pos else ""
        self.trend = ci.next_trend(self.trend, get("strike"))
        signals = {}
        for leg in ("CE", "PE"):
            value = _number(get(f"{leg.lower()}_intrinsic"))
            allowed = ci.strike_ok(leg, self.trend)
            signals[leg] = ci.signal(self.window[leg], value) if allowed else "NO BUY"
            self.window[leg] = ci.next_window(self.window[leg], value, allowed)
        ce, pe = signals["CE"] == "BUY", signals["PE"] == "BUY"
        self.ce_buys += ce
        self.pe_buys += pe
        self.both += ce and pe
        if ce or pe:
            self.buy_rows.append(len(self.rows))
        stamp = get("time")
        try:
            slot = f"{stamp[:2]}:{str(int(stamp[3:5]) // 30 * 30).zfill(2)}"
        except ValueError:
            slot = None
        if slot is not None:
            entry = self.slots.setdefault(slot, [0, 0, 0])
            entry[0] += ce
            entry[1] += pe
            entry[2] += 1
        self.rows.append(line)
        self.ce_signal.append(signals["CE"])
        self.pe_signal.append(signals["PE"])

    def summary(self):
        """Same content as synthetic_future_signal_history.summarize()."""
        by_slot = pd.DataFrame(
            [{"Half-hour from": k, "CALL BUY": v[0], "PUT BUY": v[1], "Seconds": v[2]}
             for k, v in sorted(self.slots.items())],
            columns=["Half-hour from", "CALL BUY", "PUT BUY", "Seconds"])
        return {"seconds": self.count, "ce_buys": int(self.ce_buys), "pe_buys": int(self.pe_buys),
                "both": int(self.both), "by_slot": by_slot}

    def newest(self, limit=None, buy_only=False):
        """The newest rows first (at most `limit`; all when None), as a frame with the recomputed signals.
        buy_only keeps only rows where CE or PE is BUY, filtered before the limit (like shown_rows)."""
        wanted = self.buy_rows if buy_only else range(self.count)
        if limit is not None:
            wanted = wanted[-limit:] if limit > 0 else []
        index = list(wanted)[::-1]
        data = []
        for i in index:
            row = list(self.rows[i])
            for name, values in (("ce_signal", self.ce_signal), ("pe_signal", self.pe_signal)):
                if name in self._pos:
                    row[self._pos[name]] = values[i]
            data.append(row)
        frame = pd.DataFrame(data, columns=self.columns or ci.LOG_COLUMNS)
        for name in _NUMBERS:
            if name in frame:
                frame[name] = pd.to_numeric(frame[name], errors="coerce")
        return frame


_days = {}
_days_lock = threading.Lock()


def get(day):
    """The up-to-date DaySignals of one day (a YYYY-MM-DD string); shared by every part of the page."""
    path = ci.log_path(day)
    with _days_lock:
        found = _days.get(path)
        if found is None:
            found = _days[path] = DaySignals(path)
    found.update()
    return found
