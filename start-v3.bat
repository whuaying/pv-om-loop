@echo off
cd /d "%~dp0"
set "PVOM_DB=%~dp0data\v3-demo.db"
set "PVOM_HOST=127.0.0.1"
set "PVOM_GATEWAY_CHANNELS="
python backend\server.py
if errorlevel 1 pause
