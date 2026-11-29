# Rule-based trading

Run the dashboard first (it writes the BUY signals and the market snapshot), then in another window:

    .\Rulebased_trading\trade.ps1          # PAPER: shows the order, sends nothing
    .\Rulebased_trading\trade.ps1 -Live    # real market orders, one keypress (Y) per order

Turn rules on/off and change the numbers in `entry_rules.csv` (yes/no and numbers; a saved change applies at once).

You can also use the dashboard's **Trading Rules** tab. It is view-only unless you unlock it before
starting the dashboard, and open it as http://localhost:8501 on the same PC:

    $env:RULES_EDIT = "1"

Lock it again with `Remove-Item Env:RULES_EDIT` and restart the dashboard. Do not share the dashboard
while editing is unlocked. Each save keeps the previous file in data/history/rules_backup.

Rules (rules.py): CE entry needs 3 BUY in a row on the CE signal, top 3 of TOP 5 NOW positive,
Top-5 impact > 0 and advancing stocks > 15. PE entry is the mirror (3 BUY on PE, top 3 negative,
impact < 0, advancing <= 15). First ITM strike, 1 lot (65), market order, via Order/market/Place_marketorder.py.
Before sending, the rules are checked again after your keypress. No exit / stop-loss logic is included.
Every decision is logged to data/history/rule_trades_<date>.csv.
