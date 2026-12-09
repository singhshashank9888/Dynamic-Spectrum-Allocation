"""
app/security/device_trust.py
---------------------------
Local trust registry for Wi-Fi access points.

This is an administrative allow-list based on BSSID. It does NOT perform
cryptographic device authentication or prove that a device is genuine.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from app.database.database import Database


_MAC_RE = re.compile(r"^(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$")


class DeviceTrustManager:
    """Check and manage whether a previously discovered AP is trusted."""

    def __init__(self, database: Database) -> None:
        self.database = database

    @staticmethod
    def _normalize_bssid(bssid: str) -> str:
        value = str(bssid).strip().lower().replace("-", ":")
        if not _MAC_RE.fullmatch(value):
            raise ValueError("BSSID must be a MAC address, e.g. aa:bb:cc:dd:ee:ff")
        return value

    def check_device(self, bssid: str) -> Dict[str, Any]:
        """Return unknown, trusted, or untrusted for a scanned access point."""
        normalized = self._normalize_bssid(bssid)
        record: Optional[Dict[str, Any]] = next(
            (ap for ap in self.database.access_points() if ap["bssid"] == normalized),
            None,
        )
        if record is None:
            return {"device": normalized, "trust": "unknown", "reason": "Not seen by scanner"}
        trusted = bool(record.get("trusted", 0))
        return {
            "device": normalized,
            "trust": "trusted" if trusted else "untrusted",
            "ssid": record.get("ssid"),
            "last_seen": record.get("last_seen"),
            "reason": "Manually trusted" if trusted else "Not on the trusted allow-list",
        }

    def set_trusted(self, bssid: str, trusted: bool = True) -> bool:
        """Add/remove a discovered BSSID from the local trusted allow-list."""
        normalized = self._normalize_bssid(bssid)
        return self.database.set_trusted(normalized, trusted)
