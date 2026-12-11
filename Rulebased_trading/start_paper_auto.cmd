@echo off
title PAPER automatic trader
cd /d "%~dp0.."
".venv_5paisa\Scripts\python.exe" -u -m Rulebased_trading.auto
pause
