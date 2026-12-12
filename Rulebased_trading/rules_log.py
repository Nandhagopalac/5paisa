"""A plain list of every rule change saved from the Trading Rules page: when (India time), which rule, old and new value.
Kept in data/history/rules_changes.csv. Logging never stops a save."""
import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path

from Rulebased_trading.trader import HISTORY_DIR

NAME = "rules_changes.csv"
COLUMNS = ["time", "rule", "old", "new"]
INDIA = timezone(timedelta(hours=5, minutes=30))


def log(changes, directory=HISTORY_DIR, now=None):
    """changes = {rule: (old, new)}. Returns how many lines were written (0 if it could not write)."""
    try:
        now = now or datetime.now(INDIA).replace(tzinfo=None)
        path = Path(directory) / NAME
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        with open(path, "a", newline="", encoding="utf-8") as handle:
            writer = csv.writer(handle)
            if new:
                writer.writerow(COLUMNS)
            for rule, (old, value) in changes.items():
                writer.writerow([f"{now:%Y-%m-%d %H:%M:%S}", rule, old, value])
        return len(changes)
    except OSError:
        return 0


def recent(count=30, directory=HISTORY_DIR):
    """The newest `count` lines as dicts, newest first."""
    path = Path(directory) / NAME
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    return rows[::-1][:count]
