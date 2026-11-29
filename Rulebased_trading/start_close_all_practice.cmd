@echo off
title CLOSE ALL - PRACTICE
cd /d "%~dp0.."
".venv_5paisa\Scripts\python.exe" -u -m Rulebased_trading.close_all --practice
pause
