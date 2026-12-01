COGNISHIELD - START HERE
=========================

This project is a Windows desktop application for RF + Wi-Fi monitoring.

IMPORTANT:
- The files you will edit most often are in the "app" folder.
- Start the program with: run_cognishield.bat
- Do NOT edit files inside .venv, build, or dist if they appear later.

WHERE TO LOOK
-------------
app/main.py                  -> Starts the application
app/ui/dashboard.py          -> Main dashboard screen
app/ui/rf_monitor.py         -> RF monitoring screen
app/ui/wifi_monitor.py       -> Wi-Fi monitoring screen
app/hardware/rtl_sdr.py      -> RTL-SDR connection/control
app/monitoring/spectrum.py   -> Spectrum processing
app/monitoring/wifi_scanner.py -> Wi-Fi scanning
app/ai/anomaly_detection.py  -> AI/ML anomaly detection
app/security/device_trust.py -> Device trust logic
app/database/database.py     -> Local database
config/settings.json         -> Simple project settings

TEAM RULE
---------
If you are adding a feature, put the code in the folder that matches
the feature instead of putting everything into main.py.

CURRENT STATUS
--------------
This is the beginner-friendly project skeleton. Hardware integration,
ML logic, and the final installer are developed step-by-step.
