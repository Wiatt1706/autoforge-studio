@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在你当前真实 Windows 桌面启动 AutoForge Studio...
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
pause
