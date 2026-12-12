@echo off
rem Opens the program in its own window WITHOUT a batch file running in it, so Ctrl+C stops it cleanly
rem (no 'Terminate batch job (Y/N)?' question). The window stays open afterwards.
start "LIVE AUTOMATIC trader - REAL ORDERS BY ITSELF" /d "%~dp0.." cmd /k .venv_5paisa\Scripts\python.exe -u -m Rulebased_trading.auto
