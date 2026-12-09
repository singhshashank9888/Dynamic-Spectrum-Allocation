# CogniShield

Windows desktop application for RF and Wi-Fi monitoring, AI anomaly detection and a
local device trust list.

## Install on a new computer (end users)

1. Run `CogniShield-Setup-<version>.exe` and click Next, Next, Install, Finish.
2. Start **CogniShield** from the Start Menu or the desktop shortcut.
3. Optional, only for the RTL-SDR dongle: tick "Set up the RTL-SDR USB driver" on the last
   wizard page and follow the short guide (Zadig, one time per computer).

No Python needed. To create the setup file yourself, see `installer/README.md`
(double-click `build_installer.bat` on a Windows PC).

## Run from source (developers)

1. Install Python 3.12.
2. Double-click `setup_development.bat`.
3. Double-click `run_cognishield.bat`.

Tests: `.venv\Scripts\python.exe -m pytest -q` (38 tests, no hardware needed).
Self-check of the whole pipeline: `python -m app.main --selftest`.

## How to use it

- **First start**: create the admin account (username + password). You get a one-time
  **recovery code**: write it down, it is the only way to reset a forgotten password.
  Every later start asks for the login. The **Lock** button (top right) hides the window and asks
  for the password again; scans keep running.
- **Monitor tab / RF Spectrum**: choose a band (default 88-108 MHz) and press Start. The first 40
  sweeps teach the AI what is normal for that band, so keep the environment stable. Click the graph
  to see the power, the score (dB above the noise floor) and the AI verdict for that frequency.
  "Relearn baseline" starts the learning again. Tick **Simulation** to work without the dongle
  ("Inject test anomaly" adds a fake rogue carrier at 101.7 MHz).
- **Monitor tab / Wi-Fi Networks**: "Scan now" or auto-scan. **Double-click a row** (or press
  Details) to open the device window: Device ID (e.g. `CS-1A2B-3C4D`), BSSID, trusted or not, signal,
  estimated distance, first/last seen, and the admin's own **location** and **notes**. Trust / Untrust
  is available there and in the table.
- **Admin / Database tab**: browse alerts, sweep history, Wi-Fi devices and the audit log (every
  login, failed login, trust change and export), search, export to CSV, change your password.
  Password hashes can never be browsed.

## Where files live

| | Development | Installed |
|---|---|---|
| Program | project folder | `C:\Program Files\CogniShield` |
| Database + logs | `data/` in the project | `%LOCALAPPDATA%\CogniShield` |

## Main editable files

| File | Purpose |
|---|---|
| `app/main.py` | Starts the application (logging, error dialog, `--selftest`) |
| `app/paths.py` | Where program files and user data live (development vs installed) |
| `app/ui/main_window.py` | Main window: Monitor + Admin tabs, Lock button |
| `app/ui/login_dialog.py` | First-run admin setup, login, password reset |
| `app/ui/admin_panel.py` | Database viewer, audit log, account page |
| `app/ui/device_dialog.py` | Wi-Fi device details window |
| `app/ui/dashboard.py` | Monitor tab and alerts list |
| `app/ui/rf_monitor.py` | RF monitor screen + worker thread that feeds the AI |
| `app/ui/wifi_monitor.py` | Wi-Fi monitor screen |
| `app/hardware/rtl_sdr.py` | RTL-SDR control (and simulator) |
| `app/monitoring/spectrum.py` | Spectrum processing |
| `app/monitoring/wifi_scanner.py` | Wi-Fi discovery |
| `app/ai/anomaly_detection.py` | Isolation Forest + per-frequency baseline |
| `app/security/auth.py` | Admin accounts, password hashing, lockout, recovery code |
| `app/security/device_trust.py` | Device trust |
| `app/database/database.py` | Database |
| `installer/` | Windows installer (PyInstaller + Inno Setup) |

## Development rule

Keep UI, hardware, monitoring, AI, security, and database code separate.
See [docs/PROJECT_REVIEW.md](docs/PROJECT_REVIEW.md) for what was checked, what was fixed and
what is still not verified.

## Limits

- The login protects the program and its data views. It does not encrypt the database file; use
  Windows BitLocker and do not share your Windows account for that.
- A Wi-Fi scan cannot read GPS, so a device's location is entered by the admin.
- The AI is unsupervised: it flags what differs from the learned normal. It cannot tell who a
  transmitter belongs to or whether it is malicious.
- Device trust is a manual BSSID allow-list, not cryptographic authentication. There is no
  automatic quarantine.
- Windows Wi-Fi scanning uses `netsh` and needs Location services turned on. Raw monitor-mode
  sniffing (Scapy + AR9271) works on Linux only.
