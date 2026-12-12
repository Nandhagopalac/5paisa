@echo off
"%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe" -w new new-tab cmd /k C:\dev\5paisa\Streaming\start_dashboard.cmd ; new-tab -d C:\dev\5paisa --title "Arrow trader" cmd /k .venv_5paisa\Scripts\python.exe -u -m Rulebased_trading.hotkey --live ; new-tab -d C:\dev\5paisa --title "Close all" cmd /k .venv_5paisa\Scripts\python.exe -u -m Rulebased_trading.close_all ; focus-tab -t 0
if errorlevel 1 pause
