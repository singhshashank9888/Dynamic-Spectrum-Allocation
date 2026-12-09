"""Helpers that describe a Wi-Fi access point for the device details window."""
from __future__ import annotations

import hashlib
from typing import Optional


def device_id(bssid: str) -> str:
    """Short, stable ID derived from the BSSID, easy to say or type: CS-1A2B-3C4D."""
    digest = hashlib.sha256(bssid.strip().lower().encode()).hexdigest()[:8].upper()
    return f"CS-{digest[:4]}-{digest[4:]}"


def is_randomized_mac(bssid: str) -> bool:
    """Locally-administered address (bit 2 of the first byte): virtual AP or hotspot."""
    try:
        return bool(int(bssid.split(":")[0], 16) & 0x02)
    except (ValueError, IndexError):
        return False


def signal_quality(dbm: Optional[float]) -> str:
    if dbm is None:
        return "unknown"
    return "excellent" if dbm >= -50 else "good" if dbm >= -65 else "fair" if dbm >= -75 else "weak"


def estimate_distance_m(dbm: Optional[float], tx_at_1m: float = -40.0, path_loss: float = 3.0) -> Optional[float]:
    """Very rough distance from signal strength (walls and antennas change it a lot)."""
    if dbm is None:
        return None
    return round(10 ** ((tx_at_1m - dbm) / (10.0 * path_loss)), 1)
