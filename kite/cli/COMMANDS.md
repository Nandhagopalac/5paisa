# Kite CLI: commands for trading

The official Kite CLI (Zerodha, open source: github.com/zerodha/kite-cli). It signs in with your normal Zerodha login, so it
needs **no Kite Connect API plan and no registered static IP** (Zerodha staff said so in the announcement thread; verify with your
first real order). The traders in this repo use it when the environment variable `KITE_VIA=cli` is set; the `.cmd` files in this
folder set it for you.

## One-time and daily
| What | Command | File here |
|---|---|---|
| Install (Windows PowerShell) | `irm https://raw.githubusercontent.com/zerodha/kite-cli/main/scripts/install.ps1 \| iex` | `install_kite_cli.cmd` |
| Sign in (once a day; session ends about 6 am next day) | `kite auth login` | `login.cmd` |
| Check install and login | `kite doctor` | `doctor.cmd` |
| Sign out | `kite auth logout` | |
| Check what the CLI returns here (read-only) | `python -m kite.cli.probe` | `probe.cmd` |

## Read (safe, run any time)
```
kite market ltp BSE:SENSEX          last price (also NSE:NIFTY\ 50, NFO:..., BFO:...)
kite market quote NSE:INFY          price and 5-level depth
kite market search SENSEX           find instruments
kite market instruments --out f.json    every instrument (tradingsymbol, expiry, strike, lot_size)
kite portfolio positions            net and day positions
kite portfolio holdings
kite orders list [--status OPEN]    today's order book
kite user margins                   funds
kite --json <any command>           machine-readable output (the traders always use it)
```

## Write (a dry run unless you add --confirm)
```
kite orders place --exchange BFO --tradingsymbol SENSEX26DEC85000PE --transaction-type BUY \
     --order-type MARKET --quantity 20 --product MIS --market-protection -1 --tag bse --confirm
kite orders cancel --order-id 2612290001 --confirm
kite orders modify --order-id ... --confirm
```
Rules of the CLI: MARKET orders need `--market-protection` (-1 = automatic, or 1-100 percent). Without `--confirm` nothing is sent:
the CLI prints "DRY RUN" and the exact request. Exit code 0 = ok, 1 = error (including an expired session), 2 = wrong arguments.
Limits (Zerodha staff): 10 requests per second, 400 a minute, 5,000 a day.

## Automatic trading through the CLI (these files)
| File | What it does |
|---|---|
| `bse_auto.cmd` | BSE Sensex trader: REAL orders by itself while the blue TRADING ON BSE switch is ON |
| `bse_auto_practice.cmd` | same rules, no order sent |
| `nifty_auto.cmd` | NIFTY trader (same rules as the 5paisa one): REAL orders by itself while TRADING ON NIFTY is ON |
| `close_all.cmd` / `close_all_practice.cmd` | cancel all open orders and close all positions (asks first / only shows) |
| `bse_manual_order.cmd` | one Sensex market order by hand, asks first |
| `nifty_manual_order.cmd` | one NIFTY order by hand, asks first |

NIFTY and BSE are separate programs with separate windows, switches and order counts: run either one, or both at the same time.
In VS Code a double-click only opens the file for editing; run a `.cmd` from the VS Code terminal (`kite\cli\login.cmd`) or right-click it, Reveal in File Explorer, and double-click there.

How they decide: the NiceGUI dashboard ("the page") computes the rules live from the 5paisa prices. The traders read what it
writes (Sensex rows or live_rules.json, ignored when older than 5 seconds), and when every switched-on rule passes they send the
BUY order **at once** through `kite orders place ... --confirm`. Keep the NiceGUI app running on live prices. One trader of each
kind at a time. Never run two CLI sessions at once for the *login* (one `kite` window); the traders only run short commands.

If an order is refused you get Zerodha's own words in the trader window and in the Journal (as Zerodha).
