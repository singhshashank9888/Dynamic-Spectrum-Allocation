# CogniShield Team Guide

## If you are working on the UI
Edit:
- app/ui/

## If you are working on RTL-SDR
Edit:
- app/hardware/rtl_sdr.py
- app/monitoring/spectrum.py

## If you are working on Wi-Fi
Edit:
- app/monitoring/wifi_scanner.py
- app/ui/wifi_monitor.py

## If you are working on AI
Edit:
- app/ai/anomaly_detection.py

## If you are working on device trust
Edit:
- app/security/device_trust.py

## If you are working on file locations / startup
Edit:
- app/paths.py
- app/main.py
- app/selftest.py

## If you are working on the installer
Edit:
- installer/cognishield.spec
- installer/CogniShield.iss
- build_installer.bat

## If you are working on storage
Edit:
- app/database/database.py

## Before pushing
Run:
- run_cognishield.bat
- python -m pytest -q   (all tests must pass)

Keep commits focused on one feature.
