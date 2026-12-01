from PySide6.QtWidgets import QWidget, QVBoxLayout, QLabel


class Dashboard(QWidget):
    def __init__(self):
        super().__init__()

        layout = QVBoxLayout(self)

        title = QLabel("CogniShield")
        title.setStyleSheet("font-size: 28px; font-weight: bold;")

        status = QLabel(
            "RF + Wi-Fi Monitoring System\n\n"
            "RTL-SDR: Not connected yet\n"
            "Wi-Fi: Ready for integration\n"
            "AI Detection: Ready for integration"
        )

        layout.addWidget(title)
        layout.addWidget(status)
