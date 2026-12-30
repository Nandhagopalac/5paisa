@echo off
rem Install the official Kite CLI (Zerodha's own installer). Open a NEW window afterwards.
start "Install Kite CLI" cmd /k powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install_kite_cli.ps1"
