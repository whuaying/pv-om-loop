@echo off
chcp 65001 >nul
title 沙戈荒光伏智能巡检闭环演示系统
cd /d "%~dp0"
echo.
echo ================================================================
echo   沙戈荒光伏智能巡检闭环演示系统
echo   首次启动会自动创建 data\demo.db，无需安装第三方依赖
echo ================================================================
echo.
python backend\server.py
if errorlevel 1 (
  echo.
  echo 启动失败，请确认已安装 Python 3.10+，并加入 PATH。
  pause
)
