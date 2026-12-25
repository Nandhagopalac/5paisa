@echo off
rem Kite login: opens the Zerodha login in your browser; the window continues by itself after you log in. Do it once each morning.
start "KITE login" /d "%~dp0..\.." cmd /k .venv_5paisa\Scripts\python.exe -u -m kite.authentication.login
