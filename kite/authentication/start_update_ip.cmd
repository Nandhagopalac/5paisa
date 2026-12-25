@echo off
rem Kite: shows your current public IP, compares it with the registered one, opens the Kite console to paste the new IP.
start "KITE update IP" /d "%~dp0..\.." cmd /k .venv_5paisa\Scripts\python.exe -u -m kite.authentication.update_ip
