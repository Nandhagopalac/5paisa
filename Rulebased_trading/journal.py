"""Trading journal: one row per order, kept forever in a local SQLite file (data/history/journal.sqlite).

Every order the traders log (sent, failed, skipped, cancelled, paper) is also added here, with the date and time,
the contract, the spot and the rule checks that were true at that moment. Rows are only ever added; the only things
changed later are the exit / profit and loss fields (filled from 5paisa or typed by you) and your notes.
Nothing here can stop an order: a journal error is printed and ignored.
"""
import csv
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

DB_NAME = "journal.sqlite"
BROKER = "5paisa"   # the broker of the orders this program writes; kite/nifty/auto.py sets it to "Zerodha"
INDIA = timezone(timedelta(hours=5, minutes=30))
COLUMNS = ["id", "date", "time", "side", "strike", "points_itm", "spot", "expiry", "scrip_code", "qty", "lots",
           "product", "mode", "broker_order_id", "result", "context", "entry_price", "exit_time", "exit_price",
           "closed_qty", "pnl", "open_pnl", "note", "synced_at", "created_at", "broker_status", "broker_reason", "fill_time", "broker"]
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


def now_ist():
    """The current India time (naive), whatever the time zone of this computer is."""
    return datetime.now(INDIA).replace(tzinfo=None)


def db_path(directory):
    return Path(directory) / DB_NAME


def connect(directory):
    path = db_path(directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=5)
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    have = {r["name"] for r in conn.execute("PRAGMA table_info(trades)")}
    for name in ("broker_status", "broker_reason", "fill_time", "broker"):   # added later: older journal files get them here
        if name not in have:
            conn.execute(f"ALTER TABLE trades ADD COLUMN {name} TEXT")
    return conn


def _number(value, kind=float):
    try:
        return kind(float(value))
    except (TypeError, ValueError):
        return None


def add(record, directory, context=None):
    """Add one order. Returns the new row id, or None when the same order is already there."""
    row = {key: record.get(key, "") for key in COLUMNS if key not in ("id", "context", "broker")}
    conn = connect(directory)
    try:
        with conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO trades (date,time,side,strike,points_itm,spot,expiry,scrip_code,qty,lots,"
                "product,mode,broker_order_id,result,context,created_at,broker) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (str(row["date"]), str(row["time"]), str(row["side"]), _number(row["strike"]), str(row["points_itm"]),
                 _number(row["spot"]), str(row["expiry"]), str(row["scrip_code"]), _number(row["qty"], int),
                 _number(row["lots"], int), str(row["product"]), str(row["mode"]), str(row["broker_order_id"] or ""),
                 str(row["result"]), json.dumps(context, default=str) if context else None,
                 now_ist().isoformat(timespec="seconds"), str(record.get("broker") or BROKER)))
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


SCRIP_MASTER = Path(__file__).resolve().parents[1] / "scrip_master.csv"


def contracts_for(codes, master=None):
    """{scrip code: (side, strike, expiry 'YYYY-MM-DD')} for the NIFTY-style option contracts among `codes`, read from scrip_master.csv."""
    wanted = {str(code).strip() for code in codes if str(code).strip()}
    found = {}
    if not wanted:
        return found
    try:
        with open(master or SCRIP_MASTER, newline="", encoding="utf-8", errors="ignore") as handle:
            for row in csv.DictReader(handle):
                code = str(row.get("ScripCode", "")).strip()
                if code in wanted and str(row.get("ScripType", "")).upper() in ("CE", "PE"):
                    try:
                        strike = float(row.get("StrikeRate") or 0) or None
                    except ValueError:
                        strike = None
                    expiry = str(row.get("Expiry", ""))[:10]
                    try:
                        expiry = datetime.strptime(expiry, "%Y-%m-%d").strftime("%Y-%m-%d")
                    except ValueError:
                        try:
                            expiry = datetime.fromisoformat(str(row.get("Expiry", "")).strip()).strftime("%Y-%m-%d")
                        except ValueError:
                            pass
                    found[code] = (str(row["ScripType"]).upper(), strike, expiry)
                    if len(found) == len(wanted):
                        break
    except OSError:
        pass
    return found


def fill_contracts(directory, master=None):
    """Orders from a script have only a scrip code: write the side, strike and expiry on every row that lacks them.
    Returns how many rows were completed. Never raises."""
    try:
        conn = connect(directory)
        try:
            missing = conn.execute("SELECT id, scrip_code, expiry FROM trades WHERE scrip_code != '' AND "
                                   "(side IS NULL OR side = '' OR strike IS NULL)").fetchall()
            if not missing:
                return 0
            known = contracts_for([r["scrip_code"] for r in missing], master)
            done = 0
            with conn:
                for row in missing:
                    hit = known.get(str(row["scrip_code"]).strip())
                    if hit:
                        conn.execute("UPDATE trades SET side=?, strike=?, expiry=COALESCE(NULLIF(expiry,''), ?) WHERE id=?",
                                     (hit[0], hit[1], hit[2], row["id"]))
                        done += 1
            return done
        finally:
            conn.close()
    except Exception:  # noqa: BLE001  - the journal must never stop anything
        return 0


