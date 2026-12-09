"""app/ui/main_window.py - main window: Monitor tab + Admin tab, signed-in user and Lock button."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QHBoxLayout, QLabel, QMainWindow, QPushButton, QTabWidget, QWidget

from app import __version__
from app.database.database import Database
from app.security.auth import AuthManager, Session
from app.ui.admin_panel import AdminPanel
from app.ui.dashboard import Dashboard
from app.ui.login_dialog import authenticate


class CogniShieldWindow(QMainWindow):
    def __init__(self, database: Database, auth: AuthManager) -> None:
        super().__init__()
        self.database, self.auth = database, auth
        self.setWindowTitle(f"CogniShield {__version__}")
        self.resize(1100, 780)

        self.dashboard = Dashboard(database=database)
        self.admin = AdminPanel(database, auth)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.dashboard, "Monitor")
        self.tabs.addTab(self.admin, "Admin / Database")

        self.user_label = QLabel()
        lock_btn = QPushButton("Lock")
        lock_btn.setToolTip("Hide the window and ask for the password again (scans keep running)")
        lock_btn.clicked.connect(self.lock)
        corner = QWidget()
        row = QHBoxLayout(corner)
        row.setContentsMargins(0, 0, 6, 0)
        row.addWidget(self.user_label)
        row.addWidget(lock_btn)
        self.tabs.setCornerWidget(corner, Qt.TopRightCorner)
        self.setCentralWidget(self.tabs)
        self.refresh_user()

    def refresh_user(self) -> None:
        self.user_label.setText(f"Signed in: <b>{Session.user or '-'}</b>")

    def lock(self) -> None:
        self.database.log_audit(Session.actor(), "lock")
        Session.end()
        self.hide()
        if authenticate(self.auth):
            self.refresh_user()
            self.admin.account.refresh()
            self.show()
        else:
            QApplication.quit()
