"""The Journal tab: every order the traders made, kept in data/history/journal.sqlite (Rulebased_trading/journal.py).

Newest first, with the date and time of each entry, the contract, entry / exit price and profit or loss, and your own
notes. Click a row for the rule checks that were true at that moment, to type a note or to type an exit by hand.
"Update exits and P&L from 5paisa" reads your positions with the saved login (it never starts a login itself)."""
import csv
import html
import re
import io
import json
from datetime import date, timedelta

from nicegui import run, ui

from Rulebased_trading import journal
from Rulebased_trading.trader import HISTORY_DIR

CSS = """
.jr-chips{display:flex;flex-wrap:wrap;gap:6px}
.jr-chip{background:#1e293b;color:#fff;border-radius:6px;padding:3px 10px;font-size:12px;line-height:1.25}
.jr-chip b{display:block;font-size:15px}
.jr-chip.win{background:#0f766e}.jr-chip.loss{background:#b91c1c}
.jr-table{width:100%;border-collapse:collapse;background:#fff;font-size:13px}
.jr-table th{background:#f1f5f9;text-align:left;padding:5px 8px;position:sticky;top:0;z-index:1;white-space:nowrap}
.jr-table td{padding:4px 8px;border-top:1px solid #eef2f7;white-space:nowrap}
.jr-table tr.jr-row{cursor:pointer}.jr-table tr.jr-row:hover{background:#f8fafc}
.jr-table .num{text-align:right;font-variant-numeric:tabular-nums}
.jr-pos{color:#0f766e;font-weight:700}.jr-neg{color:#b91c1c;font-weight:700}
.jr-side-CE{color:#0f766e;font-weight:700}.jr-side-PE{color:#b91c1c;font-weight:700}
.jr-dim{color:#94a3b8}
.jr-table td.why{white-space:normal;min-width:240px;max-width:420px;font-size:12px}
.jr-table .clamp{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.jr-kind-rule{background:#dbeafe;color:#1e3a8a;border-radius:4px;padding:1px 6px;font-weight:600}
.jr-kind-manual{background:#ffedd5;color:#9a3412;border-radius:4px;padding:1px 6px;font-weight:700}
.jr-kind-unknown{color:#64748b}
.jr-broker-5paisa{background:#e0f2fe;color:#075985;border-radius:4px;padding:1px 6px;font-weight:600}
.jr-broker-Zerodha{background:#fef3c7;color:#92400e;border-radius:4px;padding:1px 6px;font-weight:600}
.jr-scroll{max-height:calc(100vh - 330px);min-height:260px;overflow-y:auto;overflow-x:auto;border-radius:8px;box-shadow:0 1px 4px rgba(20,33,61,.08)}
"""


def money(value):
    if value is None:
        return '<span class="jr-dim">-</span>'
    return f'<span class="{"jr-pos" if value > 0 else "jr-neg" if value < 0 else ""}">{value:+,.0f}</span>'


def price(value):
    return "-" if value is None else f"{value:,.2f}"


def chips_html(rows):
    s = journal.summary(rows)
    by = {w: journal.summary(only_kind(rows, w)) for w in ("rule", "manual")}
    cards = [("Orders sent", str(s["orders"]), ""),
             ("Rejected / failed", f'{s["rejected"]} / {s["failed"]}', "loss" if s["rejected"] or s["failed"] else ""),
             ("Closed P&L", f'{s["pnl"]:+,.0f}', "win" if s["pnl"] > 0 else "loss" if s["pnl"] < 0 else ""),
             ("Open P&L", f'{s["open_pnl"]:+,.0f}', ""),
             ("Won / lost", f'{s["wins"]} / {s["losses"]}', ""),
             ("Rule-based orders · P&L", f'{by["rule"]["orders"]} · {by["rule"]["pnl"]:+,.0f}', ""),
             ("Manual orders · P&L", f'{by["manual"]["orders"]} · {by["manual"]["pnl"]:+,.0f}', "")]
    return '<div class="jr-chips">' + "".join(
        f'<div class="jr-chip {kind}">{title}<b>{value}</b></div>' for title, value, kind in cards) + "</div>"


def trigger_line(row, ctx):
    """One line for the table: the rules that matched, or that no rule made this entry."""
    if not journal.is_rule(row):
        return "not placed by the rules" if journal.kind_of(row) != "unknown" else ""
    checks = [c for c in ctx.get("checks", []) if c.get("ok")]
    text = " · ".join(f'{c["name"]} ({c["detail"]})' for c in checks)
    if ctx.get("switched_off"):
        text += (" · " if text else "") + "OFF: " + ", ".join(ctx["switched_off"])
    return text[:110] + ("…" if len(text) > 110 else "")


