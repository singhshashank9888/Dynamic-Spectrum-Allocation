"""
app/main.py
-----------
Entry point.

    python -m app.main              start the application
    python -m app.main --selftest   headless check that everything works (used by the installer build)
"""
import multiprocessing
import os
import sys

# Keep numeric libraries from starting a thread per CPU core (it can make a laptop sluggish).
for _name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ.setdefault(_name, "2")

import logging
import traceback
from logging.handlers import RotatingFileHandler

from app import __version__
from app.paths import logs_dir, resource_path, user_data_dir


def setup_logging() -> None:
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        file_handler = RotatingFileHandler(
            logs_dir() / "cognishield.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
        )
        file_handler.setFormatter(fmt)
        root.addHandler(file_handler)
    except OSError:
        pass
    if sys.stderr is not None:                       # no console in the installed (windowed) app
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        root.addHandler(console)


def install_excepthook() -> None:
    """Show unexpected errors in a dialog instead of silently closing the window."""
    from PySide6.QtWidgets import QMessageBox

    def hook(exc_type, exc, tb):
        logging.getLogger("cognishield").critical("Unhandled error", exc_info=(exc_type, exc, tb))
        text = "".join(traceback.format_exception_only(exc_type, exc)).strip()
        QMessageBox.critical(
            None, "CogniShield error",
            f"{text}\n\nDetails were saved to:\n{logs_dir() / 'cognishield.log'}",
        )

    sys.excepthook = hook


def main() -> int:
    multiprocessing.freeze_support()                 # required for frozen Windows apps
    setup_logging()
    if "--selftest" in sys.argv:
        from app.selftest import run_selftest
        return run_selftest()

    from PySide6.QtCore import QLockFile
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from app.database.database import Database
    from app.security.auth import AuthManager
    from app.ui.login_dialog import authenticate
    from app.ui.main_window import CogniShieldWindow

    app = QApplication(sys.argv)
    app.setApplicationName("CogniShield")
    icon_file = resource_path("assets", "cognishield.ico")
    if icon_file.exists():
        app.setWindowIcon(QIcon(str(icon_file)))
    install_excepthook()

    # Only one copy may run: two copies would fight over the RTL-SDR and the database.
    instance_lock = QLockFile(str(user_data_dir() / "cognishield.lock"))
    instance_lock.setStaleLockTime(30_000)
    if not instance_lock.tryLock(200):
        QMessageBox.information(None, "CogniShield", "CogniShield is already running.")
        return 0

    database = Database()
    auth = AuthManager(database)
    if not authenticate(auth):                       # first start: create admin; later: sign in
        database.close()
        return 0

    window = CogniShieldWindow(database, auth)
    window.show()
    logging.getLogger("cognishield").info("CogniShield %s started", __version__)
    code = app.exec()
    instance_lock.unlock()
    return code


if __name__ == "__main__":
    sys.exit(main())
