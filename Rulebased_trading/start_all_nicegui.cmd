@echo off
rem Double-click: opens one Windows Terminal window with 3 tabs:
rem   1) NiceGUI dashboard (http://localhost:8081, opens by itself)   2) live arrow-key trader   3) close-all
rem The Streamlit launcher is untouched; this is the NiceGUI version of it.
"%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe" -w new new-tab --title "NiceGUI dashboard" cmd /k "%~dp0..\NiceGUI_app\start_nicegui.cmd" ; new-tab --title "Live arrow trader" cmd /k "%~dp0start_live_arrow.cmd" ; new-tab --title "Close all" cmd /k "%~dp0start_close_all.cmd" ; focus-tab -t 0
if errorlevel 1 pause
