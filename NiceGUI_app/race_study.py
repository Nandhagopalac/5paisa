"""Which race gives the earlier / better signal?  Reads data/history/race_log.csv (written by the NiceGUI app while it records)
and, for every moment a race STARTS to say BUY CE or BUY PE, measures what the NIFTY spot did next.

    python -m NiceGUI_app.race_study            (all saved days)
    python -m NiceGUI_app.race_study --days 5   (the last 5 days)

Read the numbers with care: a few days of data are only a hint, and a signal that worked in the past is not a promise."""
import argparse
import csv
from collections import defaultdict
from pathlib import Path

from NiceGUI_app.race_log import RACE_LOG

HORIZONS = (60, 180, 300, 600)       # seconds after the signal
KINDS = (("itm", "Deep in-the-money (intrinsic)"), ("otm", "Out-of-the-money 200 pts (price)"), ("both", "Both agree"))


def seconds(text):
    h, m, s = (int(x) for x in text.split(":"))
    return h * 3600 + m * 60 + s


def load(path=RACE_LOG, days=None):
    """{day: [row, ...]} with spot as a number; rows without a spot are dropped."""
    out = defaultdict(list)
    try:
        with open(path, newline="", encoding="utf-8") as handle:
            for row in csv.DictReader(handle):
                try:
                    row["t"], row["spot"] = seconds(row["time"]), float(row["spot"])
                except (KeyError, ValueError):
                    continue
                out[row["day"]].append(row)
    except OSError:
        return {}
    keep = sorted(out)[-days:] if days else sorted(out)
    return {day: out[day] for day in keep}


def verdict(row, kind):
    if kind == "both":
        a, b = row.get("itm_verdict", ""), row.get("otm_verdict", "")
        return a if a and a == b else ""
    return row.get(f"{kind}_verdict", "")


def events(rows, kind):
    """(index, 'CE'/'PE') each time the verdict turns on or changes side."""
    out, previous = [], ""
    for index, row in enumerate(rows):
        now = verdict(row, kind)
        if now and now != previous:
            out.append((index, now))
        previous = now
    return out


def forward_move(rows, index, side, horizon):
    """Spot change after `horizon` seconds in the signal's direction (CE: up is good, PE: down is good); None without data."""
    start = rows[index]
    for row in rows[index + 1:]:
        if row["t"] - start["t"] >= horizon:
            if row["t"] - start["t"] > horizon + 30:
                return None                 # a gap in the log: do not guess
            move = row["spot"] - start["spot"]
            return move if side == "CE" else -move
    return None


def study(data):
    """{kind: {'count', horizon: (n, win_percent, average_points)}}"""
    result = {}
    for kind, _ in KINDS:
        moves = defaultdict(list)
        count = 0
        for rows in data.values():
            for index, side in events(rows, kind):
                count += 1
                for horizon in HORIZONS:
                    move = forward_move(rows, index, side, horizon)
                    if move is not None:
                        moves[horizon].append(move)
        result[kind] = {"count": count}
        for horizon in HORIZONS:
            values = moves[horizon]
            result[kind][horizon] = (len(values), (100.0 * sum(v > 0 for v in values) / len(values)) if values else 0.0,
                                     (sum(values) / len(values)) if values else 0.0)
    return result


def who_first(data, window=300):
    """When both races end up saying the same side within `window` s: how often each was first, and the average head start (s)."""
    firsts = {"itm": [], "otm": []}
    for rows in data.values():
        itm, otm = events(rows, "itm"), events(rows, "otm")
        for index, side in otm:
            later = [i for i, s in itm if s == side and 0 <= rows[i]["t"] - rows[index]["t"] <= window]
            earlier = [i for i, s in itm if s == side and 0 < rows[index]["t"] - rows[i]["t"] <= window]
            if later:
                firsts["otm"].append(rows[later[0]]["t"] - rows[index]["t"])
            elif earlier:
                firsts["itm"].append(rows[index]["t"] - rows[earlier[-1]]["t"])
    return firsts


def report(data):
    if not data:
        return "No race log yet. Run the NiceGUI app in market hours (with recording on); it writes data/history/race_log.csv."
    total = sum(len(rows) for rows in data.values())
    lines = [f"Race study: {len(data)} day(s), {total} rows ({sorted(data)[0]} to {sorted(data)[-1]})", "",
             "After a race STARTS to say BUY CE / BUY PE: did the NIFTY spot move the same way?  (win % and average points)", ""]
    result = study(data)
    head = f"{'':32}{'signals':>8}" + "".join(f"{h // 60:>3} min      " for h in HORIZONS)
    lines.append(head)
    for kind, name in KINDS:
        cells = "".join(f"{result[kind][h][1]:5.0f}% {result[kind][h][2]:+6.1f}  " for h in HORIZONS)
        lines.append(f"{name:32}{result[kind]['count']:>8}   {cells}")
    first = who_first(data)
    lines += ["", "When both end up on the same side within 5 minutes, who was first?"]
    for key, name in (("otm", "out-of-the-money first"), ("itm", "in-the-money first")):
        values = first[key]
        lines.append(f"  {name}: {len(values)} time(s)" + (f", on average {sum(values) / len(values):.0f} s earlier" if values else ""))
    lines += ["", "Few signals (under about 30) or only a few days: treat the table as a hint, not as proof."]
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--days", type=int, default=None, help="only the last N saved days")
    parser.add_argument("--file", default=str(RACE_LOG))
    args = parser.parse_args()
    print(report(load(Path(args.file), args.days)))
