"""
app/ui/wifi_monitor.py
----------------------
Wi-Fi panel: a table of nearby access points plus security warnings.

Scanning runs in a QThread so the window never freezes.
Windows -> netsh backend (automatic).
Linux   -> Scapy backend: type your monitor-mode interface (e.g. wlan1mon).
"""
from __future__ import annotations

import logging
import platform
import time
from typing import List

from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from app.monitoring.wifi_scanner import AccessPoint, WiFiScanner, find_suspicious
from app.database.database import Database
from app.security.device_trust import DeviceTrustManager
from app.ui.device_dialog import DeviceDetailsDialog

logger = logging.getLogger(__name__)

COLUMNS = ["SSID", "BSSID", "Channel", "Band", "Signal", "Security", "Trust"]
AUTO_SCAN_MS = 15_000
STALE_KEEP_S = 180            # keep showing the last good list this long if Windows returns an empty one


class WiFiScanWorker(QThread):
    scan_done = Signal(object, object, str, str)     # access points, warnings, backend, raw tool output
    failed = Signal(str)

    def __init__(self, interface: str | None, parent=None) -> None:
        super().__init__(parent)
        self.interface = interface

    def run(self) -> None:
        try:
            scanner = WiFiScanner(backend="auto", interface=self.interface)
            aps = scanner.scan()
            self.scan_done.emit(aps, find_suspicious(aps), scanner.backend, scanner.last_raw)
        except Exception as exc:
            logger.exception("Wi-Fi scan failed")
            self.failed.emit(str(exc))


