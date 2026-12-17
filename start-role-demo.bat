@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title PV Operations - Role Demo
set "PV_UI_PY="
if exist "%~dp0runtime\python.exe" set "PV_UI_PY=%~dp0runtime\python.exe"
if defined PV_UI_PY goto run
set "PV_RUNTIME="
if exist "%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\selected-framework" set /p PV_RUNTIME=<"%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\selected-framework"
if defined PV_RUNTIME if exist "%PV_RUNTIME%\dependencies\python\python.exe" set "PV_UI_PY=%PV_RUNTIME%\dependencies\python\python.exe"
if not defined PV_UI_PY if exist "%~dp0.venv\Scripts\python.exe" set "PV_UI_PY=%~dp0.venv\Scripts\python.exe"
if defined PV_UI_PY goto run
where py.exe >nul 2>nul
if not errorlevel 1 (
  for /f "delims=" %%P in ('py.exe -3 -c "import sys; print(sys.executable)"') do set "PV_UI_PY=%%P"
)
if not defined PV_UI_PY set "PV_UI_PY=python.exe"
:run
"%PV_UI_PY%" -c "import sys,sqlite3;sys.exit(sys.version_info<(3,10))"
if errorlevel 1 goto missing
echo 请选择演示身份后登录，切换身份时保留场站模拟数据。
echo 按 Ctrl+C 结束本次演示，关闭后本轮账号与模拟数据失效。
"%PV_UI_PY%" -B -u backend\role_demo.py
if errorlevel 1 pause
exit /b
:missing
echo 请安装 Python 3.10 或更高版本后重试。
pause
exit /b 1
