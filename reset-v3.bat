@echo off
setlocal
set "PVOM_DB=%~dp0data\v3-demo.db"
call "%~dp0reset-demo.bat"
exit /b %errorlevel%