def only_kind(rows, which):
    """which = all / rule / manual."""
    if which == "all":
        return list(rows)
    return [r for r in rows if journal.kind_of(r).startswith(which)]


def when(row, key):
    """A saved fill / exit moment: just the clock time when it is the trade's own day."""
    text = str(row[key] or "") if key in row.keys() else ""
    if not text:
        return '<span class="jr-dim">-</span>'
    day, _, clock = text.partition(" ")
    return html.escape(clock or day) if (clock and day == row["date"]) else html.escape(text)


def short_reason(text):
    """A broker error without its 'Learn more - https://...' tail (the full text stays in the hover)."""
    text = re.sub(r"\s*Learn more\s*-?\s*\S*", "", text or "")
    return re.sub(r"https?://\S+", "", text).strip()


# columns that are left out of the table while every shown row has nothing in them
OPTIONAL = {"Entry", "Filled at", "Exit", "Exit at", "P&L", "Open P&L", "Note"}


def table_html(rows):
    if not rows:
        return '<div class="jr-dim" style="padding:12px">No orders in this period yet.</div>'
    head = ("Date", "Broker", "Side", "Strike", "Qty", "Spot", "Entry", "Filled at", "Exit", "Exit at", "P&L", "Open P&L", "Status",
            "Type", "What matched / why", "Note")
    lines = []
    for r in rows:
        status = journal.status_of(r)
        note = r["note"] or ""
        ctx = journal.context_of(r)
        kind = journal.kind_of(r)
        source = f'<span class="jr-kind-{kind.split("-")[0]}">{html.escape(journal.KINDS[kind])}</span>'
        reason_text = r["broker_reason"] or ""
        if status == "failed":
            reason_text = str(r["result"]).partition(":")[2].strip()
        full = html.escape(reason_text + chr(10) + str(ctx.get("reason", "")), quote=True)
        why = html.escape(" | ".join(t for t in (short_reason(reason_text), trigger_line(r, ctx)) if t))
        broker = html.escape(journal.broker_of(r))
        side = html.escape(str(r["side"]))
        cells = {
            "Date": (f'{r["date"][5:]} {r["time"][:5]}', ""),
            "Broker": (f'<span class="jr-broker-{broker}">{broker}</span>', ""),
            "Side": (side, f' class="jr-side-{side}"'),
            "Strike": (f'{r["strike"]:,.0f}' if r["strike"] else "-", ' class="num"'),
            "Qty": (str(r["qty"] or ""), ' class="num"'),
            "Spot": (price(r["spot"]), ' class="num"'),
            "Entry": (price(r["entry_price"]), ' class="num"'),
            "Filled at": (when(r, "fill_time"), ""),
            "Exit": (price(r["exit_price"]), ' class="num"'),
            "Exit at": (when(r, "exit_time"), ""),
            "P&L": (money(r["pnl"]), ' class="num"'),
            "Open P&L": (money(r["open_pnl"]), ' class="num"'),
            "Status": (f'{html.escape(status)} ({html.escape(str(r["mode"]))})', ' class="jr-neg"' if status in ("rejected", "failed") else ""),
            "Type": (source, ""),
            "What matched / why": (f'<div class="clamp">{why}</div>', f' class="why" title="{full}"'),
            "Note": (html.escape(note[:40]), ""),
        }
        lines.append((r["id"], cells))
    empty = ('<span class="jr-dim">-</span>', "-", "")
    shown = [h for h in head if not (h in OPTIONAL and all(c[h][0] in empty for _, c in lines))]
    body = "".join(f'<tr class="jr-row" onclick="emitEvent(\'journal_click\', {{id: {i}}})">'
                   + "".join(f"<td{c[h][1]}>{c[h][0]}</td>" for h in shown) + "</tr>" for i, c in lines)
    return ('<div class="jr-scroll"><table class="jr-table"><tr>' + "".join(f"<th>{h}</th>" for h in shown) + "</tr>"
            + body + "</table></div>")


def csv_text(rows):
    out = io.StringIO()
    names = [c for c in journal.COLUMNS if c != "context"]
    writer = csv.writer(out)
    writer.writerow(names + ["type", "source", "reason", "decided_at"])
    for r in rows:
        ctx = journal.context_of(r)
        writer.writerow([r[n] for n in names] + [journal.KINDS[journal.kind_of(r)], ctx.get("source", ""), ctx.get("reason", ""), ctx.get("decided_at", "")])
    return out.getvalue()


def report_html(rows):
    """A single printable page of the shown trades (a copy for keeping; the journal itself is the SQLite file)."""
    return ('<!doctype html><meta charset="utf-8"><title>Trading journal</title>'
            "<style>body{font-family:sans-serif;margin:16px}" + CSS + "</style>"
            + f"<h2>Trading journal</h2>{chips_html(rows)}<br>" + table_html(rows).replace("jr-scroll", "") + "")


