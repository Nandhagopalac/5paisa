@echo off
rem Checks the Kite CLI install and today's login.
set "KITE=%LOCALAPPDATA%\Programs\kite\kite.exe"
if not exist "%KITE%" set "KITE=kite"
start "Kite CLI doctor" cmd /k ""%KITE%" doctor"
