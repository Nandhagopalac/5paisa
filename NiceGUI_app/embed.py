"""The "⚡ Live (fast)" tab of the Streamlit dashboard: the NiceGUI page shown inside Streamlit.

Streamlit starts the NiceGUI app itself (in the background, display only: it does not write history, the
Streamlit dashboard keeps recording) and shows it in a frame. The frame updates by itself, with no Streamlit rerun."""
import atexit
import importlib.util
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT = 8081
LOG = ROOT / "data" / "nicegui.log"
_process = None


def port_open(port=PORT, host="127.0.0.1"):
    with socket.socket() as probe:
        probe.settimeout(0.3)
        return probe.connect_ex((host, port)) == 0


def command(port=PORT):
    return [sys.executable, "-m", "NiceGUI_app.app", "--no-browser", "--no-record", "--port", str(port)]


def installed():
    return importlib.util.find_spec("nicegui") is not None


def ensure_running(port=PORT):
    """Start the NiceGUI app once when nothing listens on its port. Returns 'running', 'starting' or 'missing'."""
    global _process
    if port_open(port):
        return "running"
    if not installed():
        return "missing"
    if _process is None or _process.poll() is not None:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        log = open(LOG, "ab")
        _process = subprocess.Popen(command(port), cwd=ROOT, stdout=log, stderr=log)
        atexit.register(lambda: _process and _process.poll() is None and _process.terminate())
    return "starting"


def render(height=900, port=PORT):
    import streamlit as st
    import streamlit.components.v1 as components

    state = ensure_running(port)
    if state == "missing":
        st.warning("NiceGUI is not installed. Run:  pip install -r NiceGUI_app\\requirements.txt  and restart the dashboard.")
        return
    if state == "starting":
        st.info("Starting the fast live page... it opens in a few seconds. Switch to another tab and back, or press R.")
        return
    st.caption(f"Live updates here do not refresh the page. Open it alone (e.g. half screen): http://localhost:{port}")
    components.iframe(f"http://localhost:{port}", height=height, scrolling=True)
