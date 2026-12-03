# Rule-based trading

Run the dashboard first (it writes the BUY signals and the market snapshot), then in another window:

    .\Rulebased_trading\trade.ps1          # PAPER: shows the order, sends nothing
    .\Rulebased_trading\trade.ps1 -Live    # real market orders, one keypress (Y) per order

Turn rules on/off and change the numbers in `entry_rules.csv` (yes/no and numbers; a saved change applies at once).

You can also use the dashboard's **Trading Rules** tab. Editing works when the dashboard is opened as
http://localhost:8501 on the same PC (including via `Streaming\start_dashboard.cmd`). Other addresses are
view-only. Before sharing the dashboard (for example with `hostinger preview`), lock editing and restart it:

    $env:RULES_EDIT = "0"

Each save keeps the previous file in data/history/rules_backup.

### Arrow-key trading

Double-click `start_paper_trading.cmd` (sends nothing) or `start_live_arrow.cmd` (**real orders**).
`start_live_trading.cmd` opens three tabs: dashboard, **real-order** arrow trader, and **live** close-all. Any key there cancels all pending F&O orders (AMO included) and closes all open positions;
an order with no exchange order id cannot be cancelled by the script and must be cancelled in the 5paisa app.
Start the dashboard first. When the status says READY, **one press of any arrow key** sends a market BUY.
Your rules pick CE or PE and are checked again at the key press. `confirm_order` is not used here.
Holding the key does not repeat; presses made while not ready are not remembered. `max_orders` counts
every live attempt today (sent or failed), also after a restart. There is no exit or stop-loss.

Rules (rules.py): the side comes from the top stocks: top 3 of TOP 5 NOW all positive = CE, all negative = PE, mixed = wait (with that rule off, Top-5 impact decides). CE entry needs top 3 of TOP 5 NOW positive,
Top-5 impact > 0 and advancing stocks > 15. PE entry is the mirror (top 3 negative,
impact < 0, advancing <= 15). There is no BUY-in-a-row rule. First ITM strike, 1 lot (65), market order, via Order/market/Place_marketorder.py.
Before sending, the rules are checked again after your keypress. No exit / stop-loss logic is included.
Every decision is logged to data/history/rule_trades_<date>.csv.
