@echo off
rem Kite AUTOMATIC trader with LIMIT orders (last price + limit_buffer) - REAL ORDERS BY ITSELF.
start "KITE AUTOMATIC trader (limit) - REAL ORDERS" /d "%~dp0..\.." cmd /k .venv_5paisa\Scripts\python.exe -u -m kite.nifty.auto --order limit
