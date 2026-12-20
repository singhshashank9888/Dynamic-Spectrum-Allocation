"""Start only the RF monitor screen (for testing). Run from the project folder:
    .venv\\Scripts\\python run_rf_monitor.py
"""
import sys

from PySide6.QtWidgets import QApplication

from app.ui.rf_monitor import RFMonitorScreen


def main():
    app = QApplication(sys.argv)
    window = RFMonitorScreen()
    window.setWindowTitle("CogniShield - RF Monitor")
    window.resize(1100, 740)
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
