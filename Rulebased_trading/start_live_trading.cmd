@echo off
title LIVE arrow-key trader - REAL ORDERS
cd /d "%~dp0.."
".venv_5paisa\Scripts\python.exe" -u -m Rulebased_trading.hotkey --live
pause
