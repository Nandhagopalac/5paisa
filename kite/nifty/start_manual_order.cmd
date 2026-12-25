@echo off
rem Kite: place ONE order by hand. It asks for side, strike, expiry, lots, market/limit and price, then asks y to send.
start "KITE manual order" /d "%~dp0..\.." cmd /k .venv_5paisa\Scripts\python.exe -u -m kite.nifty.place_order
