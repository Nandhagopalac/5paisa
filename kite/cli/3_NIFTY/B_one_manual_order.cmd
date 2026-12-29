@echo off
rem One NIFTY option order by hand through the Kite CLI (asks side, strike, expiry, lots, market/limit).
start "KITE CLI NIFTY manual order" /d "%~dp0..\..\.." cmd /k "set KITE_VIA=cli&& .venv_5paisa\Scripts\python.exe -u -m kite.nifty.place_order"
