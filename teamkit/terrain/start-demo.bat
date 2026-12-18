@echo off
setlocal
cd /d "%~dp0..\.."
python -B -m teamkit.terrain.demo --serve
if errorlevel 1 pause
