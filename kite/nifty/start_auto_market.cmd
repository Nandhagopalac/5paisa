@echo off
rem Kite AUTOMATIC trader - REAL ORDERS BY ITSELF (market orders). Log in first (start_login.cmd). Ctrl+C stops it cleanly.
start "KITE AUTOMATIC trader - REAL ORDERS" /d "%~dp0..\.." cmd /k .venv_5paisa\Scripts\python.exe -u -m kite.nifty.auto
