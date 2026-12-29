@echo off
rem Show what close_all would do through the Kite CLI. Sends nothing.
start "KITE CLI close all - PRACTICE" /d "%~dp0..\..\.." cmd /k "set KITE_VIA=cli&& .venv_5paisa\Scripts\python.exe -u -m kite.close_all --dry-run"
