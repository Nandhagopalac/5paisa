@echo off
rem NIFTY automatic trader through the Kite CLI (market orders): REAL ORDERS by itself while TRADING ON NIFTY is ON.
start "KITE CLI NIFTY AUTOMATIC trader - REAL ORDERS" /d "%~dp0..\..\.." cmd /k "set KITE_VIA=cli&& .venv_5paisa\Scripts\python.exe -u -m kite.nifty.auto"
