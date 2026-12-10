"""--auto-restart (hot reload):
  * Only the screen code changed (live_tab, history_tab, rules_tab, theme, views, legacy): the modules are reloaded inside the
    running program and every open browser page refreshes itself. The live feed, the engine and the recording keep running.
  * Anything else changed (engine, option-chain code, rules code ...): running threads hold the old code, so the program
    restarts (start_nicegui.cmd starts it again).

--auto-restart (old text): after a `git pull` (or any edit of the program files) the app restarts itself, and the open browser page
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


# ---------------- hot reload of the screen code ----------------
UI_MODULES = ("NiceGUI_app.legacy", "NiceGUI_app.views", "NiceGUI_app.theme", "NiceGUI_app.rules_tab",
              "NiceGUI_app.live_tab", "NiceGUI_app.history_tab")   # in dependency order
UI_FILES = {name.split(".")[1] + ".py" for name in UI_MODULES}


def classify(before, after, root=ROOT):
    """'none', 'ui' (only screen files changed) or 'restart' (anything else changed, was added or removed)."""
    changed = {path for path in set(before) | set(after) if before.get(path) != after.get(path)}
    if not changed:
        return "none"
    ui_dir = str(Path(root) / "NiceGUI_app")
    only_ui = all(Path(p).parent == Path(ui_dir) and Path(p).name in UI_FILES for p in changed)
    return "ui" if only_ui else "restart"


def reload_ui():
    """Reload the screen modules in place. Raises (and leaves the old pages working) if a file has an error."""
    import importlib
    import sys
    for name in UI_MODULES:
        if name in sys.modules:
            importlib.reload(sys.modules[name])


async def hot_reload_loop(stop_engine, refresh_pages, interval=1.0):
    """Runs inside the web server's event loop. Screen-only change -> reload modules + refresh pages; other change -> restart."""
    import asyncio
    loop = asyncio.get_running_loop()
    before = await loop.run_in_executor(None, snapshot)
    while True:
        await asyncio.sleep(interval)
        now = await loop.run_in_executor(None, snapshot)
        if now == before:
            continue
        while True:                                  # wait until the files stop changing (a pull writes many)
            await asyncio.sleep(QUIET_SECONDS)
            again = await loop.run_in_executor(None, snapshot)
            if again == now:
                break
            now = again
        kind = classify(before, now)
        before = now
        if kind == "restart":
            try:
                stop_engine()
            finally:
                print("Program files changed: restarting...", flush=True)
                time.sleep(0.5)   # let the WebSocket close reach 5paisa
                os._exit(RESTART_CODE)
        if kind == "ui":
            try:
                reload_ui()
            except Exception as error:               # a half-written file: keep the old screen, try again at the next change
                print(f"Screen code not reloaded: {error!r}", flush=True)
                continue
            print("Screen code reloaded; refreshing the open pages.", flush=True)
            refresh_pages()
