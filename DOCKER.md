# NiceGUI dashboard in Docker

Needs Docker Desktop (Windows) or Docker + the compose plugin (Linux).

**Every time (also after each `git pull origin main`):**

    docker compose up -d --build        # or double-click NiceGUI_app\start_docker.cmd

Only the code layer is rebuilt, so it takes seconds. Then open http://localhost:8081.

- `docker compose logs -f` shows the log, `docker compose down` stops it, `docker compose ps` shows the health.
- `config.ini` must exist in this folder before the first start (Docker would otherwise make a folder of that name).
  It is mounted into the container, never copied into the image. The daily 5paisa login is still done on your computer
  (`Authentication\Authentication.py`); the container reads the token from the same file.
- `data/` (history, journal, stop-loss state) and `Rulebased_trading/entry_rules.csv` (your rules) are shared with your
  computer, so they survive rebuilds and the trader windows keep reading the same rules and live snapshot.
- Do not run the container and `start_nicegui.cmd` at the same time (both use port 8081 and both record).
- The page has no password. The compose file publishes it on 127.0.0.1 only. On a VPS keep it that way and open it through an
  SSH tunnel (`ssh -L 8081:127.0.0.1:8081 user@server`).

**Moving to a Linux VPS:** install Docker, `git clone`, copy `config.ini` over once, `docker compose up -d --build`.
Register the VPS's fixed IP with 5paisa (this fixes "IP not authorized").