def context_html(row):
    try:
        ctx = json.loads(row["context"]) if row.get("context") else None
    except ValueError:
        ctx = None
    ctx = ctx or {}
    if "error" in ctx:
        ctx = {"reason": f'Rule checks not saved: {ctx["error"]}'}
    head = ""
    if row.get("broker_status") or str(row["result"]).startswith("failed"):
        why_not = row.get("broker_reason") or str(row["result"]).partition(":")[2].strip() or ctx.get("api_message", "")
        head += (f'<div style="margin-bottom:6px"><b>{html.escape(journal.broker_of(row))}:</b> {html.escape(str(row.get("broker_status") or row["result"]))}'
                 + (f' · {html.escape(str(why_not))}' if why_not else "") + "</div>")
    head += (f'<div style="margin-bottom:6px"><b>{html.escape(journal.KINDS[journal.kind_of(row)])}</b>'
            f' · decided {html.escape(str(ctx.get("decided_at", "")))}</div>'
            f'<div style="margin-bottom:8px;white-space:pre-line">{html.escape(str(ctx.get("reason", "")))}</div>')
    lines = "".join(f'<tr><td class="{"jr-pos" if c["ok"] else "jr-neg"}">{"✓" if c["ok"] else "✗"}</td>'
                    f'<td>{html.escape(c["name"])}</td><td>{html.escape(c["detail"])}</td></tr>' for c in ctx.get("checks", []))
    lines += "".join(f'<tr><td class="jr-dim">–</td><td>{html.escape(str(n))}</td><td class="jr-dim">switched OFF</td></tr>'
                     for n in ctx.get("switched_off") or [])
    extra = []
    if ctx.get("synthetic") is not None:
        extra.append(f'synthetic future {ctx["synthetic"]:,.2f}')
    if ctx.get("net_impact") is not None:
        extra.append(f'top-5 impact {float(ctx["net_impact"]):+.3f}')
    if ctx.get("gainers") is not None:
        extra.append(f'{ctx["gainers"]} stocks up')
    top5 = ", ".join(f'{t["sym"]} {float(t["pct"]):+.2f}%' for t in (ctx.get("top5") or []))
    if top5:
        extra.append(f"TOP 5 NOW: {top5}")
    cfg = ctx.get("settings") or {}
    keep = ("lots", "lot_size", "itm_points", "max_orders", "top_stocks", "breadth_up_min", "add_step_points",
            "auto_gap_seconds", "use_median", "use_impact", "use_breadth", "use_top_stocks",
            "top_n", "top_move_pct", "open_gap_points", "candle_minutes", "candle_high_minutes", "start_at", "end_at", "wait_minutes",
            "sl_enabled", "sl_points", "sl_target", "sl_trail", "max_loss", "max_profit")
    rules_line = " · ".join(f"{k} {cfg[k]}" for k in keep if k in cfg)
    return (head + f'<table class="jr-table">{lines}</table><div style="margin-top:6px">{" · ".join(extra)}</div>'
            + (f'<div class="jr-dim" style="margin-top:6px">Rules in force: {html.escape(rules_line)}</div>' if rules_line else ""))