def trades(directory, day_from=None, day_to=None, include=("sent", "failed", "paper", "skipped", "cancelled")):
    """Journal rows, newest first. `include` filters on the first word of the result."""
    fill_contracts(directory)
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


def file_info(directory):
    """(file size in bytes, number of rows, oldest date) for the tab."""
    path = db_path(directory)
    if not path.exists():
        return 0, 0, ""
    conn = connect(directory)
    try:
        count, first = conn.execute("SELECT COUNT(*), MIN(date) FROM trades").fetchone()
    finally:
        conn.close()
    return path.stat().st_size, count, first or ""


def backup_today(directory, keep=60):
    """Copy the journal once a day to journal_backups/journal_YYYY-MM-DD.sqlite and keep the newest `keep` copies."""
    path = db_path(directory)
    if not path.exists():
        return None
    folder = Path(directory) / "journal_backups"
    folder.mkdir(exist_ok=True)
    target = folder / f"journal_{now_ist():%Y-%m-%d}.sqlite"
    if not target.exists():
        src, dst = sqlite3.connect(path), sqlite3.connect(target)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        for old in sorted(folder.glob("journal_*.sqlite"))[:-keep]:
            old.unlink()
    return target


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


def apply_positions(directory, positions, now=None, broker="5paisa"):
    """Fill entry price, exit price and profit/loss of real (LIVE, sent) orders from 5paisa's position list.

    Rows with a final exit (closed quantity = quantity) are never touched again. Several entries on one contract
    share the position's average buy price; sold quantity is given to the earliest entries first."""
    now = (now or now_ist()).isoformat(timespec="seconds")
    by_code = {str(p.get("ScripCode")): p for p in positions if isinstance(p, dict)}
    conn = connect(directory)
    updated = 0
    try:
        with conn:
            rows = conn.execute("SELECT * FROM trades WHERE mode='LIVE' AND result='sent' AND scrip_code != '' "
                                "AND COALESCE(NULLIF(broker,''),'5paisa')=? ORDER BY date, time, id", (broker,)).fetchall()
            sold_left = {}
            for row in rows:
                position = by_code.get(row["scrip_code"])
                if position is None or (row["closed_qty"] or 0) >= (row["qty"] or 0) > 0:
                    continue
                if broker_state(dict(row)) in ("rejected", "cancelled"):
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


def broker_of(row):
    """Which broker took the order: '5paisa' (also for rows saved before this column existed) or 'Zerodha'."""
    return str(row.get("broker") or "5paisa") if hasattr(row, "get") else str(row["broker"] or "5paisa")


def context_of(row):
    """The saved context of a journal row as a dict ({} when none)."""
    try:
        return json.loads(row.get("context") or "{}") or {}
    except ValueError:
        return {}


def broker_state(row):
    """What 5paisa says about the order: rejected / executed / pending / cancelled, or '' when not read yet."""
    text = str(row.get("broker_status") or "").lower()
    if not text:
        return ""
    for word, state in (("reject", "rejected"), ("cancel", "cancelled"), ("fully executed", "executed"),
                        ("executed", "executed"), ("complete", "executed"), ("pending", "pending")):
        if word in text:
            return state
    return text


KINDS = {"rule-auto": "Rule-based · automatic", "rule-key": "Rule-based · key press",
         "manual-script": "MANUAL · script (not rules)", "manual-other": "MANUAL · app/other (not rules)",
         "unknown": "Unknown (no record)"}


def kind_of(row):
    """Who made the entry: rule-auto, rule-key, manual-script, manual-other or unknown (older rows are worked out)."""
    ctx = context_of(row)
    kind = ctx.get("kind")
    if kind in KINDS:
        return kind
    source = str(ctx.get("source") or "")
    if source == "automatic":
        return "rule-auto"
    if source == "manual script":
        return "manual-script"
    if source == "5paisa order book":
        return "manual-other"
    return "rule-key" if ctx.get("checks") else "unknown"


def is_rule(row):
    return kind_of(row).startswith("rule")


def status_of(row):
    """What the tab shows: 5paisa's answer when known, else that the order was only handed to the API."""
    if row["result"] != "sent":
        return str(row["result"]).split(":")[0]
    state = broker_state(row)
    if state in ("rejected", "cancelled", "pending"):
        return state
    done, qty = row.get("closed_qty") or 0, row.get("qty") or 0
    if qty and done >= qty:
        return "closed"
    if done:
        return "partly closed"
    return "open" if state else f"sent to API ({broker_of(row)} answer not read yet)"


