COGNISHIELD - START HERE
=========================

This project is a Windows desktop application for RF + Wi-Fi monitoring.

JUST WANT TO USE IT?
- Run CogniShield-Setup-<version>.exe (Next, Next, Install, Finish).
- To create that setup file: install Python 3.12, then double-click build_installer.bat.
  The script checks for Inno Setup 6 and can install it with winget if missing.

WORKING ON THE CODE?
- Double-click setup_development.bat once, then run_cognishield.bat.
- Do NOT edit files inside .venv, build, or dist.

WHERE TO LOOK
-------------
app/main.py                    -> Starts the application
app/paths.py                   -> Where files live (development vs installed)
app/ui/main_window.py          -> Main window (Monitor + Admin tabs)
app/ui/login_dialog.py         -> Admin setup / login screens
app/ui/admin_panel.py          -> Database viewer + audit log
app/ui/device_dialog.py        -> Wi-Fi device details window
app/ui/dashboard.py            -> Monitor tab + alerts list
app/ui/rf_monitor.py           -> RF monitoring screen + AI worker thread
app/ui/wifi_monitor.py         -> Wi-Fi monitoring screen
app/hardware/rtl_sdr.py        -> RTL-SDR connection/control and simulator
app/monitoring/spectrum.py     -> Spectrum processing
app/monitoring/wifi_scanner.py -> Wi-Fi scanning
app/ai/anomaly_detection.py    -> AI/ML anomaly detection
app/security/auth.py           -> Admin accounts and login
app/security/device_trust.py   -> Device trust logic
app/database/database.py       -> Local database
installer/                     -> Windows installer files
tests/                         -> Automated tests (python -m pytest -q)

TEAM RULE
---------
If you are adding a feature, put the code in the folder that matches
the feature instead of putting everything into main.py.

CURRENT STATUS
--------------
RF spectrum analysis, AI anomaly scoring (Isolation Forest + per-frequency baseline),
click-to-inspect with an AI verdict, Wi-Fi scanning, SQLite history, a live alerts list and a
manual local Wi-Fi access-point trust list are connected and covered by 21 automated tests.
The first 40 RF sweeps after pressing Start are used to learn the baseline.
The program asks for an admin login (created on the first start). The Admin tab shows the
database and an audit log. Double-click a Wi-Fi row for the device details window.
The Windows installer is set up (installer/ + build_installer.bat).

IMPORTANT LIMITATIONS
---------------------
- The trust list is based on BSSID and is not cryptographic authentication.
- Device quarantine / automatic isolation is not implemented.
- The RTL-SDR needs a one-time WinUSB driver (Zadig) on each computer.
- Use the Simulation checkbox to test without the RTL-SDR.
