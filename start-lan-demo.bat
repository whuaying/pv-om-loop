@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PVOM_HOST=0.0.0.0
echo 正在以局域网演示模式启动，手机需与电脑连接同一受信任网络...
python backend\server.py
pause
