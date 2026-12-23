@echo off
rem Kite CLOSE ALL practice: only shows what it would cancel and close, sends nothing.
start "KITE CLOSE ALL (practice)" /d "%~dp0.." cmd /k .venv_5paisa\Scripts\python.exe -u -m kite.close_all --dry-run
