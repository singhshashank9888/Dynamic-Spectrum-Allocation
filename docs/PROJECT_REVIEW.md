# CogniShield review and fix report (version 1.1.0)

## New in this version

- **Admin login**: first start creates the admin account; every start asks for the login. Passwords are
  stored only as salted PBKDF2-SHA256 hashes. 5 wrong attempts lock the login for 60 s. A one-time recovery
  code resets a forgotten password. **Lock** button in the window. All logins, failures, trust changes and
  exports go to an **audit log**.
- **Admin / Database tab**: alerts, sweep history, Wi-Fi devices, audit log; search, paging, CSV export.
  The `admin_accounts` table (password hashes) cannot be browsed.
- **Wi-Fi device window** (double-click a row): Device ID (`CS-XXXX-XXXX`, derived from the BSSID), BSSID,
  trusted / not trusted (changeable), randomized-MAC hint, signal, rough distance, first/last seen, plus
  admin-entered location and notes. A scan cannot read GPS, so the location is typed in by the admin.
- Databases from older versions are upgraded automatically (new columns).

## Wi-Fi "no networks" although networks exist

`netsh wlan show networks` only prints the list Windows cached from its last background scan, and that list
is sometimes empty. Now the scanner (1) asks Windows for a fresh scan, (2) retries up to 3 times, and (3) the
window keeps showing the previous good list (marked "cached") for 3 minutes instead of an empty table.
The fresh-scan request uses the Windows WLAN API (`wlanapi`); if it ever fails it switches itself off and the
plain netsh scan still works. Set `COGNISHIELD_NO_WLAN_SCAN=1` to switch it off by hand.

## The laptop freeze (screen stuck, power button needed)

The cause could not be proven from here: there is no crash log from that moment. Likely contributors were
addressed, and the next time the log will show more:

| Measure | Why |
|---|---|
| Only one copy of the program can run | two copies would fight over the RTL-SDR and the database |
| Frames are never queued faster than the window draws them | a busy window could let memory grow without limit |
| Watchdog: warns after 20 s and stops the scan after 60 s without data | a dongle that stops answering no longer leaves the program hanging |
| Memory guard: logged every 30 s, scan stopped above 2000 MB | protects the computer from a runaway scan |
| Numeric libraries limited to 2 threads, `freeze_support()` for the frozen exe | avoids CPU spikes and stray child processes |
| Plot downsampling, slower sweep rate (5 per second at most), finished Wi-Fi threads cleaned up | less load |

If it happens again, check `%LOCALAPPDATA%\CogniShield\logs\cognishield.log` (memory lines and errors) and the
Windows Event Viewer (Windows Logs > System) around that time. A freeze of the whole screen can also come from
the USB port or the dongle's driver, which no program can fully prevent: use a USB port directly on the laptop.

## Verification

- 38 automated tests passed (login, lockout, recovery, admin views, device window, Wi-Fi retries, AI, database
  upgrade, full GUI run in simulation).
- The app was frozen with PyInstaller on Linux; the frozen app started and its self-test passed (includes login).

## NOT verified (needs your Windows laptop)

- The Windows build, the Inno Setup compile, the real dongle and the real `netsh` / WLAN API with these changes.
- The memory guard and fresh-scan request use Windows system calls that could only be exercised on Windows.
- AI thresholds on real radio data (tuned on simulated data).

## Known limits

- The login does not encrypt the database file. Use BitLocker and a private Windows account.
- Single admin account. No automatic lock after inactivity (use the Lock button).
- Trust list is a manual BSSID allow-list; no quarantine; installer is unsigned (SmartScreen warning).
- The AI learns from scratch at every Start (about 40 sweeps).