class WiFiMonitorWidget(QWidget):
    wifi_status = Signal(str)        # for the dashboard header
    warnings_changed = Signal(int)   # number of current warnings

    def __init__(self, database: Database, parent=None) -> None:
        super().__init__(parent)
        self.database = database
        self.trust_manager = DeviceTrustManager(database)
        self._worker: WiFiScanWorker | None = None
        self._aps: List[AccessPoint] = []
        self._last_good = None                         # (access points, warnings, time)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.scan)
        self._build_ui()

    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        box = QGroupBox("Wi-Fi Networks")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(box)
        layout = QVBoxLayout(box)

        row = QHBoxLayout()
        self.scan_btn = QPushButton("Scan now")
        self.scan_btn.clicked.connect(self.scan)
        self.trust_btn = QPushButton("Trust selected")
        self.trust_btn.clicked.connect(lambda: self._set_selected_trust(True))
        self.untrust_btn = QPushButton("Untrust selected")
        self.untrust_btn.clicked.connect(lambda: self._set_selected_trust(False))
        self.details_btn = QPushButton("Details")
        self.details_btn.setToolTip("Open the device details (or double-click a row)")
        self.details_btn.clicked.connect(lambda: self._open_details(self.table.currentRow()))
        self.auto_check = QCheckBox(f"Auto-scan every {AUTO_SCAN_MS // 1000} s")
        self.auto_check.toggled.connect(self._on_auto_toggled)
        row.addWidget(self.scan_btn)
        row.addWidget(self.trust_btn)
        row.addWidget(self.untrust_btn)
        row.addWidget(self.details_btn)
        row.addWidget(self.auto_check)

        self.iface_edit = QLineEdit()
        self.iface_edit.setPlaceholderText("Monitor interface, e.g. wlan1mon")
        self.iface_edit.setVisible(platform.system() != "Windows")
        row.addWidget(self.iface_edit)
        row.addStretch(1)
        layout.addLayout(row)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.cellDoubleClicked.connect(lambda r, _c: self._open_details(r))
        layout.addWidget(self.table, 1)

        self.warning_label = QLabel("")
        self.warning_label.setWordWrap(True)
        self.warning_label.setStyleSheet("color: #c0392b;")
        layout.addWidget(self.warning_label)

        self.info = QLabel("No scan yet")
        layout.addWidget(self.info)

    # ------------------------------------------------------------------ #
    def _on_auto_toggled(self, checked: bool) -> None:
        if checked:
            self.scan()
            self._timer.start(AUTO_SCAN_MS)
        else:
            self._timer.stop()

    def scan(self) -> None:
        if self._worker and self._worker.isRunning():
            return                                   # previous scan still running
        iface = self.iface_edit.text().strip() or None
        self._worker = WiFiScanWorker(iface, self)
        self._worker.scan_done.connect(self._on_scan_done)
        self._worker.failed.connect(self._on_failed)
        self._worker.finished.connect(self._worker.deleteLater)      # do not pile up finished threads
        self.scan_btn.setEnabled(False)
        self.info.setText("Scanning...")
        self.wifi_status.emit("Scanning...")
        self._worker.start()

    def _on_failed(self, message: str) -> None:
        self.scan_btn.setEnabled(True)
        self.info.setText(f"Error: {message}")
        self.wifi_status.emit("Error")

    def _on_scan_done(self, aps: List[AccessPoint], warnings: List[str], backend: str, raw: str = "") -> None:
        self.scan_btn.setEnabled(True)

        if not aps and self._last_good and time.time() - self._last_good[2] < STALE_KEEP_S:
            age = int(time.time() - self._last_good[2])
            self.info.setText(
                f"Windows returned an empty list this time. Showing the previous scan from {age} s ago; "
                "the next scan will try again."
            )
            self.wifi_status.emit(f"{len(self._aps)} networks (cached)")
            return

        try:
            first_scan_ever = self.database.access_point_count() == 0
            new_aps = self.database.upsert_access_points(aps)
            if not first_scan_ever:            # the very first scan only builds the known-device list
                for ap in new_aps:
                    self.database.add_alert(
                        "wifi", "info",
                        f"New Wi-Fi access point detected: {ap['ssid']} ({ap['bssid']})",
                        dedupe_s=600,
                    )
            for warning in warnings:
                severity = "high" if "evil twin" in warning.lower() else "medium"
                self.database.add_alert("wifi", severity, warning, dedupe_s=600)
        except Exception:
            logger.exception("Could not save Wi-Fi scan to database")

        self._aps = list(aps)
        if aps:
            self._last_good = (list(aps), list(warnings), time.time())
        self._fill_table()

        self.warning_label.setText("\n".join(f"\u26a0 {w}" for w in warnings))
        self.warnings_changed.emit(len(warnings))

        if aps:
            self.info.setText(f"{len(aps)} access points found ({backend}). Double-click a row for details.")
            self.wifi_status.emit(f"{len(aps)} networks")
        else:
            detail = " ".join(line.strip() for line in raw.splitlines() if line.strip())[:300]
            msg = "No networks found."
            if detail:
                msg += f" Windows says: {detail}"
            elif platform.system() == "Windows":
                msg += (
                    " Check that Wi-Fi is switched on and the WLAN AutoConfig service is running. "
                    "On Windows 11 24H2 or newer, Windows may also require Location services "
                    "(Settings > Privacy & security > Location)."
                )
            self.info.setText(msg)
            self.wifi_status.emit("No networks")

    def _fill_table(self) -> None:
        trust_by_bssid = {
            item["bssid"]: bool(item.get("trusted", 0)) for item in self.database.access_points()
        }
        self.table.setRowCount(len(self._aps))
        for row, ap in enumerate(self._aps):
            signal = f"{ap.signal_dbm:.0f} dBm" if ap.signal_dbm is not None else "n/a"
            trust = "Trusted" if trust_by_bssid.get(ap.bssid.lower(), False) else "Untrusted"
            values = [ap.ssid, ap.bssid, str(ap.channel or "?"), ap.band, signal, ap.security, trust]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                if ap.is_open:
                    item.setForeground(QBrush(QColor("#c0392b")))
                self.table.setItem(row, col, item)

    def _open_details(self, row: int) -> None:
        if row < 0 or row >= len(self._aps):
            self.info.setText("Select a Wi-Fi access point first (or double-click a row).")
            return
        dialog = DeviceDetailsDialog(self.database, self.trust_manager, self._aps[row], self)
        dialog.changed.connect(self._fill_table)
        dialog.exec()

    def _set_selected_trust(self, trusted: bool) -> None:
        row = self.table.currentRow()
        if row < 0:
            self.info.setText("Select a Wi-Fi access point first.")
            return
        bssid_item = self.table.item(row, 1)
        if bssid_item is None:
            return
        try:
            changed = self.trust_manager.set_trusted(bssid_item.text(), trusted)
        except ValueError as exc:
            self.info.setText(str(exc))
            return
        if not changed:
            self.info.setText("This access point is not in the database yet. Scan first.")
            return
        trust_item = self.table.item(row, 6)
        if trust_item is not None:
            trust_item.setText("Trusted" if trusted else "Untrusted")
        self.info.setText(
            f"{bssid_item.text()} marked {'trusted' if trusted else 'untrusted'} "
            "(local allow-list only)."
        )

    def shutdown(self) -> None:
        self._timer.stop()
        if self._worker and self._worker.isRunning():
            self._worker.wait()