"""
Wi-Fi discovery and basic suspicious-access-point checks.

Windows uses the native WLAN service through netsh; it does not require
monitor mode or the optional AR9271 USB adapter driver. Linux can use Scapy
with a monitor-mode interface.
"""
from __future__ import annotations

import locale
import logging
import os
import platform
import re
import subprocess
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

NETSH_ATTEMPTS = 3            # tries before reporting "no networks"
NETSH_RETRY_DELAY_S = 2.0
WLAN_SCAN_WAIT_S = 3.0        # time Windows needs to finish a fresh scan
_WLAN_TRIGGER_DISABLED = False


def trigger_wlan_scan() -> bool:
    """
    Windows only: ask every Wi-Fi adapter for a fresh scan (WlanScan). Returns True if at least
    one adapter accepted the request. Any problem disables this helper; the plain netsh scan
    still works without it.
    """
    global _WLAN_TRIGGER_DISABLED
    if os.name != "nt" or _WLAN_TRIGGER_DISABLED or os.environ.get("COGNISHIELD_NO_WLAN_SCAN"):
        return False
    try:
        import ctypes
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                        ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

        class InterfaceInfo(ctypes.Structure):          # WLAN_INTERFACE_INFO (532 bytes)
            _fields_ = [("InterfaceGuid", GUID), ("Description", ctypes.c_wchar * 256),
                        ("State", wintypes.DWORD)]

        class InterfaceList(ctypes.Structure):          # WLAN_INTERFACE_INFO_LIST
            _fields_ = [("Count", wintypes.DWORD), ("Index", wintypes.DWORD),
                        ("Items", InterfaceInfo * 1)]

        api = ctypes.WinDLL("wlanapi")
        api.WlanOpenHandle.argtypes = [wintypes.DWORD, ctypes.c_void_p,
                                       ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.HANDLE)]
        api.WlanEnumInterfaces.argtypes = [wintypes.HANDLE, ctypes.c_void_p,
                                           ctypes.POINTER(ctypes.POINTER(InterfaceList))]
        api.WlanScan.argtypes = [wintypes.HANDLE, ctypes.POINTER(GUID), ctypes.c_void_p,
                                 ctypes.c_void_p, ctypes.c_void_p]
        api.WlanFreeMemory.argtypes = [ctypes.c_void_p]
        api.WlanCloseHandle.argtypes = [wintypes.HANDLE, ctypes.c_void_p]

        version, handle = wintypes.DWORD(), wintypes.HANDLE()
        if api.WlanOpenHandle(2, None, ctypes.byref(version), ctypes.byref(handle)) != 0:
            return False
        accepted = 0
        try:
            interfaces = ctypes.POINTER(InterfaceList)()
            if api.WlanEnumInterfaces(handle, None, ctypes.byref(interfaces)) == 0:
                try:
                    base = ctypes.addressof(interfaces.contents.Items)
                    for i in range(interfaces.contents.Count):
                        info = InterfaceInfo.from_address(base + i * ctypes.sizeof(InterfaceInfo))
                        if api.WlanScan(handle, ctypes.byref(info.InterfaceGuid), None, None, None) == 0:
                            accepted += 1
                finally:
                    api.WlanFreeMemory(interfaces)
        finally:
            api.WlanCloseHandle(handle, None)
        return accepted > 0
    except Exception:                                    # noqa: BLE001
        logger.warning("Fresh Wi-Fi scan request failed; using cached results only", exc_info=True)
        _WLAN_TRIGGER_DISABLED = True
        return False


@dataclass
class AccessPoint:
    ssid: str
    bssid: str
    channel: Optional[int] = None
    signal_dbm: Optional[float] = None
    security: str = "Unknown"
    last_seen: float = field(default_factory=time.time)

    @property
    def band(self) -> str:
        if self.channel is None:
            return "?"
        return "2.4 GHz" if self.channel <= 14 else "5 GHz"

    @property
    def is_open(self) -> bool:
        return self.security.lower() in ("open", "none")


class WiFiScanError(RuntimeError):
    pass


