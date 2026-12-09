"""
app/ui/login_dialog.py
----------------------
Admin sign-in screens:
  * first start  -> create the admin account, then show the one-time recovery code
  * later starts -> login (with "Forgot password?" using the recovery code)
authenticate(auth) runs the right one and returns True when the user is signed in.
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QVBoxLayout,
)

from app.security.auth import AuthError, AuthManager, MIN_PASSWORD_LENGTH


def _password_edit() -> QLineEdit:
    edit = QLineEdit()
    edit.setEchoMode(QLineEdit.Password)
    return edit


class RecoveryCodeDialog(QDialog):
    """Shows the one-time recovery code and makes the user confirm they saved it."""

    def __init__(self, code: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Save your recovery code")
        self.setMinimumWidth(460)
        text = QLabel(
            "This recovery code is the ONLY way to reset a forgotten password.\n"
            "Write it down or store it somewhere safe. It is shown just once."
        )
        text.setWordWrap(True)
        self.code_label = QLabel(code)
        self.code_label.setAlignment(Qt.AlignCenter)
        self.code_label.setStyleSheet("font-size: 20px; font-weight: 700; letter-spacing: 2px; padding: 10px;")
        self.code_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        copy_btn = QPushButton("Copy to clipboard")
        copy_btn.clicked.connect(lambda: QGuiApplication.clipboard().setText(code))
        self.confirm = QCheckBox("I have saved the recovery code")
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok)
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(False)
        self.buttons.accepted.connect(self.accept)
        self.confirm.toggled.connect(self.buttons.button(QDialogButtonBox.Ok).setEnabled)
        layout = QVBoxLayout(self)
        for widget in (text, self.code_label, copy_btn, self.confirm, self.buttons):
            layout.addWidget(widget)

    def reject(self) -> None:                           # cannot be closed without confirming
        pass


class SetupDialog(QDialog):
    def __init__(self, auth: AuthManager, parent=None) -> None:
        super().__init__(parent)
        self.auth = auth
        self.setWindowTitle("CogniShield - create the admin account")
        self.setMinimumWidth(420)
        intro = QLabel(
            "Welcome to CogniShield.\nCreate the admin account that protects this program "
            "and its database. You will sign in with it every time."
        )
        intro.setWordWrap(True)
        self.user_edit, self.pw_edit, self.pw2_edit = QLineEdit(), _password_edit(), _password_edit()
        self.user_edit.setText("admin")
        form = QFormLayout()
        form.addRow("Username", self.user_edit)
        form.addRow("Password", self.pw_edit)
        form.addRow("Repeat password", self.pw2_edit)
        self.error = QLabel("")
        self.error.setStyleSheet("color: #c0392b;")
        self.error.setWordWrap(True)
        hint = QLabel(f"At least {MIN_PASSWORD_LENGTH} characters, with letters and numbers.")
        hint.setStyleSheet("color: gray;")
        button = QPushButton("Create account")
        button.setDefault(True)
        button.clicked.connect(self._create)
        layout = QVBoxLayout(self)
        for item in (intro,):
            layout.addWidget(item)
        layout.addLayout(form)
        layout.addWidget(hint)
        layout.addWidget(self.error)
        layout.addWidget(button)

    def _create(self) -> None:
        if self.pw_edit.text() != self.pw2_edit.text():
            self.error.setText("The two passwords are not the same.")
            return
        try:
            code = self.auth.create_admin(self.user_edit.text(), self.pw_edit.text())
        except AuthError as exc:
            self.error.setText(str(exc))
            return
        RecoveryCodeDialog(code, self).exec()
        self.auth.login(self.user_edit.text(), self.pw_edit.text())
        self.accept()


class ResetDialog(QDialog):
    def __init__(self, auth: AuthManager, username: str = "", parent=None) -> None:
        super().__init__(parent)
        self.auth = auth
        self.setWindowTitle("Reset password")
        self.setMinimumWidth(420)
        self.user_edit, self.code_edit = QLineEdit(username), QLineEdit()
        self.code_edit.setPlaceholderText("XXXX-XXXX-XXXX-XXXX-XXXX")
        self.pw_edit, self.pw2_edit = _password_edit(), _password_edit()
        form = QFormLayout()
        form.addRow("Username", self.user_edit)
        form.addRow("Recovery code", self.code_edit)
        form.addRow("New password", self.pw_edit)
        form.addRow("Repeat new password", self.pw2_edit)
        self.error = QLabel("")
        self.error.setStyleSheet("color: #c0392b;")
        self.error.setWordWrap(True)
        button = QPushButton("Reset password")
        button.clicked.connect(self._reset)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.error)
        layout.addWidget(button)

    def _reset(self) -> None:
        if self.pw_edit.text() != self.pw2_edit.text():
            self.error.setText("The two passwords are not the same.")
            return
        try:
            new_code = self.auth.reset_with_recovery(
                self.user_edit.text(), self.code_edit.text(), self.pw_edit.text()
            )
        except AuthError as exc:
            self.error.setText(str(exc))
            return
        RecoveryCodeDialog(new_code, self).exec()       # the old code is now used up
        self.accept()


class LoginDialog(QDialog):
    def __init__(self, auth: AuthManager, parent=None) -> None:
        super().__init__(parent)
        self.auth = auth
        self.setWindowTitle("CogniShield - sign in")
        self.setMinimumWidth(380)
        title = QLabel("CogniShield")
        title.setStyleSheet("font-size: 22px; font-weight: 600;")
        self.user_edit, self.pw_edit = QLineEdit(), _password_edit()
        form = QFormLayout()
        form.addRow("Username", self.user_edit)
        form.addRow("Password", self.pw_edit)
        self.error = QLabel("")
        self.error.setStyleSheet("color: #c0392b;")
        self.error.setWordWrap(True)
        login_btn = QPushButton("Sign in")
        login_btn.setDefault(True)
        login_btn.clicked.connect(self._login)
        forgot_btn = QPushButton("Forgot password?")
        forgot_btn.setFlat(True)
        forgot_btn.clicked.connect(self._forgot)
        row = QHBoxLayout()
        row.addWidget(forgot_btn)
        row.addStretch(1)
        row.addWidget(login_btn)
        layout = QVBoxLayout(self)
        layout.addWidget(title)
        layout.addLayout(form)
        layout.addWidget(self.error)
        layout.addLayout(row)

    def _login(self) -> None:
        try:
            if self.auth.login(self.user_edit.text(), self.pw_edit.text()):
                self.accept()
                return
            self.error.setText("Wrong username or password.")
        except AuthError as exc:
            self.error.setText(str(exc))
        self.pw_edit.clear()
        self.pw_edit.setFocus()

    def _forgot(self) -> None:
        if ResetDialog(self.auth, self.user_edit.text(), self).exec() == QDialog.Accepted:
            self.error.setText("")
            self.pw_edit.clear()
            self.pw_edit.setFocus()


def authenticate(auth: AuthManager) -> bool:
    """Show first-run setup or the login. True = signed in, False = cancelled."""
    dialog = LoginDialog(auth) if auth.has_admin() else SetupDialog(auth)
    return dialog.exec() == QDialog.Accepted
