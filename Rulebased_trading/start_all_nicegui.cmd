@echo off
"%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe" -w new new-tab cmd /k C:\dev\5paisa\NiceGUI_app\start_nicegui.cmd ; new-tab -d C:\dev\5paisa --title "Auto trader" cmd /k .venv_5paisa\Scripts\python.exe -u -m Rulebased_trading.auto ; new-tab -d C:\dev\5paisa --title "Close all" cmd /k .venv_5paisa\Scripts\python.exe -u -m Rulebased_trading.close_all ; new-tab -d C:\dev\5paisa --title "Stop loss" cmd /k .venv_5paisa\Scripts\python.exe -u -m Rulebased_trading.stoploss ; focus-tab -t 0
if errorlevel 1 pause