class WiFiScanner:
    def __init__(self, backend: str = "auto", interface: Optional[str] = None) -> None:
        self.interface = interface
        self.last_raw = ""
        if backend == "auto":
            backend = "netsh" if platform.system() == "Windows" else "scapy"
        if backend not in ("netsh", "scapy"):
            raise ValueError("backend must be 'auto', 'netsh' or 'scapy'")
        if backend == "scapy" and not interface:
            raise WiFiScanError("The scapy backend needs a monitor-mode interface name.")
        self.backend = backend

    def scan(self, duration: float = 6.0, hop_channels: bool = True) -> List[AccessPoint]:
        if self.backend == "netsh":
            aps = self._scan_netsh()
        else:
            aps = self._scan_scapy(duration, hop_channels)
        aps.sort(key=lambda a: a.signal_dbm if a.signal_dbm is not None else -999, reverse=True)
        return aps

    @staticmethod
    def _run_windows_command(args: List[str], timeout: int = 15) -> subprocess.CompletedProcess:
        # "mbcs" uses the active Windows ANSI code page; UTF-8 can corrupt
        # localized netsh output on some Windows installations.
        encoding = "mbcs" if platform.system() == "Windows" else locale.getpreferredencoding(False)
        kwargs = dict(capture_output=True, text=True, timeout=timeout, errors="replace")
        if platform.system() == "Windows":
            kwargs["encoding"] = encoding
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        else:
            kwargs["encoding"] = encoding
        return subprocess.run(args, **kwargs)

    def _windows_diagnostics(self) -> str:
        details = []
        try:
            interfaces = self._run_windows_command(["netsh", "wlan", "show", "interfaces"])
            if interfaces.stdout.strip():
                details.append("WLAN interfaces:\n" + interfaces.stdout.strip())
            elif interfaces.stderr.strip():
                details.append("Interface query: " + interfaces.stderr.strip())
        except (OSError, subprocess.TimeoutExpired) as exc:
            details.append(f"Interface query failed: {exc}")

        try:
            service = self._run_windows_command(["sc.exe", "query", "WlanSvc"], timeout=8)
            service_text = (service.stdout or service.stderr).strip()
            if service_text:
                details.append("WLAN AutoConfig service:\n" + service_text)
        except (OSError, subprocess.TimeoutExpired) as exc:
            details.append(f"WLAN service query failed: {exc}")
        return "\n\n".join(details)

    def _scan_netsh(self) -> List[AccessPoint]:
        """
        `netsh` only shows the list Windows cached from its last background scan, and that
        list is sometimes empty (adapter just woke up, scan in progress). So: ask Windows for
        a fresh scan, and retry a few times before reporting "no networks".
        """
        aps: List[AccessPoint] = []
        command = ["netsh", "wlan", "show", "networks", "mode=bssid"]
        for attempt in range(NETSH_ATTEMPTS):
            last_attempt = attempt == NETSH_ATTEMPTS - 1
            if attempt:
                time.sleep(NETSH_RETRY_DELAY_S)
            if trigger_wlan_scan():
                time.sleep(WLAN_SCAN_WAIT_S)
            try:
                res = self._run_windows_command(command, timeout=25)
            except (OSError, subprocess.TimeoutExpired) as exc:
                if last_attempt:
                    raise WiFiScanError(f"Windows Wi-Fi scan could not run: {exc}") from exc
                continue

            out = (res.stdout or "").strip()
            error = (res.stderr or "").strip()
            self.last_raw = out or error
            if res.returncode != 0:
                message = error or out or f"netsh exited with code {res.returncode}"
                if last_attempt or "permission" in message.lower():     # retrying cannot fix permissions
                    diagnostic = self._windows_diagnostics()
                    raise WiFiScanError(message + ("\n\n" + diagnostic if diagnostic else ""))
                continue
            aps = self._parse_netsh(out)
            if aps:
                break

        if not aps:
            diagnostic = self._windows_diagnostics()
            self.last_raw = (self.last_raw + ("\n\n" if self.last_raw and diagnostic else "") + diagnostic).strip()
        return aps

    @staticmethod
    def _parse_netsh(text: str) -> List[AccessPoint]:
        """Parse netsh's SSID/BSSID blocks, tolerating whitespace and case."""
        aps: List[AccessPoint] = []
        ssid, auth, enc = "", "Unknown", ""
        cur: Optional[AccessPoint] = None

        def flush() -> None:
            nonlocal cur
            if cur is not None:
                aps.append(cur)
                cur = None

        for raw in text.splitlines():
            line = raw.strip().lstrip("\ufeff")
            if m := re.match(r"^SSID\s+\d+\s*:\s*(.*)$", line, re.I):
                flush()
                ssid, auth, enc = m.group(1).strip(), "Unknown", ""
            elif m := re.match(r"^Authentication\s*:\s*(.*)$", line, re.I):
                auth = m.group(1).strip()
            elif m := re.match(r"^Encryption\s*:\s*(.*)$", line, re.I):
                enc = m.group(1).strip()
            elif m := re.match(r"^BSSID\s+\d+\s*:\s*([0-9A-Fa-f:]{17})", line, re.I):
                flush()
                security = "Open" if auth.lower() in ("open", "none") else f"{auth}/{enc}".strip("/")
                cur = AccessPoint(ssid=ssid or "<hidden>", bssid=m.group(1).lower(), security=security)
            elif cur and (m := re.match(r"^Signal\s*:\s*(\d+)\s*%", line, re.I)):
                cur.signal_dbm = int(m.group(1)) / 2 - 100
            elif cur and (m := re.match(r"^Channel\s*:\s*(\d+)", line, re.I)):
                cur.channel = int(m.group(1))
        flush()
        return aps

    def _scan_scapy(self, duration: float, hop_channels: bool) -> List[AccessPoint]:
        try:
            from scapy.all import Dot11, Dot11Beacon, Dot11Elt, Dot11ProbeResp, sniff
        except ImportError as exc:
            raise WiFiScanError("scapy is not installed (pip install scapy)") from exc

        found: Dict[str, AccessPoint] = {}

        def handle(pkt) -> None:
            if not (pkt.haslayer(Dot11Beacon) or pkt.haslayer(Dot11ProbeResp)):
                return
            bssid = (pkt[Dot11].addr3 or "").lower()
            if not bssid:
                return
            ssid, channel = "", None
            elt = pkt.getlayer(Dot11Elt)
            while isinstance(elt, Dot11Elt):
                if elt.ID == 0:
                    ssid = elt.info.decode(errors="ignore")
                elif elt.ID == 3 and elt.info:
                    channel = elt.info[0]
                elt = elt.payload.getlayer(Dot11Elt)
            layer = pkt[Dot11Beacon] if pkt.haslayer(Dot11Beacon) else pkt[Dot11ProbeResp]
            try:
                crypto = layer.network_stats().get("crypto", set())
                security = "/".join(sorted(crypto)) if crypto else "Open"
            except Exception:
                security = "Unknown"
            try:
                dbm = float(pkt.dBm_AntSignal)
            except Exception:
                dbm = None
            found[bssid] = AccessPoint(ssid or "<hidden>", bssid, channel, dbm, security)

        stop_hop = threading.Event()
        hopper = None
        if hop_channels:
            hopper = threading.Thread(target=self._hop, args=(stop_hop,), daemon=True)
            hopper.start()
        try:
            sniff(iface=self.interface, prn=handle, timeout=duration, store=False)
        except PermissionError as exc:
            raise WiFiScanError("Run as root (sudo) to sniff in monitor mode.") from exc
        except OSError as exc:
            raise WiFiScanError(f"Sniff failed on {self.interface}: {exc}") from exc
        finally:
            stop_hop.set()
            if hopper:
                hopper.join(timeout=2)
        return list(found.values())

    def _hop(self, stop: threading.Event) -> None:
        channels = list(range(1, 12)) + [36, 40, 44, 48, 149, 153, 157, 161]
        i = 0
        while not stop.is_set():
            subprocess.run(
                ["iw", "dev", self.interface, "set", "channel", str(channels[i % len(channels)])],
                capture_output=True,
            )
            i += 1
            stop.wait(0.25)


