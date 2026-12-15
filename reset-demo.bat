@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在重置演示数据（自动探测 8000-8029 端口）...
python backend\reset_client.py
echo 重置完成。
pause
