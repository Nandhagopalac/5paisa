@echo off
title PAPER arrow-key trader
cd /d "%~dp0.."
".venv_5paisa\Scripts\python.exe" -u -m Rulebased_trading.hotkey
pause
