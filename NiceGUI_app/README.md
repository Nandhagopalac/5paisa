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

## What it shows now
Entry decision (the same rule engine as the arrow-key trader: side from the top stocks, every check ticked or crossed), the ATM row (CE, PE, synthetic future, basis, CE/PE IV, intrinsic), newest signals, and the 50 stocks with weight,
change and impact. The layout stacks for a half-width window (split screen) and uses two columns when wide. The top bar shows feed, WebSocket status, cycle time and data age.
Not built yet: orders, the strike-range/median table, history tabs, IV history, the NSE volume card.

## Inside the Streamlit dashboard
The Streamlit dashboard has a **⚡ Live (fast)** tab that shows this page in a frame. Streamlit starts this app itself
(display only, `--no-record`; Streamlit keeps recording) the first time the tab is drawn, so you just run Streamlit as
always. The first time it says "Starting..." for a few seconds; switch tabs and back. Output of the background app: `data/nicegui.log`.
Needs `pip install -r NiceGUI_app\requirements.txt` once. You can still open http://localhost:8081 alone, e.g. in a half-screen window.
