@echo off
title LIVE AUTOMATIC trader - REAL ORDERS BY ITSELF
cd /d "%~dp0.."
".venv_5paisa\Scripts\python.exe" -u -m Rulebased_trading.auto --live
pause
