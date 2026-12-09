# NiceGUI front end (separate from the Streamlit dashboard)

A second screen for the same data. **Nothing in the Streamlit app was changed; both work.** It reuses the same
feed and rule code (`Option_chain/`, `live_prices`, the signal rules and `signal_cache`), so the numbers come from the same logic.

Why: Streamlit reruns the page script and re-sends whole tables on every refresh. Here one background thread
looks at the prices 4 times a second and the browser only changes the cells whose values moved.

## Run (from `C:\dev\5paisa`)

    pip install -r NiceGUI_app\requirements.txt
    .\.venv_5paisa\Scripts\python.exe -m NiceGUI_app.app                 # WebSocket first, REST fallback
    .\.venv_5paisa\Scripts\python.exe -m NiceGUI_app.app --feed rest     # REST only (for the live comparison)
    .\.venv_5paisa\Scripts\python.exe -m NiceGUI_app.app --feed demo     # made-up prices, any time of day
    .\.venv_5paisa\Scripts\python.exe -m NiceGUI_app.app --no-record     # show only, write no history files

Open http://localhost:8081 (Streamlit stays on 8501).

## Running both at once
Both apps write the same history files (per-second signal log, ticks, 5-minute readings). To avoid doubled rows only one
should record. On start this app checks whether the signal log was written in the last 5 seconds (the Streamlit dashboard
is running) and then does **not** record, and says so in the top bar. Use `--no-record` to force that. Both also open
their own 5paisa WebSocket connection.

## What it shows
The same blocks as the Streamlit Live tab, with the same HTML and colours (they are taken from the Streamlit source,
see `legacy.py`, so when that look changes this page follows): the NIFTY 50 top bar, the sector tables, the top-5
impact chart, top-5 now and market breadth; the NSE derivatives card (fetched in the background every 15 s); the
synthetic future card with the CALL / PUT table, IV and the intrinsic range / median table; the cumulative BUY strip;
and the second-by-second signal table (rows 300 / 1000 / 5000 / All). On top: a one-line entry decision (the same rule
engine as the arrow-key trader). The layout stacks for a half-width window. The top line shows feed, WebSocket
status, cycle time and data age.
Not built: orders, the History and Trading Rules tabs, expiry / fixed-strike controls (it follows the nearest expiry and the ATM).

The Streamlit dashboard is not connected to this app; they run separately (Streamlit on 8501, this on 8081).
