"""
app/monitoring/wifi_scanner.py
------------------------------
Discovers nearby Wi-Fi access points and flags suspicious ones.

Two backends:
  * "netsh"  - Windows. Uses `netsh wlan show networks mode=bssid`.
               Works with any Wi-Fi card, no monitor mode needed.
  * "scapy"  - Linux. Sniffs beacon / probe-response frames on an interface
               in MONITOR mode (e.g. the Deal4GO AR9271). Gives real dBm and
               can channel-hop.
               Put the card in monitor mode first:
                   sudo airmon-ng start wlan1      (or: sudo ip link set ... / iw ...)

Windows cannot do Scapy monitor mode, so on Windows backend="auto" picks netsh.
Run a quick test from the project root:
    python -m app.monitoring.wifi_scanner
"""
from __future__ import annotations

import logging
import platform
import re
import subprocess
import threading
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)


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
        self.last_raw = ""                 # raw tool output of the last scan (for diagnostics)
        if backend == "auto":
            backend = "netsh" if platform.system() == "Windows" else "scapy"
        if backend not in ("netsh", "scapy"):
            raise ValueError("backend must be 'auto', 'netsh' or 'scapy'")
        if backend == "scapy" and not interface:
            raise WiFiScanError("The scapy backend needs a monitor-mode interface name.")
        self.backend = backend

    # ------------------------------------------------------------------ #
    def scan(self, duration: float = 6.0, hop_channels: bool = True) -> List[AccessPoint]:
        """Return access points sorted strongest first."""
        if self.backend == "netsh":
            aps = self._scan_netsh()
        else:
            aps = self._scan_scapy(duration, hop_channels)
        aps.sort(key=lambda a: a.signal_dbm if a.signal_dbm is not None else -999, reverse=True)
        return aps

    # ------------------------------------------------------------------ #
    # Windows backend
    # ------------------------------------------------------------------ #
    def _scan_netsh(self) -> List[AccessPoint]:
        try:
            res = subprocess.run(
                ["netsh", "wlan", "show", "networks", "mode=bssid"],
                capture_output=True, text=True, timeout=20,
                encoding="utf-8", errors="ignore",
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise WiFiScanError(f"netsh failed: {exc}") from exc
        out = res.stdout or ""
        self.last_raw = (out or res.stderr or "").strip()
        return self._parse_netsh(out)

    @staticmethod
    def _parse_netsh(text: str) -> List[AccessPoint]:
        """Parse English-locale netsh output."""
        aps: List[AccessPoint] = []
        ssid, auth, enc = "", "Unknown", ""
        cur: Optional[AccessPoint] = None

        def flush() -> None:
            nonlocal cur
            if cur is not None:
                aps.append(cur)
                cur = None

        for raw in text.splitlines():
            line = raw.strip()
            if m := re.match(r"^SSID\s+\d+\s*:\s*(.*)$", line):
                flush()
                ssid, auth, enc = m.group(1).strip(), "Unknown", ""
            elif m := re.match(r"^Authentication\s*:\s*(.*)$", line):
                auth = m.group(1).strip()
            elif m := re.match(r"^Encryption\s*:\s*(.*)$", line):
                enc = m.group(1).strip()
            elif m := re.match(r"^BSSID\s+\d+\s*:\s*([0-9A-Fa-f:]{17})", line):
                flush()
                security = "Open" if auth.lower() == "open" else f"{auth}/{enc}".strip("/")
                cur = AccessPoint(ssid=ssid or "<hidden>", bssid=m.group(1).lower(), security=security)
            elif cur and (m := re.match(r"^Signal\s*:\s*(\d+)\s*%", line)):
                cur.signal_dbm = int(m.group(1)) / 2 - 100       # common % -> dBm approximation
            elif cur and (m := re.match(r"^Channel\s*:\s*(\d+)", line)):
                cur.channel = int(m.group(1))
        flush()
        return aps

    # ------------------------------------------------------------------ #
    # Scapy / monitor-mode backend (Linux)
    # ------------------------------------------------------------------ #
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


# ---------------------------------------------------------------------- #
# Simple rule-based threat checks (feed these into the dashboard / AI later)
# ---------------------------------------------------------------------- #
def find_suspicious(aps: List[AccessPoint]) -> List[str]:
    """Return human-readable warnings."""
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


# ---------------------------------------------------------------------- #
if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    scanner = WiFiScanner()                      # Linux: WiFiScanner("scapy", "wlan1mon")
    results = scanner.scan()
    print(f"{len(results)} access points found ({scanner.backend})\n")
    for ap in results:
        sig = f"{ap.signal_dbm:6.1f} dBm" if ap.signal_dbm is not None else "   n/a    "
        print(f"{ap.ssid[:28]:28s} {ap.bssid}  ch{str(ap.channel):>3s}  {ap.band:8s} {sig}  {ap.security}")
    for w in find_suspicious(results):
        print("WARNING:", w)