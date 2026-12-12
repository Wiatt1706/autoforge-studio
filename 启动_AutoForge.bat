@echo off
chcp 65001 >nul
cd /d "%~dp0"
if /i "%~1"=="admin" (
    powershell -NoProfile -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File \"%~dp0scripts\start.ps1\"'"
    exit /b
)
if /i "%~1"=="tray" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" -Tray
    exit /b
)
if /i "%~1"=="dev" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\dev.ps1" -Restart
    exit /b
)
if /i "%~1"=="dev-stop" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\dev.ps1" -Stop
    exit /b
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" %*
if errorlevel 1 pause
