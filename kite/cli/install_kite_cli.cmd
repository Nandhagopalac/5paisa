@echo off
rem Install the official Kite CLI (Zerodha's own installer, from github.com/zerodha/kite-cli). Open a NEW window afterwards.
start "Install Kite CLI" cmd /k "powershell -NoProfile -ExecutionPolicy Bypass -Command ""irm https://raw.githubusercontent.com/zerodha/kite-cli/main/scripts/install.ps1 | iex"" && echo. && echo Done. Close this window, open a new one and run login.cmd"
