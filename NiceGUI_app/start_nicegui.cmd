@echo off
title NiceGUI dashboard (http://localhost:8081)
cd /d "%~dp0.."
set FLAGS=
rem an old copy of this dashboard still holding port 8081 (a python program only) is closed first
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8081 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { $p = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue; if ($p -and $p.ProcessName -like 'python*') { Write-Host ('Closing the old dashboard (process ' + $p.Id + ')'); Stop-Process -Id $p.Id -Force } }"
:run
".venv_5paisa\Scripts\python.exe" -u -m NiceGUI_app.app --feed websocket --auto-restart %FLAGS%
rem exit code 3 = the program files changed (git pull): start again, without opening another browser tab
if %errorlevel%==3 (
  set FLAGS=--no-browser
  goto run
)
pause
