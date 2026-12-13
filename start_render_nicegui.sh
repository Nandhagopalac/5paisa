#!/usr/bin/env bash
# Render start command for the NiceGUI app only (no Streamlit).
#   Start command:  bash start_render_nicegui.sh
# Put your config.ini in Render as a Secret File named config.ini; it is copied next to the code because the app reads
# ./config.ini (and writes the new access token there).
export PYTHONPATH="$PWD:$PYTHONPATH"
if [ -f /etc/secrets/config.ini ]; then
  cp /etc/secrets/config.ini config.ini
fi
exec python -m NiceGUI_app.app --feed websocket --no-browser --port "${PORT:-8081}"
