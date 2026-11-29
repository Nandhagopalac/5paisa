# Rule-based trader launcher.  Paper mode by default (nothing is sent):
#   .\Rulebased_trading\trade.ps1
# Test outside market hours (never sends; pretends the BUY streak just happened):
#   .\Rulebased_trading\trade.ps1 -Test -Side CE -Spot 25600
# Real market orders (still asks for a keypress every time):
#   .\Rulebased_trading\trade.ps1 -Live
param([switch] $Live, [switch] $Test, [ValidateSet('CE','PE')] [string] $Side = 'CE', [double] $Spot = 0)
$root   = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv_5paisa\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $python)) { Write-Error "Python environment not found: $python"; exit 1 }
$arguments = @("-u", "-m", "Rulebased_trading.trader")
if ($Live) { $arguments += "--live" }
if ($Test) { $arguments += @("--test", "--test-side", $Side) }
if ($Spot -gt 0) { $arguments += @("--spot", $Spot) }
Set-Location $root
& $python @arguments
