@echo off
rem BSE Sensex automatic trader through the Kite CLI: REAL ORDERS by itself while the blue TRADING ON BSE switch is ON.
start "KITE CLI BSE AUTOMATIC trader - REAL ORDERS" /d "%~dp0..\..\.." cmd /k "set KITE_VIA=cli&& .venv_5paisa\Scripts\python.exe -u -m kite.bse.auto"
