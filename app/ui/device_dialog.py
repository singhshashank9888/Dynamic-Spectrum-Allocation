"""
app/ui/device_dialog.py
-----------------------
Details window for one Wi-Fi access point (opened by double-clicking a row).
Shows the device ID, trust status, signal and an estimated distance, and lets the
admin record WHERE the device is and add notes. Trust changes are written to the audit log.
"""
from __future__ import annotations

import time
from datetime import datetime
from typing import Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout,
)

from app.database.database import Database
from app.monitoring.wifi_scanner import AccessPoint
from app.security.auth import Session
from app.security.device_info import device_id, estimate_distance_m, is_randomized_mac, signal_quality
from app.security.device_trust import DeviceTrustManager


def _when(ts: Optional[float]) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S") if ts else "-"


class DeviceDetailsDialog(QDialog):
    changed = Signal()                                    # trust / notes were changed

    def __init__(self, database: Database, trust: DeviceTrustManager, ap: AccessPoint, parent=None) -> None:
        super().__init__(parent)
        self.database, self.trust, self.ap = database, trust, ap
        self.bssid = ap.bssid.lower()
        self.setWindowTitle(f"Device details - {ap.ssid}")
        self.setMinimumWidth(460)

        record = database.get_access_point(self.bssid) or {}
        self._trusted = bool(record.get("trusted", 0))

        form = QFormLayout()
        self.id_label = self._value(device_id(self.bssid))
        self.id_label.setStyleSheet("font-size: 16px; font-weight: 600;")
        form.addRow("Device ID", self.id_label)
        form.addRow("BSSID (MAC)", self._value(self.bssid))
        form.addRow("Name (SSID)", self._value(ap.ssid))
        self.trust_label = QLabel()
        form.addRow("Trust status", self.trust_label)
        note = "Yes (virtual / hotspot / randomized)" if is_randomized_mac(self.bssid) else "No (hardware address)"
        form.addRow("Locally administered MAC", self._value(note))
        form.addRow("Band / channel", self._value(f"{ap.band}, channel {ap.channel or '?'}"))
        form.addRow("Security", self._value(ap.security))
        signal = "n/a" if ap.signal_dbm is None else f"{ap.signal_dbm:.0f} dBm ({signal_quality(ap.signal_dbm)})"
        form.addRow("Signal now", self._value(signal))
        dist = estimate_distance_m(ap.signal_dbm)
        form.addRow("Estimated distance", self._value("unknown" if dist is None else f"about {dist} m (rough estimate)"))
        best = record.get("best_signal_dbm")
        form.addRow("Best signal seen", self._value("n/a" if best is None else f"{best:.0f} dBm"))
        form.addRow("First seen", self._value(_when(record.get("first_seen"))))
        form.addRow("Last seen", self._value(_when(record.get("last_seen"))))
        form.addRow("Times seen", self._value(str(record.get("seen_count", 1))))

        self.location_edit = QLineEdit(record.get("location_note") or "")
        self.location_edit.setPlaceholderText("Where is this device? e.g. Lab room 2, 1st floor")
        form.addRow("Location (admin)", self.location_edit)
        self.notes_edit = QPlainTextEdit(record.get("notes") or "")
        self.notes_edit.setPlaceholderText("Notes: owner, purpose, why it is trusted ...")
        self.notes_edit.setFixedHeight(70)
        form.addRow("Notes", self.notes_edit)

        self.trust_btn = QPushButton()
        self.trust_btn.clicked.connect(self._toggle_trust)
        save_btn = QPushButton("Save location and notes")
        save_btn.clicked.connect(self._save)
        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        buttons = QHBoxLayout()
        buttons.addWidget(self.trust_btn)
        buttons.addWidget(save_btn)
        buttons.addStretch(1)
        buttons.addWidget(close_btn)

        self.message = QLabel("")
        hint = QLabel("A Wi-Fi scan cannot read GPS, so the location is entered by the admin.")
        hint.setStyleSheet("color: gray;")
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addLayout(buttons)
        layout.addWidget(self.message)
        self._refresh_trust()

    @staticmethod
    def _value(text: str) -> QLabel:
        label = QLabel(text)
        label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        return label

    def _refresh_trust(self) -> None:
        if self._trusted:
            self.trust_label.setText("<b style='color:#1e8449'>TRUSTED</b>")
            self.trust_btn.setText("Remove trust")
        else:
            self.trust_label.setText("<b style='color:#c0392b'>NOT TRUSTED</b>")
            self.trust_btn.setText("Mark as trusted")

    def _toggle_trust(self) -> None:
        new_state = not self._trusted
        if not self.trust.set_trusted(self.bssid, new_state):
            self.message.setText("This device is not in the database yet. Scan first.")
            return
        self._trusted = new_state
        self.database.log_audit(Session.actor(), "wifi.trust" if new_state else "wifi.untrust",
                                f"{device_id(self.bssid)} {self.bssid} ({self.ap.ssid})")
        self._refresh_trust()
        self.message.setText("Trust status saved.")
        self.changed.emit()

    def _save(self) -> None:
        if not self.database.set_access_point_info(
            self.bssid, self.location_edit.text(), self.notes_edit.toPlainText()
        ):
            self.message.setText("This device is not in the database yet. Scan first.")
            return
        self.database.log_audit(Session.actor(), "wifi.note", f"{device_id(self.bssid)} {self.bssid}")
        self.message.setText("Saved.")
        self.changed.emit()
