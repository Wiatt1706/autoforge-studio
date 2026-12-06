@echo off
chcp 65001 >nul
:: 如需自动化操控“向日葵 / 任务管理器 / 管理员权限软件”，请用此脚本启动
powershell -NoProfile -Command "Start-Process powershell -Verb RunAs -ArgumentList '-NoProfile -ExecutionPolicy Bypass -File \"%~dp0start.ps1\"'"
