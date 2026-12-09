@echo off
title CogniShield Development Setup
cd /d "%~dp0"

echo ==========================================
echo        CogniShield Development Setup
echo ==========================================
echo.

py -3.12 --version >nul 2>nul
if errorlevel 1 (
    echo Python 3.12 was not found.
    echo Install Python 3.12 from python.org ^(tick the "py launcher" option^) and try again.
    echo Newer versions such as 3.14 may not have packages for all libraries yet.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Creating virtual environment...
    py -3.12 -m venv .venv
    if errorlevel 1 goto :fail
)

echo Installing required Python packages...
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
if errorlevel 1 goto :fail

echo.
echo Setup complete.
echo   Run the app:    run_cognishield.bat
echo   Run the tests:  .venv\Scripts\python.exe -m pytest -q
echo   Build the installer (needs Inno Setup): build_installer.bat
pause
exit /b 0

:fail
echo.
echo Setup failed. Read the messages above.
pause
exit /b 1
