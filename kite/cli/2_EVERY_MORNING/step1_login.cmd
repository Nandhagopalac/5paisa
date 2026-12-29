@echo off
rem Sign in once a day (user id, password, 2FA code). The session lasts until about 6 am next day.
set "KITE=%LOCALAPPDATA%\Programs\kite\kite.exe"
if not exist "%KITE%" set "KITE=kite"
start "Kite CLI login" cmd /k ""%KITE%" auth login"
