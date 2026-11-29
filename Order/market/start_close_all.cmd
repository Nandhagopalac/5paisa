@echo off
title CLOSE ALL - LIVE - ANY KEY SELLS
cd /d "%~dp0..\.."
".venv_5paisa\Scripts\python.exe" -u "Order\market\close_all.py"
pause
