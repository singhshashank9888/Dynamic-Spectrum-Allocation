import sys
from PySide6.QtWidgets import QApplication, QMainWindow
from app.ui.dashboard import Dashboard


class CogniShieldWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("CogniShield")
        self.resize(1100, 700)
        self.setCentralWidget(Dashboard())


def main():
    app = QApplication(sys.argv)
    window = CogniShieldWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
