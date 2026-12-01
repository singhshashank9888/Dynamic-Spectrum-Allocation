@echo off
title CogniShield Development Setup
cd /d "%~dp0"

echo ==========================================
echo        CogniShield Development Setup
echo ==========================================
echo.

where py >nul 2>nul
if errorlevel 1 (
    echo Python was not found.
    echo Install Python 3.12 from python.org and try again.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    py -3.12 -m venv .venv
)

echo Installing required Python packages...
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt

echo.
echo Setup complete.
echo Now double-click run_cognishield.bat
pause
