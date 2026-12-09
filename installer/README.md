# Windows installer

The installer is a normal setup wizard (Next, Next, Install, Finish). It installs
CogniShield as its own app with a Start Menu entry, an optional desktop shortcut and
an uninstaller. Python does not need to be installed on the target computer.

## Build it (on a Windows PC, once)

1. Install Python 3.12 (python.org).
2. Double-click `build_installer.bat` in the project root. It checks for Inno Setup 6 and,
   if missing, offers to install it using the official winget package. If winget is not
   available, it opens the official Inno Setup download page.

The script creates a clean build environment, runs the tests, builds the app with
PyInstaller, runs the app's self-check on the finished build, and compiles the installer:

    installer\Output\Setup.exe

Copy that single file to any Windows 10/11 64-bit computer and run it.

## What the wizard shows

Welcome, notice (licence), requirements page, install folder, Start Menu folder, shortcut
choice, ready to install, progress (with an automatic self-check), and a finish page with
"Launch CogniShield" and "Set up the RTL-SDR USB driver" options.

## Where things go on the target computer

| What | Where |
|---|---|
| Program | `C:\Program Files\CogniShield` |
| Database, logs, self-test result | `%LOCALAPPDATA%\CogniShield` |
| RTL-SDR driver DLLs | inside the program folder (`_internal\drivers`) |

Uninstall: Windows Settings > Apps, or the Start Menu entry. It asks whether to delete the
saved data too.

## Files here

| File | Purpose |
|---|---|
| `cognishield.spec` | PyInstaller recipe (what goes into the app) |
| `CogniShield.iss` | Inno Setup wizard definition |
| `license.txt`, `before_install.txt` | pages shown in the wizard |
| `install_rtlsdr_driver.bat`, `RTL-SDR_driver_guide.txt` | one-time USB driver helper |

## Notes

- The RTL-SDR requires the WinUSB driver (Zadig) on each Windows computer; the installer
  includes the existing helper and guide.
- The AR9271 USB Wi-Fi adapter's Windows driver is not bundled as a working Windows 11
  package. The Microsoft Catalog entry is a legacy 2010 package and has not been validated
  on Windows 10/11. Its status and exact hardware ID are documented in `drivers/AR9271`.
  CogniShield can use the laptop's built-in Wi-Fi adapter without the AR9271.
- The Windows build leaves out Scapy (monitor-mode sniffing only works on Linux). Wi-Fi
  scanning on Windows uses `netsh`.
- Unsigned installers can trigger a SmartScreen warning ("More info" > "Run anyway").
  Signing needs a code-signing certificate.
