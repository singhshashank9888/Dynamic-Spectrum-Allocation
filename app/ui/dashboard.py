from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel, QTabWidget

from app.ui.rf_monitor import RFMonitorScreen

STATUS_TEXT = (
    "RF + Wi-Fi Monitoring System\n\n"
    "RTL-SDR: {rtl}\n"
    "Wi-Fi: Ready for integration\n"
    "AI Detection: Ready for integration"
)


class Dashboard(QWidget):
    def __init__(self):
        super().__init__()

        layout = QVBoxLayout(self)
        tabs = QTabWidget()

        # Tab 1: the original overview (same title and status as before)
        overview = QWidget()
        overview_layout = QVBoxLayout(overview)

        title = QLabel("CogniShield")
        title.setStyleSheet("font-size: 28px; font-weight: bold;")

        self.status = QLabel(STATUS_TEXT.format(rtl="Not connected yet"))

        overview_layout.addWidget(title)
        overview_layout.addWidget(self.status)
        overview_layout.addStretch(1)

        # Tab 2: the RF monitor screen (app/ui/rf_monitor.py)
        self.rf_monitor = RFMonitorScreen()
        self.rf_monitor.scan_finished.connect(self._on_rf_scan)

        tabs.addTab(overview, "Overview")
        tabs.addTab(self.rf_monitor, "RF Monitor")
        layout.addWidget(tabs)

    def _on_rf_scan(self, result):
        best = result["best_channel"]
        if best is not None:
            text = f"Connected. Best FM channel: {best['center_mhz']:.1f} MHz"
        else:
            text = "Connected. No channel found"
        self.status.setText(STATUS_TEXT.format(rtl=text))