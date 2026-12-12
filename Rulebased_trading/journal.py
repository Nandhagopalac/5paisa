"""Trading journal: one row per order, kept forever in a local SQLite file (data/history/journal.sqlite).

Every order the traders log (sent, failed, skipped, cancelled, paper) is also added here, with the date and time,
the contract, the spot and the rule checks that were true at that moment. Rows are only ever added; the only things
changed later are the exit / profit and loss fields (filled from 5paisa or typed by you) and your notes.
Nothing here can stop an order: a journal error is printed and ignored.
"""
import json
import sqlite3
from datetime import datetime
from pathlib import Path

DB_NAME = "journal.sqlite"
COLUMNS = ["id", "date", "time", "side", "strike", "points_itm", "spot", "expiry", "scrip_code", "qty", "lots",
           "product", "mode", "broker_order_id", "result", "context", "entry_price", "exit_time", "exit_price",
           "closed_qty", "pnl", "open_pnl", "note", "synced_at", "created_at"]
SCHEMA = """
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL, time TEXT NOT NULL, side TEXT, strike REAL, points_itm TEXT, spot REAL, expiry TEXT,
    scrip_code TEXT, qty INTEGER, lots INTEGER, product TEXT, mode TEXT, broker_order_id TEXT, result TEXT,
    context TEXT,
    entry_price REAL, exit_time TEXT, exit_price REAL, closed_qty INTEGER DEFAULT 0, pnl REAL, open_pnl REAL,
    note TEXT DEFAULT '', synced_at TEXT, created_at TEXT NOT NULL,
    UNIQUE (date, time, side, strike, result, broker_order_id)
)"""


def db_path(directory):
    return Path(directory) / DB_NAME


def connect(directory):
    path = db_path(directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    return conn


def _number(value, kind=float):
    try:
        return kind(float(value))
    except (TypeError, ValueError):
        return None


def add(record, directory, context=None):
    """Add one order. Returns the new row id, or None when the same order is already there."""
    row = {key: record.get(key, "") for key in COLUMNS if key not in ("id", "context")}
    conn = connect(directory)
    try:
        with conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO trades (date,time,side,strike,points_itm,spot,expiry,scrip_code,qty,lots,"
                "product,mode,broker_order_id,result,context,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (str(row["date"]), str(row["time"]), str(row["side"]), _number(row["strike"]), str(row["points_itm"]),
                 _number(row["spot"]), str(row["expiry"]), str(row["scrip_code"]), _number(row["qty"], int),
                 _number(row["lots"], int), str(row["product"]), str(row["mode"]), str(row["broker_order_id"] or ""),
                 str(row["result"]), json.dumps(context, default=str) if context else None,
                 datetime.now().isoformat(timespec="seconds")))
        return cursor.lastrowid if cursor.rowcount else None
    finally:
        conn.close()


def record(rec, directory, context=None):
    """Journal one order; never raises (the order must not depend on the journal)."""
    try:
        return add(rec, directory, context)
    except Exception as error:  # noqa: BLE001 - a journal problem must never stop trading
        print(f"   (journal not saved: {error})")
        return None


def import_csv(directory, csv_name="rule_trades.csv"):
    """Add the orders of the older rule_trades.csv that are not in the journal yet. Returns how many were added."""
    import csv
    path = Path(directory) / csv_name
    if not path.exists():
        return 0
    added = 0
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row.get("date") and row.get("time") and add(row, directory) is not None:
                added += 1
    return added


def trades(directory, day_from=None, day_to=None, include=("sent", "failed", "paper", "skipped", "cancelled")):
    """Journal rows, newest first. `include` filters on the first word of the result."""
    conn = connect(directory)
    try:
        sql, args = "SELECT * FROM trades WHERE 1=1", []
        if day_from:
            sql += " AND date >= ?"
            args.append(day_from)
        if day_to:
            sql += " AND date <= ?"
            args.append(day_to)
        rows = [dict(r) for r in conn.execute(sql + " ORDER BY date DESC, time DESC, id DESC", args)]
    finally:
        conn.close()
    return [r for r in rows if str(r["result"]).split(":")[0] in include]


def set_note(directory, trade_id, note):
    conn = connect(directory)
    try:
        with conn:
            conn.execute("UPDATE trades SET note=? WHERE id=?", (str(note)[:2000], int(trade_id)))
    finally:
        conn.close()


def set_exit(directory, trade_id, exit_price, exit_time="", closed_qty=None):
    """Type the exit yourself: the profit is worked out from the saved entry price."""
    conn = connect(directory)
    try:
        with conn:
            row = conn.execute("SELECT qty, entry_price FROM trades WHERE id=?", (int(trade_id),)).fetchone()
            if row is None:
                return
            qty = closed_qty or row["qty"]
            pnl = (float(exit_price) - row["entry_price"]) * qty if row["entry_price"] is not None else None
            conn.execute("UPDATE trades SET exit_price=?, exit_time=?, closed_qty=?, pnl=?, open_pnl=NULL WHERE id=?",
                         (float(exit_price), exit_time, qty, pnl, int(trade_id)))
    finally:
        conn.close()