def summary(rows):
    """Totals over sent orders: count, closed profit/loss, open profit/loss, wins, losses."""
    sent = [r for r in rows if r["result"] == "sent" and broker_state(r) not in ("rejected", "cancelled")]
    closed = [r for r in sent if r.get("pnl") is not None]
    return {"orders": len(sent), "rejected": sum(1 for r in rows if broker_state(r) == "rejected"),
            "failed": sum(1 for r in rows if str(r["result"]).startswith("failed")), "pnl": sum(r["pnl"] for r in closed),
            "open_pnl": sum(r["open_pnl"] or 0 for r in sent),
            "wins": sum(1 for r in closed if r["pnl"] > 0), "losses": sum(1 for r in closed if r["pnl"] < 0)}


def parse_contract(name):
    """('CE'|'PE', strike) from a scrip name like 'NIFTY 15 Dec 2026 PE 26700.00', else ('', None)."""
    import re
    found = re.search(r"\b(CE|PE)\s+([\d.]+)", str(name or "").upper())
    return (found.group(1), float(found.group(2))) if found else ("", None)


def _broker_id(order):
    return str(order.get("BrokerOrderId") or order.get("BrokerOrderID") or "").strip()


def _reason(order):
    for key in ("Reason", "RMSReason", "RejectionReason", "ExchRejectReason", "Remark", "Message"):
        if str(order.get(key) or "").strip():
            return str(order[key]).strip()
    return ""


def _order_time(order, now):
    """When 5paisa says the order was made, as India time (IST).

    In the order book, /Date(ms)/ holds the India clock time written as if it were UTC (an order made at 15:36 India
    time shows 21:06 if it is wrongly converted again), so it is read as is. If that would be in the future, the value
    must be real UTC and is converted to India time. Plain 'YYYY-MM-DD HH:MM:SS' text is already India time."""
    import re
    for key in ("ExchOrderTime", "OrderDateTime", "ReqTime", "Time", "BrokerOrderTime"):
        text = str(order.get(key) or "")
        found = re.search(r"/Date\((\d+)", text)
        if found:
            try:
                ms = int(found.group(1)) // 1000
                wall = datetime.fromtimestamp(ms, tz=timezone.utc).replace(tzinfo=None)
                true_utc = datetime.fromtimestamp(ms, tz=INDIA).replace(tzinfo=None)
            except (OverflowError, ValueError, OSError):
                continue
            return wall if wall <= now + timedelta(minutes=2) else true_utc
        plain = re.match(r"(\d{4}-\d{2}-\d{2})[ T](\d{2}:\d{2}:\d{2})", text)
        if plain:
            return datetime.strptime(" ".join(plain.groups()), "%Y-%m-%d %H:%M:%S")
    return now


def _times_from_book(conn, row_id, order, orders, now):
    """Write when the BUY was executed (fill_time) and when the latest executed SELL on the same contract happened
    (exit_time), both as 'YYYY-MM-DD HH:MM:SS' India time. A time typed by hand is kept."""
    status = str(order.get("OrderStatus") or "").lower()
    if "reject" in status or "cancel" in status or not ("execut" in status or "complete" in status):
        return
    row = conn.execute("SELECT fill_time, exit_time, scrip_code FROM trades WHERE id=?", (row_id,)).fetchone()
    filled = _order_time(order, now)
    if not row["fill_time"]:
        conn.execute("UPDATE trades SET fill_time=? WHERE id=?", (f"{filled:%Y-%m-%d %H:%M:%S}", row_id))
    code = str(order.get("ScripCode") or row["scrip_code"] or "")
    latest = None
    for other in orders:
        if not isinstance(other, dict) or str(other.get("ScripCode") or "") != code or not code:
            continue
        if str(other.get("BuySell") or "").upper() not in ("S", "SELL"):
            continue
        text = str(other.get("OrderStatus") or "").lower()
        if "reject" in text or "cancel" in text or not ("execut" in text or "complete" in text):
            continue
        moment = _order_time(other, now)
        if moment.date() == filled.date() and moment >= filled and (latest is None or moment > latest):
            latest = moment
    if latest is not None:
        old = row["exit_time"] or ""
        new = f"{latest:%Y-%m-%d %H:%M:%S}"
        if not old or (len(old) == 19 and old < new):
            conn.execute("UPDATE trades SET exit_time=? WHERE id=?", (new, row_id))


