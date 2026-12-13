@echo off
chcp 65001 >nul
call "%~dp0启动_Runfold.bat" %*
exit /b %errorlevel%
