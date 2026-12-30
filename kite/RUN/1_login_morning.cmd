@echo off
rem Sign in once a day (password and 2FA code). The session lasts until about 6 am next day.
rem Optional: put your Zerodha user id in kite\cli\user_id.txt (stays on this PC, not in git) and it is not asked.
set "KITE=%LOCALAPPDATA%\Programs\kite\kite.exe"
if not exist "%KITE%" set "KITE=kite"
set "KUSER="
if exist "%~dp0..\cli\user_id.txt" set /p KUSER=<"%~dp0..\cli\user_id.txt"
start "Kite CLI login" cmd /k ""%KITE%" auth login %KUSER%"