def apply_order_book(directory, orders, now=None):
    """Write 5paisa's answer (executed / rejected / pending, and the reason) on every journal order, and add the BUY
    F&O orders that 5paisa has but the journal does not (placed by hand, by a script or from another app).
    Returns (updated, added)."""
    now = now or now_ist()
    book = {_broker_id(o): o for o in orders if isinstance(o, dict) and _broker_id(o)}
    conn = connect(directory)
    updated = 0
    try:
        with conn:
            for row in conn.execute("SELECT id, broker_order_id FROM trades WHERE broker_order_id != '' "
                                    "AND COALESCE(NULLIF(broker,''),'5paisa')='5paisa'").fetchall():
                order = book.get(row["broker_order_id"])
                if order is None:
                    continue
                fixed = conn.execute("SELECT context FROM trades WHERE id=?", (row["id"],)).fetchone()["context"] or ""
                if '"5paisa order book"' in fixed:   # imported from the book: take the time from the book again
                    moment = _order_time(order, now)
                    conn.execute("UPDATE trades SET date=?, time=? WHERE id=?",
                                 (f"{moment:%Y-%m-%d}", f"{moment:%H:%M:%S}", row["id"]))
                status = str(order.get("OrderStatus") or "")
                price = _first(order, "AvgRate", "AveragePrice", "AvgPrice")
                side, strike = parse_contract(order.get("ScripName"))
                conn.execute("UPDATE trades SET broker_status=?, broker_reason=?, synced_at=?, "
                             "entry_price=COALESCE(?, entry_price), side=COALESCE(NULLIF(side,''), ?), "
                             "strike=COALESCE(strike, ?) WHERE id=?",
                             (status, _reason(order), now.isoformat(timespec="seconds"),
                              price if (price and "reject" not in status.lower()) else None, side or None, strike,
                              row["id"]))
                updated += 1
                _times_from_book(conn, row["id"], order, orders, now)
            known = {r[0] for r in conn.execute("SELECT broker_order_id FROM trades WHERE broker_order_id != ''")}
    finally:
        conn.close()
    added = 0
    for bid, order in book.items():
        if bid in known or str(order.get("BuySell") or "").upper() not in ("B", "BUY"):
            continue
        if str(order.get("ExchType") or "D").upper() != "D":
            continue
        side, strike = parse_contract(order.get("ScripName"))
        moment = _order_time(order, now)
        qty = int(_first(order, "Qty") or 0)
        context = {"kind": "manual-other", "source": "5paisa order book", "decided_at": f"{moment:%Y-%m-%d %H:%M:%S}",
                   "reason": "Found in the 5paisa order book but not sent by the rule traders: placed by hand, by a "
                             "script or from another app. No rule checks were saved for it."}
        new = add({"date": f"{moment:%Y-%m-%d}", "time": f"{moment:%H:%M:%S}", "side": side, "strike": strike,
                   "expiry": "", "scrip_code": str(order.get("ScripCode") or ""), "qty": qty,
                   "product": "intraday" if str(order.get("DelvIntra") or "").upper().startswith("I") else "",
                   "mode": "LIVE", "broker_order_id": bid, "result": "sent"}, directory, context)
        if new:
            added += 1
    if added:
        return apply_order_book(directory, orders, now)[0], added
    return updated, added


def record_api_order(body, head, order_result, source, why, directory):
    """Journal one order made by a script (any BUY with a BrokerOrderID or an error). Never raises."""
    try:
        now = now_ist()
        ok = head.get("status") == "0" and order_result.get("Status") == 0
        message = order_result.get("Message") or head.get("statusDescription") or ""
        context = {"kind": "manual-script", "source": source, "decided_at": f"{now:%Y-%m-%d %H:%M:%S}", "reason": why,
                   "api_message": message}
        add({"date": f"{now:%Y-%m-%d}", "time": f"{now:%H:%M:%S}", "side": "", "strike": "", "expiry": "",
             "scrip_code": str(body.get("ScripCode", "")), "qty": body.get("Qty", ""), "lots": "",
             "product": "intraday" if body.get("IsIntraday") else "delivery/NRML", "mode": "LIVE",
             "broker_order_id": str(order_result.get("BrokerOrderID") or ""),
             "result": "sent" if ok else f"failed: {message}"}, directory, context)
    except Exception as error:  # noqa: BLE001
        print(f"   (journal not saved: {error})")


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
    book = client.order_book()
    if isinstance(book, list):
        apply_order_book(directory, book)
    positions = client.positions()
    if not isinstance(positions, list):
        raise RuntimeError("5paisa did not return a position list")
    return apply_positions(directory, positions)


if __name__ == "__main__":
    from Rulebased_trading.trader import HISTORY_DIR
    print(f"imported {import_csv(HISTORY_DIR)} older orders; updated {sync_from_broker(HISTORY_DIR)} from 5paisa")
