@echo off
title NiceGUI dashboard in Docker (http://localhost:8081)
cd /d "%~dp0.."
rem Run this after every git pull: it rebuilds only what changed and restarts the container.
docker compose up -d --build
if errorlevel 1 (
  echo Docker did not start. Is Docker Desktop running, and does config.ini exist in this folder?
  pause
  exit /b 1
)
start "" http://localhost:8081
docker compose logs -f --tail 50
