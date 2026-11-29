# Run ONCE:  .\Streaming\install_autostart.ps1     (remove again with:  .\Streaming\install_autostart.ps1 -Remove)
param([switch] $Remove)
$link = Join-Path ([Environment]::GetFolderPath("Startup")) "NIFTY dashboard.lnk"
if ($Remove) { Remove-Item $link -ErrorAction SilentlyContinue; "Removed auto-start."; return }
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($link)
$shortcut.TargetPath = Join-Path $PSScriptRoot "start_dashboard.cmd"
$shortcut.WorkingDirectory = Split-Path -Parent $PSScriptRoot
$shortcut.WindowStyle = 7        # minimized console window
$shortcut.Save()
"Auto-start installed: $link"
