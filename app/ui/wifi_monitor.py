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
from typing import List

from PySide6.QtCore import QThread, QTimer, Qt, Signal
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from app.monitoring.wifi_scanner import AccessPoint, WiFiScanner, find_suspicious

logger = logging.getLogger(__name__)

COLUMNS = ["SSID", "BSSID", "Channel", "Band", "Signal", "Security"]
AUTO_SCAN_MS = 15_000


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

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._worker: WiFiScanWorker | None = None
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
        self.auto_check = QCheckBox(f"Auto-scan every {AUTO_SCAN_MS // 1000} s")
        self.auto_check.toggled.connect(self._on_auto_toggled)
        row.addWidget(self.scan_btn)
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
        self.table.setRowCount(len(aps))
        for row, ap in enumerate(aps):
            signal = f"{ap.signal_dbm:.0f} dBm" if ap.signal_dbm is not None else "n/a"
            values = [
                ap.ssid, ap.bssid, str(ap.channel or "?"), ap.band, signal, ap.security,
            ]
            for col, text in enumerate(values):
                item = QTableWidgetItem(text)
                if ap.is_open:
                    item.setForeground(QBrush(QColor("#c0392b")))
                self.table.setItem(row, col, item)

        self.warning_label.setText("\n".join(f"\u26a0 {w}" for w in warnings))
        self.warnings_changed.emit(len(warnings))

        if aps:
            self.info.setText(f"{len(aps)} access points found ({backend})")
            self.wifi_status.emit(f"{len(aps)} networks")
        else:
            detail = " ".join(line.strip() for line in raw.splitlines() if line.strip())[:300]
            msg = "No networks found."
            if detail:
                msg += f" Windows says: {detail}"
            elif platform.system() == "Windows":
                msg += (
                    " Turn on Location services (Settings > Privacy & security > Location),"
                    " allow desktop apps, and make sure Wi-Fi is on."
                )
            self.info.setText(msg)
            self.wifi_status.emit("No networks")

    def shutdown(self) -> None:
        self._timer.stop()
        if self._worker and self._worker.isRunning():
            self._worker.wait(5000)