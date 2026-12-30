# Zerodha Kite (new, separate from the 5paisa code)

**Kite CLI (no API plan, no static IP):** run everything from `kite/RUN/` (see README.txt there; in VS Code: Ctrl+Shift+P, "Run Task", "kite ..."). Code and notes: `kite/cli/`.

## Folder map
```
kite/
  authentication/   login.py, start_login.cmd (log in once a day); update_ip.py, start_update_ip.cmd (new public IP)
  nifty/            auto.py, orderer.py, place_order.py   + start_auto_market.cmd, start_auto_limit.cmd, start_manual_order.cmd
  bse/              auto.py (BSE Sensex trader)           + start_auto.cmd, start_auto_practice.cmd
  bse/manual_order/ place_order.py + start_manual_order.cmd  (one BSE market order by hand)
  client.py         shared Kite REST client               (kite_config.ini and kite_token.json stay here, git-ignored)
  close_all.py, journal_sync.py                           shared tools + start_close_all.cmd, start_close_all_practice.cmd
```
Commands: `python -m kite.authentication.login`, `python -m kite.nifty.auto`, `python -m kite.bse.auto [--practice]`, `python -m kite.close_all`.

Nothing outside this `kite` folder was changed. The 5paisa Streamlit / NiceGUI / traders work exactly as before.
The automatic trader here uses the **same entry rules, safety limits and dashboard feed** as `Rulebased_trading/auto.py`;
only the order goes to Zerodha.

## One-time setup
1. Kite Connect app at https://developers.kite.trade (needs a Kite Connect subscription). Set the app's *Redirect URL* to
   `http://127.0.0.1` (the page will not load after login - that is fine, you only copy the address).
2. **Static IP**: Zerodha rejects API orders from an IP that is not registered (developer console, profile, IP whitelist).
   Same issue you had with 5paisa: use IPv4, and a fixed IP (ISP static IP or a VPS), not a hotspot.
3. `pip install requests` (already installed). Copy `kite/kite_config.example.ini` to `kite/kite_config.ini`, fill in
   `api_key` and `api_secret`. That file is git-ignored.

## Every trading day
```
python -m kite.authentication.login          # opens the browser, you log in, the token is picked up by itself (redirect URL http://localhost:3003; paste fallback)
python -m kite.nifty.place_order --side CE --strike 25400 --expiry 2026-12-29 --lots 1      # dry run: shows the order only
python -m kite.nifty.place_order ... --confirm                                              # sends ONE real order
python -m kite.nifty.auto                  # automatic trader, market orders
python -m kite.nifty.auto --order limit    # automatic trader, limit orders at last price + limit_buffer
```
Keep the NiceGUI dashboard running (it writes the numbers the trader reads), and run **only one** automatic trader
(5paisa or Kite) at a time.

## Notes
- Market orders carry `market_protection` (default 2 %). Zerodha rejects market orders without it. Limit orders have a price
  instead; one that does not fill stays open in Kite until you cancel it (still counts toward Max orders).
- Product: intraday setting on the Rules page = MIS, otherwise NRML. Quantity = lots x lot size from the rules page.
- Contracts: the rules pick the strike with the 5paisa scrip master; it is translated to the Kite tradingsymbol
  (NIFTY<expiry><strike>CE/PE) from Kite's instrument list (downloaded once a day).
- Real orders only while `auto_entry` is on, in market hours, within Max orders - all from the existing rules.
- The trade log and daily order count are shared with the 5paisa trader (same `data/history` files).
- NOT tested against the real Kite servers (written from the API docs; unit tests use a fake). First run: use
  `place_order` with a dry run, then one small `--confirm` order.
- Not included yet: stop-loss watcher, journal fill from Kite order book, Close All (later).

## Double-click files (no typing)
`start_login.cmd` (every morning), `start_auto_market.cmd`, `start_auto_limit.cmd` - each opens its own window.

## Close everything (cancel entry)
`start_close_all.cmd` (or `python -m kite.close_all`): cancels every open order (limit, market, stop-loss, AMO) and closes every
open position with a market order, all at the same time; asks for one key (any key closes, Esc or N stops); `--yes` skips it. `start_close_all_practice.cmd`
only shows what it would do. Untested against the real Kite servers: try the practice file first.

## Manual order with questions
`start_manual_order.cmd` (or `python -m kite.nifty.place_order` with no options) asks side, strike, expiry, lots, market/limit and the
limit price (suggested: last price + limit_buffer), then asks `y` before sending. The automatic trader asks nothing: it picks
the strike itself from the rules (ITM points, live spot) using scrip_master.csv.

## BSE Sensex automatic trader (`bse/start_auto.cmd`, practice: `bse/start_auto_practice.cmd`)
Follows the BSE rules in the blue box of the Trading Rules page (settings: rules, strike distance, lots, max orders, window,
wait, MIS/NRML; every change asks Yes / No). Sends real BUY orders on BFO only while the blue "TRADING ON · BSE" switch is ON,
inside the window and 09:15-15:30, after the same side passed all rules 3 looks in a row. Needs the NiceGUI app running with live
prices (it writes `data/history/live_bse.json`; older than 5 s is ignored). Never retries, never sells (use close_all). Try
`bse/start_auto_practice.cmd` first: it prints what it would buy and sends nothing.
