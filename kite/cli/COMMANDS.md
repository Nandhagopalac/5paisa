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

## Which file to run (see also README.txt in this folder)
| Folder | File | What it does |
|---|---|---|
| `1_FIRST_TIME_ONLY` | `install_kite_cli.cmd` | installs the Kite CLI (already done) |
| `2_EVERY_MORNING` | `step1_login.cmd`, `step2_check_login.cmd`, `optional_probe_read_only.cmd` | sign in, check, read-only look |
| `3_NIFTY` | `A_AUTOMATIC_REAL_orders.cmd`, `B_one_manual_order.cmd` | NIFTY trader (real orders while TRADING ON NIFTY), one order by hand |
| `4_BSE_SENSEX` | `A_practice_no_orders.cmd`, `B_AUTOMATIC_REAL_orders.cmd`, `C_one_manual_order.cmd` | BSE Sensex: practice, real trader (blue BSE switch), one order by hand |
| `5_EMERGENCY_close_all` | `A_practice_only_shows.cmd`, `B_CLOSE_EVERYTHING.cmd` | cancel all open orders and close all positions |

NIFTY and BSE are separate programs with separate windows, switches and order counts: run either, or both at once.
In VS Code a double-click only opens the file for editing: right-click, Reveal in File Explorer, double-click there.

How they decide: the NiceGUI dashboard ("the page") computes the rules live from the 5paisa prices. The traders read what it
writes (Sensex rows or live_rules.json, ignored when older than 5 seconds), and when every switched-on rule passes they send the
BUY order **at once** through `kite orders place ... --confirm`. Keep the NiceGUI app running on live prices. One trader of each
kind at a time. Never run two CLI sessions at once for the *login* (one `kite` window); the traders only run short commands.

If an order is refused you get Zerodha's own words in the trader window and in the Journal (as Zerodha).