def build_journal(directory=None):
    directory = directory or HISTORY_DIR
    ui.add_css(CSS)
    state = {"from": (journal.now_ist().date() - timedelta(days=30)).isoformat(), "to": journal.now_ist().date().isoformat(),
             "all": False, "rows": []}
    try:
        journal.import_csv(directory)   # orders logged before the journal existed
        journal.backup_today(directory)
    except Exception:  # noqa: BLE001
        pass
    with ui.row().classes("items-center gap-2"):
        ui.html('<div style="font-size:20px;font-weight:700;color:#14213d">Trading journal</div>')
        status = ui.label("").classes("text-xs text-grey-7")
    info = ui.label("").classes("text-xs text-grey-7")
    summary = ui.html("", sanitize=False)
    with ui.row().classes("items-center gap-2"):
        start = ui.input("From", value=state["from"]).props("dense outlined type=date").classes("w-36")
        end = ui.input("To", value=state["to"]).props("dense outlined type=date").classes("w-36")
        every = ui.switch("Paper / skipped")
        which = ui.select({"all": "All entries", "rule": "Rule-based only", "manual": "Manual only"}, value="all"
                          ).props("dense outlined").classes("w-40")
        broker = ui.select({"all": "All brokers", "5paisa": "5paisa only", "Zerodha": "Zerodha only"}, value="all"
                           ).props("dense outlined").classes("w-36")
        auto = ui.switch("Auto-update", value=True)
        sync_button = ui.button("Update P&L").props("dense no-caps color=primary")
        ui.button("Download CSV", on_click=lambda: ui.download.content(csv_text(state["rows"]).encode(), "journal.csv")
                  ).props("dense no-caps outline")
        ui.button("Download HTML", on_click=lambda: ui.download.content(report_html(state["rows"]).encode(), "journal.html")
                  ).props("dense no-caps outline")
    table = ui.html("", sanitize=False).classes("w-full")
    shown = {}

    def refresh():
        include = ("sent", "failed", "paper", "skipped", "cancelled") if every.value else ("sent", "failed")
        try:
            state["rows"] = only_kind(journal.trades(directory, start.value or None, end.value or None, include),
                                      which.value)
            if broker.value != "all":
                state["rows"] = [r for r in state["rows"] if journal.broker_of(r) == broker.value]
        except Exception as error:  # noqa: BLE001
            state["rows"] = []
            status.set_text(f"journal unreadable: {error}")
        try:
            size, count, first = journal.file_info(directory)
            info.set_text(f"Journal: {size / 1024:,.0f} KB · {count} orders since {first or '-'} · daily backup in data/history/journal_backups")
        except Exception:  # noqa: BLE001
            pass
        for box, text in ((summary, chips_html(state["rows"])), (table, table_html(state["rows"]))):
            if shown.get(id(box)) != text:        # redraw only when something changed (it runs every 10 s)
                shown[id(box)] = text
                box.set_content(text)

    async def sync():
        sync_button.disable()
        status.set_text("asking the brokers ...")
        messages = []
        try:
            messages.append(f"5paisa: updated {await run.io_bound(journal.sync_from_broker, directory)}")
        except Exception as error:  # noqa: BLE001
            messages.append(f"5paisa not updated: {error}")
        try:   # Zerodha only when there are Zerodha orders and today's Kite login exists
            if any(journal.broker_of(r) == "Zerodha" for r in state["rows"]):
                from kite import journal_sync
                messages.append(f"Zerodha: updated {await run.io_bound(journal_sync.sync, directory)}")
        except Exception as error:  # noqa: BLE001
            messages.append(f"Zerodha not updated: {error}")
        status.set_text(" · ".join(messages))
        sync_button.enable()
        refresh()

    sync_button.on_click(sync)
    for control in (start, end, every, which, broker):
        control.on_value_change(lambda _: refresh())

    with ui.dialog() as dialog, ui.card().classes("w-[640px] max-w-full"):
        title = ui.label("").classes("text-lg font-bold")
        details = ui.html("", sanitize=False)
        note = ui.textarea("Note (why you took it, what you learned)").props("outlined dense autogrow").classes("w-full")
        with ui.row().classes("items-end gap-2"):
            exit_price = ui.number("Exit price", format="%.2f").props("dense outlined").classes("w-32")
            exit_time = ui.input("Exit time").props("dense outlined").classes("w-28")
        with ui.row():
            save = ui.button("Save").props("no-caps dense")
            ui.button("Close", on_click=dialog.close).props("no-caps dense flat")
    current = {"id": None}

    def clicked(event):
        trade_id = int(event.args["id"])
        row = next((r for r in state["rows"] if r["id"] == trade_id), None)
        if row is None:
            return
        current["id"] = trade_id
        title.set_text(f'{row["date"]} {row["time"]} · BUY {row["side"]} {row["strike"]:,.0f} · {row["qty"]} qty · '
                       f'{journal.status_of(row)}')
        details.set_content(context_html(row))
        note.value = row["note"] or ""
        exit_price.value = row["exit_price"]
        exit_time.value = row["exit_time"] or ""
        dialog.open()

    def save_clicked():
        journal.set_note(directory, current["id"], note.value or "")
        if exit_price.value:
            journal.set_exit(directory, current["id"], exit_price.value, exit_time.value or "")
        dialog.close()
        refresh()

    save.on_click(save_clicked)
    ui.on("journal_click", clicked)
    refresh()
    ui.timer(10.0, refresh)

    async def auto_sync():
        """While the tab is open, ask 5paisa again about orders whose answer is not final (every 30 s)."""
        if not auto.value or sync_button.props.get("disable"):
            return
        waiting = [r for r in state["rows"] if r["result"] == "sent" and r["mode"] == "LIVE"
                   and journal.broker_state(r) in ("", "pending", "executed") and (r["closed_qty"] or 0) < (r["qty"] or 0)]
        if waiting and any(r["date"] == journal.now_ist().date().isoformat() for r in waiting):
            await sync()

    ui.timer(30.0, auto_sync)
