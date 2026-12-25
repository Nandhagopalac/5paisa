@echo off
rem Kite BSE SENSEX automatic trader - REAL ORDERS BY ITSELF while the blue TRADING ON BSE switch is ON. Log in first (start_login.cmd).
start "KITE BSE AUTOMATIC trader - REAL ORDERS" /d "%~dp0..\.." cmd /k .venv_5paisa\Scripts\python.exe -u -m kite.bse.auto
