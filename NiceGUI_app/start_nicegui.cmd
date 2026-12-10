@echo off
title NiceGUI dashboard (http://localhost:8081)
cd /d "%~dp0.."
set FLAGS=
:run
".venv_5paisa\Scripts\python.exe" -u -m NiceGUI_app.app --feed websocket --auto-restart %FLAGS%
rem exit code 3 = the program files changed (git pull): start again, without opening another browser tab
if %errorlevel%==3 (
  set FLAGS=--no-browser
  goto run
)
pause
