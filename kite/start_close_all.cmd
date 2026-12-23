@echo off
rem Kite CLOSE ALL: cancels every open order and closes every open position (market). Asks for one key (Y).
start "KITE CLOSE ALL" /d "%~dp0.." cmd /k .venv_5paisa\Scripts\python.exe -u -m kite.close_all
