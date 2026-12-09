@echo off
title CogniShield
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Development environment is not set up.
    echo Please run setup_development.bat first.
    pause
    exit /b 1
)

.venv\Scripts\python.exe -m app.main
if errorlevel 1 pause
