@echo off
"%LOCALAPPDATA%\Microsoft\WindowsApps\wt.exe" -w new new-tab cmd /k C:\dev\5paisa\NiceGUI_app\start_nicegui.cmd ; new-tab cmd /k C:\dev\5paisa\Rulebased_trading\start_live_arrow.cmd ; new-tab cmd /k C:\dev\5paisa\Rulebased_trading\start_close_all.cmd ; focus-tab -t 0
if errorlevel 1 pause
