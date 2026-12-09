@echo off
setlocal EnableExtensions
title CogniShield - Build Windows Installer
cd /d "%~dp0"

echo ==================================================
echo              COGNISHIELD INSTALLER BUILDER
echo ==================================================
echo This creates a Windows GUI Setup.exe.
echo The black window is only the developer build process;
echo the generated Setup.exe opens a graphical installer wizard.
echo.

rem ---- 1. Check Python 3.12 ---------------------------------------------
echo [1/6] Checking Python 3.12...
py -3.12 --version
if errorlevel 1 (
    echo ERROR: Python 3.12 was not found.
    echo Install Python 3.12 from https://www.python.org/downloads/
    goto :fail
)

rem ---- 2. Reuse the isolated build environment --------------------------
if not exist ".venv-build\Scripts\python.exe" (
    echo [2/6] Creating the isolated build environment for the first time...
    py -3.12 -m venv .venv-build
    if errorlevel 1 goto :fail
) else (
    echo [2/6] Reusing the existing isolated build environment...
)

echo Checking required package versions...
echo Already-satisfied packages will be kept; only missing or incompatible
echo requirements will be installed or updated.
".venv-build\Scripts\python.exe" -m pip --disable-pip-version-check install -r requirements-build.txt
if errorlevel 1 goto :fail
".venv-build\Scripts\python.exe" -m pip check
if errorlevel 1 goto :fail

rem ---- 3. Tests ----------------------------------------------------------
echo.
echo [3/6] Running automated tests...
".venv-build\Scripts\python.exe" -m pytest -q
if errorlevel 1 (
    echo ERROR: Tests failed. No installer will be created.
    goto :fail
)

rem ---- 4. Build and self-check ------------------------------------------
echo.
echo [4/6] Building CogniShield...
".venv-build\Scripts\python.exe" -m PyInstaller installer\cognishield.spec --noconfirm --clean --distpath dist --workpath build
if errorlevel 1 goto :fail

if not exist "dist\CogniShield\CogniShield.exe" (
    echo ERROR: PyInstaller did not create dist\CogniShield\CogniShield.exe
    goto :fail
)

echo Running packaged application self-check...
"dist\CogniShield\CogniShield.exe" --selftest
if errorlevel 1 (
    echo ERROR: Packaged app self-check failed.
    echo Check "%LOCALAPPDATA%\CogniShield\selftest.txt"
    goto :fail
)

rem ---- 5. Find Inno Setup; install only if missing -----------------------
echo.
echo [5/6] Checking Inno Setup compiler...
call :find_iscc
if defined ISCC goto :compile

where winget.exe >nul 2>nul
if errorlevel 1 (
    echo ERROR: Inno Setup is missing and winget is unavailable.
    echo Install Inno Setup from https://jrsoftware.org/isdl.php
    start "" "https://jrsoftware.org/isdl.php"
    goto :fail
)

echo Inno Setup is not installed. Installing it once via winget...
winget install --id JRSoftware.InnoSetup -e --source winget --accept-package-agreements --accept-source-agreements
if errorlevel 1 (
    echo ERROR: Inno Setup installation failed.
    goto :fail
)
call :find_iscc
if not defined ISCC (
    echo ERROR: Inno Setup was installed but ISCC.exe was not found.
    echo Restart this window and run the builder again.
    goto :fail
)

:compile
rem ---- 6. Compile GUI Setup.exe ------------------------------------------
echo.
echo [6/6] Compiling the graphical CogniShield Setup wizard...

rem Avoid fragile nested FOR /F quoting. Write the version to a temp file.
".venv-build\Scripts\python.exe" -c "import app; print(app.__version__)" > "%TEMP%\cognishield_version.txt"
if errorlevel 1 (
    echo ERROR: Could not read the application version.
    goto :fail
)
set "VER="
set /p VER=<"%TEMP%\cognishield_version.txt"
del "%TEMP%\cognishield_version.txt" >nul 2>nul
set "VER=%VER:"=%"
if not defined VER (
    echo ERROR: Application version is empty.
    goto :fail
)

if not exist "installer\Output" mkdir "installer\Output"
"%ISCC%" /DMyAppVersion=%VER% installer\CogniShield.iss
if errorlevel 1 (
    echo ERROR: Inno Setup could not compile the installer.
    goto :fail
)

if not exist "installer\Output\Setup.exe" (
    echo ERROR: Setup.exe was not created.
    goto :fail
)

echo.
echo ==================================================
echo SUCCESS: installer\Output\Setup.exe
echo ==================================================
echo This is a graphical Windows Setup wizard, not a console installer.
start "" "installer\Output"
exit /b 0

:find_iscc
set "ISCC="
if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if exist "%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 7\ISCC.exe"
if exist "%ProgramFiles%\Inno Setup 7\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 7\ISCC.exe"
if exist "%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 7\ISCC.exe"
if not defined ISCC (
    for /f "delims=" %%I in ('where ISCC.exe 2^>nul') do if not defined ISCC set "ISCC=%%I"
)
exit /b 0

:fail
echo.
echo ==================================================
echo BUILD FAILED - review the message above.
echo ==================================================
echo The source project is unchanged; no partial Setup.exe is presented.
pause
exit /b 1
