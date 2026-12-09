"""
app/ui/admin_panel.py
---------------------
Admin tab: read-only views of the database (alerts, sweep history, Wi-Fi devices, audit log),
search, CSV export, and the account page (change password, where the database file is).
"""
from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget,
)

from app.database.database import Database
from app.security.auth import AuthError, AuthManager, Session

PAGE_SIZE = 200
TIME_COLUMNS = {"ts", "first_seen", "last_seen", "created_at", "locked_until"}
REFRESH_MS = 5000


def _format(column: str, value) -> str:
    if value is None:
        return ""
    if column in TIME_COLUMNS and isinstance(value, (int, float)) and value > 0:
        return datetime.fromtimestamp(value).strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, float):
        return f"{value:.2f}"
    if isinstance(value, (bytes, bytearray)):
        return "(hidden)"
    return str(value)


class TablePage(QWidget):
    def __init__(self, database: Database, table: str, parent=None) -> None:
        super().__init__(parent)
        self.database, self.table, self.offset = database, table, 0
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search ..." if database._VIEW_SEARCH[table] else "(no text search for this table)")
        self.search.setEnabled(bool(database._VIEW_SEARCH[table]))
        self.search.returnPressed.connect(self._reset_and_load)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.load)
        export = QPushButton("Export CSV")
        export.clicked.connect(self._export)
        self.prev_btn, self.next_btn = QPushButton("Previous"), QPushButton("Next")
        self.prev_btn.clicked.connect(lambda: self._page(-1))
        self.next_btn.clicked.connect(lambda: self._page(1))
        self.page_label = QLabel("")

        bar = QHBoxLayout()
        bar.addWidget(self.search, 1)
        for widget in (refresh, export, self.prev_btn, self.next_btn, self.page_label):
            bar.addWidget(widget)
        self.grid = QTableWidget(0, 0)
        self.grid.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.grid.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.grid.setAlternatingRowColors(True)
        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addWidget(self.grid, 1)

    def _reset_and_load(self) -> None:
        self.offset = 0
        self.load()

    def _page(self, step: int) -> None:
        self.offset = max(0, self.offset + step * PAGE_SIZE)
        self.load()

    def load(self) -> None:
        names, rows, total = self.database.table_page(
            self.table, PAGE_SIZE, self.offset, self.search.text().strip()
        )
        if rows == [] and self.offset > 0:              # page past the end after a delete/search
            self.offset = 0
            names, rows, total = self.database.table_page(self.table, PAGE_SIZE, 0, self.search.text().strip())
        self.grid.setColumnCount(len(names))
        self.grid.setHorizontalHeaderLabels(names)
        self.grid.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                self.grid.setItem(r, c, QTableWidgetItem(_format(names[c], value)))
        self.grid.resizeColumnsToContents()
        end = self.offset + len(rows)
        self.page_label.setText(f"{self.offset + 1 if rows else 0}-{end} of {total}")
        self.prev_btn.setEnabled(self.offset > 0)
        self.next_btn.setEnabled(end < total)

    def _export(self) -> None:
        default = f"cognishield_{self.table}_{datetime.now():%Y%m%d_%H%M%S}.csv"
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV", str(Path.home() / default), "CSV (*.csv)")
        if not path:
            return
        names, rows, total = self.database.table_page(self.table, 100_000, 0, self.search.text().strip())
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.writer(fh)
            writer.writerow(names)
            for row in rows:
                writer.writerow([_format(n, v) for n, v in zip(names, row)])
        self.database.log_audit(Session.actor(), "export", f"{self.table}: {total} rows -> {path}")


class AccountPage(QWidget):
    def __init__(self, database: Database, auth: AuthManager, parent=None) -> None:
        super().__init__(parent)
        self.database, self.auth = database, auth
        self.who = QLabel("")
        self.old_edit, self.new_edit, self.new2_edit = QLineEdit(), QLineEdit(), QLineEdit()
        for edit in (self.old_edit, self.new_edit, self.new2_edit):
            edit.setEchoMode(QLineEdit.Password)
        form = QFormLayout()
        form.addRow("Current password", self.old_edit)
        form.addRow("New password", self.new_edit)
        form.addRow("Repeat new password", self.new2_edit)
        change = QPushButton("Change password")
        change.clicked.connect(self._change)
        self.message = QLabel("")
        self.message.setWordWrap(True)
        path = QLabel(f"Database file: {database.path}")
        path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        open_btn = QPushButton("Open data folder")
        open_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(database.path.parent))))
        note = QLabel("The login protects the program. To protect the file itself, keep Windows BitLocker "
                      "on and do not share this Windows account.")
        note.setWordWrap(True)
        note.setStyleSheet("color: gray;")
        layout = QVBoxLayout(self)
        for item in (self.who, form, change, self.message, path, open_btn, note):
            layout.addLayout(item) if hasattr(item, "addRow") else layout.addWidget(item)
        layout.addStretch(1)
        self.refresh()

    def refresh(self) -> None:
        self.who.setText(f"<b>Signed in as:</b> {Session.user or '-'}")

    def _change(self) -> None:
        if self.new_edit.text() != self.new2_edit.text():
            self.message.setText("The two new passwords are not the same.")
            return
        try:
            self.auth.change_password(Session.user or "", self.old_edit.text(), self.new_edit.text())
        except AuthError as exc:
            self.message.setText(str(exc))
            return
        for edit in (self.old_edit, self.new_edit, self.new2_edit):
            edit.clear()
        self.message.setText("Password changed.")


class AdminPanel(QWidget):
    def __init__(self, database: Database, auth: AuthManager, parent=None) -> None:
        super().__init__(parent)
        self.pages = {
            "Alerts": TablePage(database, "alerts"),
            "Sweep history": TablePage(database, "spectrum_records"),
            "Wi-Fi devices": TablePage(database, "access_points"),
            "Audit log": TablePage(database, "audit_log"),
        }
        self.account = AccountPage(database, auth)
        self.tabs = QTabWidget()
        for name, page in self.pages.items():
            self.tabs.addTab(page, name)
        self.tabs.addTab(self.account, "Account")
        self.tabs.currentChanged.connect(lambda _i: self.refresh_current())
        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        self._timer = QTimer(self)                       # live view while the tab is visible
        self._timer.timeout.connect(self._auto_refresh)
        self._timer.start(REFRESH_MS)

    def refresh_current(self) -> None:
        page = self.tabs.currentWidget()
        if isinstance(page, TablePage):
            page.load()
        elif page is self.account:
            self.account.refresh()

    def _auto_refresh(self) -> None:
        page = self.tabs.currentWidget()
        if self.isVisible() and isinstance(page, TablePage) and not page.search.hasFocus():
            page.load()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.refresh_current()
