@echo off
title CLOSE ALL - PRACTICE
cd /d "%~dp0..\.."
".venv_5paisa\Scripts\python.exe" -u "Order\market\close_all.py" --practice
pause
