@echo off
rem Stop-loss watcher, LIVE: places and checks stop-loss orders. Can stay open all day and night.
rem Opens the program in its own window WITHOUT a batch file running in it (Ctrl+C stops it cleanly).
start "STOP-LOSS WATCHER - LIVE" /d "%~dp0.." cmd /k .venv_5paisa\Scripts\python.exe -u -m Rulebased_trading.stoploss
