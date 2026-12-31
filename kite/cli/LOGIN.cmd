@echo off
rem Sign in once a day (password and 2FA code). The session lasts until about 6 am next day.
rem Your Zerodha user id is asked ONCE, then kept in kite\cli\user_id.txt (stays on this PC, not in git) and never asked again.
rem To change it later: edit or delete that file.
set "KITE=%LOCALAPPDATA%\Programs\kite\kite.exe"
if not exist "%KITE%" set "KITE=kite"
set "KUSER="
if exist "%~dp0user_id.txt" set /p KUSER=<"%~dp0user_id.txt"
if not defined KUSER set /p KUSER=Zerodha user id (asked only this once): 
if defined KUSER if not exist "%~dp0user_id.txt" >"%~dp0user_id.txt" echo %KUSER%
start "Kite CLI login" cmd /k ""%KITE%" auth login %KUSER%"
