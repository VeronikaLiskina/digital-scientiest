@echo off
cd /d "%~dp0"
if not exist .env (echo Run Install.cmd first.& pause & exit /b 1)
docker compose -f compose.yaml up -d
if errorlevel 1 (echo Start Docker Desktop and retry.& pause & exit /b 1)
start "" http://localhost:5173
