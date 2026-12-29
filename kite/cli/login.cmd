@echo off
rem Sign in once a day (user id, password, 2FA code). The session lasts until about 6 am next day.
start "Kite CLI login" cmd /k "kite auth login"
