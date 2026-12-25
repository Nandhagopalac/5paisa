@echo off
rem Kite BSE SENSEX trader in PRACTICE: same rules, no order is sent (it prints what it would buy).
start "KITE BSE trader - PRACTICE" /d "%~dp0..\.." cmd /k .venv_5paisa\Scripts\python.exe -u -m kite.bse.auto --practice