def find_suspicious(aps: List[AccessPoint]) -> List[str]:
    warnings: List[str] = []
    by_ssid: Dict[str, List[AccessPoint]] = defaultdict(list)
    for ap in aps:
        if ap.ssid != "<hidden>":
            by_ssid[ap.ssid].append(ap)
    for ssid, group in by_ssid.items():
        securities = {a.security for a in group}
        if len(securities) > 1:
            warnings.append(
                f"Possible evil twin: '{ssid}' is broadcast with different security "
                f"settings {sorted(securities)}"
            )
        if any(a.is_open for a in group) and len(group) > 1:
            warnings.append(f"'{ssid}' has an OPEN access point next to secured ones")
    for ap in aps:
        if ap.is_open:
            warnings.append(f"Open network: '{ap.ssid}' ({ap.bssid})")
    return warnings


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    scanner = WiFiScanner()
    results = scanner.scan()
    print(f"{len(results)} access points found ({scanner.backend})\n")
    for ap in results:
        sig = f"{ap.signal_dbm:6.1f} dBm" if ap.signal_dbm is not None else "   n/a    "
        print(f"{ap.ssid[:28]:28s} {ap.bssid}  ch{str(ap.channel):>3s}  {ap.band:8s} {sig}  {ap.security}")
    for warning in find_suspicious(results):
        print("WARNING:", warning)
