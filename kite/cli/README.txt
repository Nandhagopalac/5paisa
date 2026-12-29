KITE CLI - WHAT TO RUN, AND WHEN
(In VS Code a double-click only opens a file: right-click it > "Reveal in File Explorer", then double-click there.)

1_FIRST_TIME_ONLY        install_kite_cli.cmd            (already done on this PC)

2_EVERY_MORNING          step1_login.cmd                 sign in (user id, password, 2FA) - once a day
                         step2_check_login.cmd           check it worked (optional)
                         optional_probe_read_only.cmd    shows prices and positions, sends nothing

3_NIFTY                  A_AUTOMATIC_REAL_orders.cmd     NIFTY trader, REAL orders while TRADING ON - NIFTY is ON
                         B_one_manual_order.cmd          one NIFTY order by hand (asks first)

4_BSE_SENSEX             A_practice_no_orders.cmd        start here: same rules, nothing is sent
                         B_AUTOMATIC_REAL_orders.cmd     BSE trader, REAL orders while TRADING ON - BSE is ON
                         C_one_manual_order.cmd          one Sensex order by hand (asks first)

5_EMERGENCY_close_all    A_practice_only_shows.cmd       shows what would be closed
                         B_CLOSE_EVERYTHING.cmd          cancels all open orders and closes all positions

A normal day:  2_EVERY_MORNING step1  ->  start the NiceGUI app  ->  4_BSE_SENSEX A (practice) or B (real)  and/or  3_NIFTY A.
NIFTY and BSE are separate: each has its own window, its own switch on the Trading Rules page and its own order count.
The NiceGUI app must be running on live prices, or the traders just wait.
