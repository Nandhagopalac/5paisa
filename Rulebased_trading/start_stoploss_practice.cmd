@echo off
rem Stop-loss watcher, PRACTICE: shows what it would place or cancel; sends nothing (also outside market hours).
start "STOP-LOSS WATCHER - PRACTICE" /d "%~dp0.." cmd /k .venv_5paisa\Scripts\python.exe -u -m Rulebased_trading.stoploss --practice
