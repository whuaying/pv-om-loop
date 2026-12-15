@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在重置演示数据（自动探测 8000-8029 端口）...
python backend\reset_client.py
if errorlevel 1 (
    echo 重置失败，请核对运行服务和数据库。V3 请使用 reset-v3.bat
    pause
    exit /b 1
)
echo 演示数据已重置，设备台账已保留。需要恢复样例请进入设备台账。
pause
exit /b 0
