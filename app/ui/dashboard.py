"""
app/ui/dashboard.py
-------------------
Main dashboard: header, status line, RF spectrum panel and Wi-Fi panel.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QSplitter, QVBoxLayout, QWidget,
)

from app.hardware.rtl_sdr import RTLSDRDevice
from app.ui.rf_monitor import RFMonitorWidget
from app.ui.wifi_monitor import WiFiMonitorWidget


class Dashboard(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.rf = RFMonitorWidget()
        self.wifi = WiFiMonitorWidget()
        self._build_ui()

        self.rf.sdr_status.connect(lambda s: self._set_status(self.sdr_label, "RTL-SDR", s))
        self.wifi.wifi_status.connect(lambda s: self._set_status(self.wifi_label, "Wi-Fi", s))
        self.wifi.warnings_changed.connect(self._on_warnings)

        # stop worker threads cleanly when the app closes
        QApplication.instance().aboutToQuit.connect(self.shutdown)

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
        sdr_ready = "Ready" if RTLSDRDevice.is_available() else "Driver/library not found"
        self._set_status(self.sdr_label, "RTL-SDR", sdr_ready)
        self._set_status(self.wifi_label, "Wi-Fi", "Ready")
        self._set_status(self.ai_label, "AI detection", "Model not connected yet")
        self._set_status(self.alert_label, "Alerts", "None")
        for lbl in (self.sdr_label, self.wifi_label, self.ai_label, self.alert_label):
            status_row.addWidget(lbl)
        status_row.addStretch(1)
        root.addLayout(status_row)

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self.rf)
        splitter.addWidget(self.wifi)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter, 1)

    @staticmethod
    def _set_status(label: QLabel, name: str, status: str) -> None:
        label.setText(f"<b>{name}:</b> {status}&nbsp;&nbsp;&nbsp;")

    def _on_warnings(self, count: int) -> None:
        text = "None" if count == 0 else f"{count} Wi-Fi warning(s)"
        self._set_status(self.alert_label, "Alerts", text)

    def shutdown(self) -> None:
        self.rf.shutdown()
        self.wifi.shutdown()