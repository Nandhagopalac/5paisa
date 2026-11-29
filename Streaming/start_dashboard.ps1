# Starts the NIFTY dashboard and opens it in the browser. Works from any folder.
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
Start-Sleep -Seconds 15          # let Windows finish logging in / network come up
& "$root\.venv_5paisa\Scripts\python.exe" -m streamlit run "$root\Streaming\nifty50_streamlit_app.py"
