"""
app/ui/dashboard.py
-------------------
Main dashboard: header + status line, RF spectrum panel, Wi-Fi panel and an
alerts panel that shows everything stored in the database.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QApplication, QGroupBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
    QSplitter, QVBoxLayout, QWidget,
)

from app.database.database import Database
from app.hardware.rtl_sdr import RTLSDRDevice
from app.health import process_memory_mb
from app.ui.rf_monitor import RFMonitorWidget
from app.ui.wifi_monitor import WiFiMonitorWidget

logger = logging.getLogger(__name__)

ALERT_REFRESH_MS = 2000
HEALTH_CHECK_MS = 30_000
MEMORY_LIMIT_MB = 2000          # a scan that grows beyond this is stopped to protect the computer
SEVERITY_COLOR = {"high": "#c0392b", "medium": "#d68910", "info": "#7f8c8d"}


class Dashboard(QWidget):
    def __init__(self, parent=None, database: Database | None = None) -> None:
        super().__init__(parent)
        self.database = database or Database()
        self._session_start = time.time()
        self._last_alert_key = None

        try:
            self.database.prune()              # keep the database small (old sweeps / alerts)
        except Exception:
            logger.exception("Database cleanup failed")

        self.rf = RFMonitorWidget(self.database)
        self.wifi = WiFiMonitorWidget(self.database)
        self._build_ui()

        self.rf.sdr_status.connect(lambda s: self._set_status(self.sdr_label, "RTL-SDR", s))
        self.wifi.wifi_status.connect(lambda s: self._set_status(self.wifi_label, "Wi-Fi", s))
        self.rf.ai_status.connect(self._on_ai_status)
        self.rf.alert_detected.connect(lambda _msg: self._refresh_alerts())
        self.wifi.warnings_changed.connect(lambda _n: self._refresh_alerts())

        # alerts can also be written by the Wi-Fi panel, so poll the database
        self._alert_timer = QTimer(self)
        self._alert_timer.timeout.connect(self._refresh_alerts)
        self._alert_timer.start(ALERT_REFRESH_MS)
        self._refresh_alerts()

        self._health_timer = QTimer(self)
        self._health_timer.timeout.connect(self._check_health)
        self._health_timer.start(HEALTH_CHECK_MS)

        # stop worker threads and close the database cleanly when the app closes
        QApplication.instance().aboutToQuit.connect(self.shutdown)

    # ------------------------------------------------------------------ #
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)

        title = QLabel("CogniShield")
        title.setStyleSheet("font-size: 22px; font-weight: 600;")
        subtitle = QLabel("AI-driven RF spectrum and Wi-Fi monitoring")
        subtitle.setStyleSheet("color: gray;")
        root.addWidget(title)
        root.addWidget(subtitle)

        status_row = QHBoxLayout()
        self.sdr_label = QLabel()
        self.wifi_label = QLabel()
        self.ai_label = QLabel()
        self.alert_label = QLabel()
        sdr_ready = "Ready" if RTLSDRDevice.is_available() else "Driver not found (use Simulation)"
        self._set_status(self.sdr_label, "RTL-SDR", sdr_ready)
        self._set_status(self.wifi_label, "Wi-Fi", "Ready")
        self._set_status(self.ai_label, "AI detection", "Idle (press Start to learn the band)")
        self._set_status(self.alert_label, "Alerts", "0 this session")
        for lbl in (self.sdr_label, self.wifi_label, self.ai_label, self.alert_label):
            status_row.addWidget(lbl)
        status_row.addStretch(1)
        root.addLayout(status_row)

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self.rf)
        splitter.addWidget(self.wifi)
        splitter.addWidget(self._build_alerts_panel())
        splitter.setStretchFactor(0, 4)
        splitter.setStretchFactor(1, 2)
        splitter.setStretchFactor(2, 1)
        root.addWidget(splitter, 1)

    def _build_alerts_panel(self) -> QWidget:
        box = QGroupBox("Alerts")
        layout = QVBoxLayout(box)
        self.alert_list = QListWidget()
        self.alert_list.setMinimumHeight(70)
        layout.addWidget(self.alert_list)
        return box

    @staticmethod
    def _set_status(label: QLabel, name: str, status: str) -> None:
        label.setText(f"<b>{name}:</b> {status}&nbsp;&nbsp;&nbsp;")

    # ------------------------------------------------------------------ #
    def _on_ai_status(self, text: str) -> None:
        if text.startswith("ANOMALY"):
            text = f"<span style='color:#c0392b'><b>{text}</b></span>"
        self._set_status(self.ai_label, "AI detection", text)

    def _refresh_alerts(self) -> None:
        try:
            alerts = self.database.recent_alerts(40)
            key = (alerts[0]["id"], len(alerts)) if alerts else None
            if key != self._last_alert_key:                     # only rebuild when something changed
                self._last_alert_key = key
                self.alert_list.clear()
                for a in alerts:
                    stamp = datetime.fromtimestamp(a["ts"]).strftime("%H:%M:%S")
                    item = QListWidgetItem(
                        f"{stamp}  [{a['severity'].upper()}] {a['source']}: {a['message']}"
                    )
                    item.setForeground(QBrush(QColor(SEVERITY_COLOR.get(a["severity"], "#7f8c8d"))))
                    self.alert_list.addItem(item)
            count = self.database.count_alerts(self._session_start)
            self._set_status(self.alert_label, "Alerts", f"{count} this session")
        except Exception:
            logger.exception("Could not refresh alerts")

    def _check_health(self) -> None:
        mem = process_memory_mb()
        if mem is None:
            return
        logger.info("Memory use: %.0f MB", mem)
        if mem > MEMORY_LIMIT_MB:
            logger.error("Memory use %.0f MB is above the limit; stopping the RF scan", mem)
            self.rf.stop(status="Stopped (memory)")
            self.rf.info.setText(f"Scan stopped: the program was using {mem:.0f} MB of memory. Restart CogniShield.")
            self.database.add_alert("rf", "high", f"Scan stopped automatically: memory use {mem:.0f} MB", dedupe_s=300)

    def shutdown(self) -> None:
        self._health_timer.stop()
        self._alert_timer.stop()
        self.rf.shutdown()
        self.wifi.shutdown()
        self.database.close()
