@echo off
rem Cancel every open order and close every position through the Kite CLI (asks first).
start "KITE CLI close all" /d "%~dp0..\..\.." cmd /k "set KITE_VIA=cli&& .venv_5paisa\Scripts\python.exe -u -m kite.close_all"
