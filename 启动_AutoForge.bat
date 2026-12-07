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
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" %*
if errorlevel 1 pause
