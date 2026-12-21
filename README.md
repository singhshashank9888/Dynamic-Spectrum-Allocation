# CogniShield

Windows desktop application for RF and Wi-Fi monitoring, anomaly detection,
and device trust.

## Quick start

1. Install Python 3.12.
2. Double-click `setup_development.bat`.
3. Double-click `run_cognishield.bat`.

## Main editable files

| File | Purpose |
|---|---|
| `app/main.py` | Starts the application |
| `app/ui/dashboard.py` | Main dashboard |
| `app/ui/rf_monitor.py` | RF monitor screen |
| `app/ui/wifi_monitor.py` | Wi-Fi monitor screen |
| `app/hardware/rtl_sdr.py` | RTL-SDR control |
| `app/monitoring/spectrum.py` | Spectrum processing |
| `app/monitoring/wifi_scanner.py` | Wi-Fi discovery |
| `app/ai/anomaly_detection.py` | ML anomaly detection |
| `app/security/device_trust.py` | Device trust |
| `app/database/database.py` | Database |

## Development rule

Keep UI, hardware, monitoring, AI, security, and database code separate.
Do not put the whole project into one Python file.

## Important

The final Windows installer will be built only after the hardware and
monitoring pipeline is stable.


## RF Monitor

Scans a radio band with an RTL-SDR dongle and ranks the channels from quietest (best) to busiest.

![RF Monitor after a real scan of 88 to 108 MHz](docs/rf_monitor_screenshot.png)

**Run:** plug in the dongle, run `pip install -r requirements.txt`, start `run_cognishield.bat`, and open the **RF Monitor** tab. Tick **Use fake data** to try it without a dongle.

**How it works:** the band is scanned in 13 hops, the power is estimated with the Welch method, and it is split into 100 channels of 200 kHz. Each channel gets a score from its power and how often it is busy. The lowest score is the best channel. Results match the SDR++ viewer.

**Limit:** an RTL-SDR tunes from about 24 MHz to 1.7 GHz, so it cannot see 2.4 GHz Wi-Fi. We demonstrate the method on the FM band.

*Code: `app/hardware/rtl_sdr.py`, `app/monitoring/spectrum.py`, `app/ui/rf_monitor.py`.*
