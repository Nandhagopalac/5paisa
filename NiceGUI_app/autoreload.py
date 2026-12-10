"""--auto-restart: after a `git pull` (or any edit of the program files) the app restarts itself, and the open browser page
reconnects and reloads on its own, so you only refresh once at most. It needs the start_nicegui.cmd loop, which starts the
program again when it exits with RESTART_CODE."""
import os
import threading
import time
from pathlib import Path

RESTART_CODE = 3
ROOT = Path(__file__).resolve().parents[1]
FOLDERS = ("NiceGUI_app", "Option_chain", "Rulebased_trading", "Streaming")
QUIET_SECONDS = 2.0     # wait until the files stop changing (a pull writes many files)


def snapshot(root=ROOT, folders=FOLDERS):
    """{path: modified time} of every .py file the app runs."""
    found = {}
    for folder in folders:
        for path in (Path(root) / folder).rglob("*.py"):
            if "__pycache__" in path.parts:
                continue
            try:
                found[str(path)] = path.stat().st_mtime
            except OSError:
                pass
    return found


def watch(stop=None, on_change=None, interval=1.0, root=ROOT, folders=FOLDERS):
    """Blocks; returns True once the program files changed and stayed unchanged for QUIET_SECONDS."""
    before = snapshot(root, folders)
    while not (stop and stop.is_set()):
        time.sleep(interval)
        now = snapshot(root, folders)
        if now == before:
            continue
        while True:                       # changed: wait for it to settle
            time.sleep(QUIET_SECONDS)
            again = snapshot(root, folders)
            if again == now:
                break
            now = again
        if on_change:
            on_change()
        return True
    return False


def start(stop_engine):
    """Watch in the background; on a change stop the engine and exit with RESTART_CODE."""
    def run():
        if watch():
            try:
                stop_engine()
            finally:
                print("Program files changed: restarting...", flush=True)
                os._exit(RESTART_CODE)
    threading.Thread(target=run, daemon=True).start()
