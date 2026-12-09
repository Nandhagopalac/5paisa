@echo off
title NiceGUI dashboard (http://localhost:8081)
cd /d "%~dp0.."
".venv_5paisa\Scripts\python.exe" -u -m NiceGUI_app.app --feed websocket
pause
