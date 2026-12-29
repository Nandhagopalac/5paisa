@echo off
rem Read-only check of the Kite CLI (shows what each command returns). Sends nothing.
start "KITE CLI probe" /d "%~dp0..\..\.." cmd /k "set KITE_VIA=cli&& .venv_5paisa\Scripts\python.exe -u -m kite.cli.probe"
