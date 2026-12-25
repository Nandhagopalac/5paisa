@echo off
rem Kite BSE SENSEX: place ONE market order by hand (asks side, strike, expiry, lots, MIS/NRML, then y to send).
start "KITE BSE manual order" /d "%~dp0..\..\.." cmd /k .venv_5paisa\Scripts\python.exe -u -m kite.bse.manual_order.place_order
