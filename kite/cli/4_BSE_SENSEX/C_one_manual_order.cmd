@echo off
rem One BSE Sensex market order by hand through the Kite CLI.
start "KITE CLI BSE manual order" /d "%~dp0..\..\.." cmd /k "set KITE_VIA=cli&& .venv_5paisa\Scripts\python.exe -u -m kite.bse.manual_order.place_order"
