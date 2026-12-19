@echo off
setlocal
cd /d "%~dp0"
set "PVOM_HOST=127.0.0.1"
set "PVOM_GATEWAY_CHANNELS="
set "PVOM_DB=%~dp0data\v49-demo.db"
set "PVOM_TOKENDANCE_CALLBACK_URL=http://127.0.0.1:8765/api/tokendance/callback"
title PV-OM V4.9
if exist "runtime\python.exe" (
  "runtime\python.exe" -B -X utf8 -u "backend\server.py"
) else (
  python -B -X utf8 -u "backend\server.py"
)
if errorlevel 1 pause