def _first(row, *names):
    for name in names:
        value = row.get(name)
        if value not in (None, ""):
            return _number(value)
    return None


def apply_positions(directory, positions, now=None):
    """Fill entry price, exit price and profit/loss of real (LIVE, sent) orders from 5paisa's position list.

    Rows with a final exit (closed quantity = quantity) are never touched again. Several entries on one contract
    share the position's average buy price; sold quantity is given to the earliest entries first."""
    now = (now or datetime.now()).isoformat(timespec="seconds")
    by_code = {str(p.get("ScripCode")): p for p in positions if isinstance(p, dict)}
    conn = connect(directory)
    updated = 0
    try:
        with conn:
            rows = conn.execute("SELECT * FROM trades WHERE mode='LIVE' AND result='sent' AND scrip_code != '' "
                                "ORDER BY date, time, id").fetchall()
            sold_left = {}
            for row in rows:
                position = by_code.get(row["scrip_code"])
                if position is None or (row["closed_qty"] or 0) >= (row["qty"] or 0) > 0:
                    continue
                buy = _first(position, "BuyAvgRate")
                sell = _first(position, "SellAvgRate")
                ltp = _first(position, "LTP")
                sold = sold_left.setdefault(row["scrip_code"], int(_first(position, "SellQty") or 0))
                done = min(row["qty"], sold)
                sold_left[row["scrip_code"]] = sold - done
                entry = buy if buy else row["entry_price"]
                pnl = (sell - entry) * done if (entry and sell and done) else None
                open_qty = row["qty"] - done
                open_pnl = (ltp - entry) * open_qty if (entry and ltp and open_qty > 0) else None
                conn.execute("UPDATE trades SET entry_price=?, exit_price=?, closed_qty=?, pnl=?, open_pnl=?, "
                             "synced_at=? WHERE id=?", (entry, sell if done else None, done, pnl, open_pnl, now, row["id"]))
                updated += 1
    finally:
        conn.close()
    return updated


def context_of(row):
    """The saved context of a journal row as a dict ({} when none)."""
    try:
        return json.loads(row.get("context") or "{}") or {}
    except ValueError:
        return {}


def status_of(row):
    """open / partly closed / closed / not filled, for the tab."""
    if row["result"] != "sent":
        return str(row["result"]).split(":")[0]
    done, qty = row.get("closed_qty") or 0, row.get("qty") or 0
    return "closed" if qty and done >= qty else ("partly closed" if done else "open")


def summary(rows):
    """Totals over sent orders: count, closed profit/loss, open profit/loss, wins, losses."""
    sent = [r for r in rows if r["result"] == "sent"]
    closed = [r for r in sent if r.get("pnl") is not None]
    return {"orders": len(sent), "pnl": sum(r["pnl"] for r in closed),
            "open_pnl": sum(r["open_pnl"] or 0 for r in sent),
            "wins": sum(1 for r in closed if r["pnl"] > 0), "losses": sum(1 for r in closed if r["pnl"] < 0)}


def sync_from_broker(directory, config_path=None):
    """Read 5paisa's positions with the saved login token and update the journal. Returns rows updated.

    It never starts a login: if the saved token is missing or expired it raises, saying what to do."""
    import configparser
    import sys
    root = Path(__file__).resolve().parents[1]
    sys.path.append(str(root / "Order" / "market"))
    from py5paisa import FivePaisaClient
    from Rulebased_trading.fast_order import _load_script
    script = _load_script()
    parser = configparser.ConfigParser(interpolation=None)
    if not parser.read(config_path or root / "config.ini") or not parser.has_section("5paise_login"):
        raise RuntimeError("cannot read config.ini")
    s = parser["5paise_login"]
    token = s.get("access_token", "").strip()
    if not script.token_valid(token):
        raise RuntimeError("the saved 5paisa login has expired: log in once (any order script), then try again")
    client = FivePaisaClient(cred={k: s[k].strip() for k in ("APP_NAME", "APP_SOURCE", "USER_ID", "PASSWORD",
                                                           "USER_KEY", "ENCRYPTION_KEY")})
    client.set_access_token(token, s["CLIENT_CODE"].strip())
    positions = client.positions()
    if not isinstance(positions, list):
        raise RuntimeError("5paisa did not return a position list")
    return apply_positions(directory, positions)


if __name__ == "__main__":
    from Rulebased_trading.trader import HISTORY_DIR
    print(f"imported {import_csv(HISTORY_DIR)} older orders; updated {sync_from_broker(HISTORY_DIR)} from 5paisa")
