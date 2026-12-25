"""Once a day: read the Sensex weights from the web page and rewrite sensex_weights.csv (the BSE tab reads that file).

Safe by design: the file is only replaced when the page gives exactly the 30 companies we can match to NSE symbols with weights adding up
to about 100 %. Anything else (page changed, site down, a company we do not know) leaves yesterday's file alone and says why."""
import asyncio
import csv
import json
import re
import time
from datetime import date, datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
URL = "https://www.smart-investing.in/indices-bse-nse.php?index=SENSEX"
WEIGHTS_PATH = ROOT / "sensex_weights.csv"
STATE_PATH = ROOT / "data" / "history" / "sensex_weights_check.json"
SECTORS_PATH = ROOT / "nifty50_sectors.csv"
EXTRA_NAMES = {"Tata Motors Passenger Vehicles Ltd": "TMPV"}
MAX_TRIES_PER_DAY = 4
RETRY_SECONDS = 3600


def norm(name):
    text = re.sub(r"[^a-z0-9 ]", " ", str(name).lower().replace("&", " and "))
    return " ".join(w for w in text.split() if w not in ("ltd", "limited"))


def name_map(path=SECTORS_PATH):
    """{normalised company name: NSE symbol} from the NIFTY sector file (every Sensex company is in the NIFTY 50 feed)."""
    frame = pd.read_csv(path).dropna(subset=["Company Name", "Symbol"])
    found = {norm(n): s.strip() for n, s in zip(frame["Company Name"], frame["Symbol"])}
    found.update({norm(n): s for n, s in EXTRA_NAMES.items()})
    return found


def parse(html, names):
    """(rows, as_of): rows = [(symbol, company, weight)] in page order, each company once; as_of = date or None."""
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    lines = [re.sub(r"\s+", " ", re.sub(r"&amp;", "&", line)).strip() for line in re.sub(r"<[^>]+>", "\n", text).split("\n")]
    lines = [line for line in lines if line]
    rows, seen = [], set()
    for before, line in zip(lines, lines[1:]):
        found = re.fullmatch(r"(\d{1,2}(?:\.\d{1,3})?)\s*%?", line)
        symbol = names.get(norm(before)) if found else None
        if symbol and symbol not in seen:
            seen.add(symbol)
            rows.append((symbol, before, float(found.group(1))))
    stamp = re.search(r"market cap on ([A-Za-z]{3,9}) ?(\d{1,2}), ?(\d{4})", text)
    as_of = None
    if stamp:
        for fmt in ("%b %d %Y", "%B %d %Y"):
            try:
                as_of = datetime.strptime(f"{stamp.group(1)} {stamp.group(2)} {stamp.group(3)}", fmt).date()
                break
            except ValueError:
                pass
    return rows, as_of


def check(rows):
    """None when the rows are good, else the reason they are not."""
    if len(rows) != 30:
        return f"found {len(rows)} Sensex companies on the page, expected 30"
    total = sum(w for _, _, w in rows)
    if not 99.0 <= total <= 101.0:
        return f"weights add up to {total:.2f} %, expected about 100"
    return None


def write(rows, as_of, path=WEIGHTS_PATH, source="smart-investing.in (market-cap based ESTIMATE, not BSE's own free-float weights)"):
    path = Path(path)
    ordered = sorted(rows, key=lambda r: -r[2])
    temp = path.with_suffix(".tmp")
    with temp.open("w", encoding="utf-8", newline="") as handle:
        handle.write("# BSE SENSEX 30: NSE symbol, weight in percent. Updated once a day by the NiceGUI app (NiceGUI_app/sensex_update.py).\n")
        handle.write(f"# as_of: {as_of.isoformat()} | source: {source}\n")
        writer = csv.writer(handle)
        writer.writerow(["Symbol", "Weight", "Company"])
        for symbol, company, weight in ordered:
            writer.writerow([symbol, f"{weight:.2f}", company])
    try:
        temp.replace(path)
    except OSError:   # a file mounted into Docker cannot be replaced: write in place
        path.write_text(temp.read_text(encoding="utf-8"), encoding="utf-8")
        temp.unlink(missing_ok=True)


def fetch_html(url=URL):
    import requests
    response = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=20)
    response.raise_for_status()
    return response.text


def update(fetch=fetch_html, path=WEIGHTS_PATH, today=None):
    """Read the page and rewrite the file. Returns (ok, message)."""
    today = today or date.today()
    try:
        rows, as_of = parse(fetch(), name_map())
    except Exception as error:  # noqa: BLE001 - site down, no network, page unreadable
        return False, f"could not read the weights page ({error})"
    problem = check(rows)
    if problem:
        return False, problem
    write(rows, as_of or today, path)
    return True, f"Sensex weights updated (as of {(as_of or today).isoformat()})"


def _state(path=STATE_PATH):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def due(state, today, now=None):
    """True when today's update has not succeeded, fewer than MAX_TRIES_PER_DAY were made, and the last try is an hour old."""
    now = time.time() if now is None else now
    if state.get("day") != today.isoformat():
        return True
    if state.get("ok") or state.get("tries", 0) >= MAX_TRIES_PER_DAY:
        return False
    return now - state.get("at", 0) >= RETRY_SECONDS


async def daily_loop(path=STATE_PATH, run=None):
    """Started with the app: checks every 10 minutes whether today's update is due, and does it in a worker thread."""
    from nicegui import run as nicegui_run
    run = run or nicegui_run.io_bound
    await asyncio.sleep(30)
    while True:
        today = date.today()
        state = _state(path)
        if due(state, today):
            ok, message = await run(update)
            tries = (state.get("tries", 0) + 1) if state.get("day") == today.isoformat() else 1
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(json.dumps({"day": today.isoformat(), "ok": ok, "tries": tries, "at": time.time(),
                                              "message": message}), encoding="utf-8")
            print(f"[sensex weights] {message}")
        await asyncio.sleep(600)
