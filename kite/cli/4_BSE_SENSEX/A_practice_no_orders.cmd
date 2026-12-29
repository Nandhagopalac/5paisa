@echo off
rem BSE Sensex trader through the Kite CLI in PRACTICE: same rules, no order is sent.
start "KITE CLI BSE trader - PRACTICE" /d "%~dp0..\..\.." cmd /k "set KITE_VIA=cli&& .venv_5paisa\Scripts\python.exe -u -m kite.bse.auto --practice"
