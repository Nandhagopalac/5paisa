KITE - RUN FROM HERE (one folder, short names)

Fastest in VS Code:  Ctrl+Shift+P  ->  type  "run task"  Enter  ->  type  "kite bse"  (or nifty / login / close)  Enter.
VS Code lists the last task you used first, so the next time it is just  Ctrl+Shift+P, Enter, Enter.
Or by double-click: right-click the file here > Reveal in File Explorer.

EVERY MORNING   1_login_morning.cmd        sign in once a day (user id, password, 2FA)
                2_check_login.cmd          check it worked (optional)
BSE SENSEX      BSE_practice.cmd           start here: same rules, nothing is sent
                BSE_auto_REAL.cmd          REAL orders while TRADING ON - BSE is ON
                BSE_one_order.cmd          one order by hand (asks first)
NIFTY           NIFTY_auto_REAL.cmd        REAL orders while TRADING ON - NIFTY is ON
                NIFTY_one_order.cmd        one order by hand (asks first)
EMERGENCY       CLOSE_ALL_preview.cmd      shows what would be closed, sends nothing
                CLOSE_ALL_REAL.cmd         cancels all open orders and closes all positions (asks first)
OTHER           probe_read_only.cmd        shows prices and positions, sends nothing

A normal day: login -> start the NiceGUI app -> BSE practice or BSE auto REAL and/or NIFTY auto REAL.
First time only (already done): kite\cli\install\install_kite_cli.cmd
