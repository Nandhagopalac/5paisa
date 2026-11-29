@echo off
"%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe" -w new new-tab cmd /k C:\dev\5paisa\Streaming\start_dashboard.cmd ; new-tab cmd /k C:\dev\5paisa\Rulebased_trading\start_paper_trading.cmd ; new-tab cmd /k C:\dev\5paisa\Rulebased_trading\start_close_all_practice.cmd ; focus-tab -t 0
if errorlevel 1 pause