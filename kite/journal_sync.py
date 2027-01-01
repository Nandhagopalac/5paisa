"""Fill the journal rows of Zerodha orders from Kite: order status and reason, fill price, exit price and profit / loss.
It only touches rows whose broker is "Zerodha" (the 5paisa rows are updated by journal.sync_from_broker)."""
from kite import client
from Rulebased_trading import journal


def apply_orders(directory, orders, now=None):
    """Write Kite's answer (COMPLETE / REJECTED / OPEN ...) on each Zerodha journal row. Returns {order_id: tradingsymbol}."""
    now = (now or journal.now_ist()).isoformat(timespec="seconds")
    book = {str(o.get("order_id")): o for o in orders if isinstance(o, dict) and o.get("order_id")}
    symbols = {}
    conn = journal.connect(directory)
    try:
        with conn:
            for row in conn.execute("SELECT id, broker_order_id FROM trades WHERE broker='Zerodha' AND broker_order_id != ''").fetchall():
                order = book.get(row["broker_order_id"])
                if order is None:
                    continue
                status = str(order.get("status") or "")
                price = order.get("average_price")
                reason = str(order.get("status_message") or order.get("status_message_raw") or "") if "REJECT" in status.upper() else ""
                stamp = str(order.get("exchange_timestamp") or order.get("order_timestamp") or "")
                conn.execute("UPDATE trades SET broker_status=?, broker_reason=?, synced_at=?, "
                             "entry_price=COALESCE(?, entry_price), fill_time=COALESCE(NULLIF(?, ''), fill_time) WHERE id=?",
                             (status, reason, now, float(price) if price and "REJECT" not in status.upper() else None,
                              stamp[:19] if status.upper() == "COMPLETE" else "", row["id"]))
                symbols[row["broker_order_id"]] = order.get("tradingsymbol")
    finally:
        conn.close()
    return symbols


def apply_positions(directory, positions, symbols, now=None):
    """Exit price / P&L of the Zerodha rows from Kite's net positions. Reuses the 5paisa allocation (earliest entries are
    sold first) by handing journal.apply_positions positions in its own shape. Returns rows updated."""
    by_symbol = {p.get("tradingsymbol"): p for p in positions if isinstance(p, dict)}
    conn = journal.connect(directory)
    try:
        rows = conn.execute("SELECT scrip_code, broker_order_id FROM trades WHERE broker='Zerodha' AND mode='LIVE' "
                            "AND result='sent' AND scrip_code != ''").fetchall()
    finally:
        conn.close()
    shaped = []
    for row in rows:
        p = by_symbol.get(symbols.get(row["broker_order_id"]))
        if p:
            shaped.append({"ScripCode": row["scrip_code"], "BuyAvgRate": p.get("buy_price"), "SellAvgRate": p.get("sell_price"),
                           "LTP": p.get("last_price"), "SellQty": p.get("sell_quantity")})
    return journal.apply_positions(directory, shaped, now, broker="Zerodha")


def sync(directory, kite=None):
    """Read Kite's orders and positions with today's saved login (it never starts a login). Returns rows updated."""
    kite = kite or client.connect()
    if not getattr(kite, "access_token", True):   # no API token: the trader windows use the Kite CLI, so read through it too
        from kite.cli.kitecli import CliKite
        kite = CliKite()
    symbols = apply_orders(directory, kite.orders())
    return apply_positions(directory, kite.positions(), symbols)
