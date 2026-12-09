@echo off
title CogniShield - RTL-SDR USB driver setup
echo ==================================================
echo   RTL-SDR USB driver setup  (one time per computer)
echo ==================================================
echo.
echo Looking for a connected RTL-SDR dongle...
echo.
powershell -NoProfile -Command "$d = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -like 'USB\VID_0BDA&PID_283*' }; if ($d) { $d | ForEach-Object { $svc = (Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName 'DEVPKEY_Device_Service' -ErrorAction SilentlyContinue).Data; Write-Host ('  Found: ' + $_.FriendlyName + '  (driver: ' + $svc + ')') }; Write-Host ''; Write-Host '  If the driver is not WinUSB, install it with Zadig (steps below).' } else { Write-Host '  No RTL-SDR dongle detected. Plug it in first.' }"
echo.
echo Steps:
echo   1. Zadig will open in your browser - download and run it.
echo   2. Options ^> List All Devices
echo   3. Select "Bulk-In, Interface (Interface 0)"
echo   4. Choose the WinUSB driver and click Replace Driver
echo   5. Unplug and re-plug the dongle, then start CogniShield.
echo.
echo A full guide is in:  %~dp0RTL-SDR_driver_guide.txt
echo.
start "" "https://zadig.akeo.ie"
start "" notepad "%~dp0RTL-SDR_driver_guide.txt"
pause
