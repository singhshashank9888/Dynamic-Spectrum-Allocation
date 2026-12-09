"""
app/paths.py
------------
One place that knows where things live, for BOTH ways of running the app:

  * development  - run from the project folder (python -m app.main)
  * installed    - the PyInstaller build inside "C:\\Program Files\\CogniShield"

Rules
  - Program files (drivers, icon) are read-only when installed.
  - Anything the app WRITES (database, logs) goes to the user's data folder,
    never into Program Files, because normal users cannot write there.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "CogniShield"


def is_frozen() -> bool:
    """True when running as the installed .exe built with PyInstaller."""
    return bool(getattr(sys, "frozen", False))


def app_root() -> Path:
    """Folder that contains the program (project root, or the install folder)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def resource_path(*parts: str) -> Path:
    """Path of a bundled read-only resource such as drivers/ or assets/."""
    if is_frozen():
        base = Path(getattr(sys, "_MEIPASS", app_root()))
        candidate = base.joinpath(*parts)
        if candidate.exists():
            return candidate
    return app_root().joinpath(*parts)


def user_data_dir() -> Path:
    """Writable folder for the database and logs."""
    if is_frozen():
        if os.name == "nt":
            base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        else:
            base = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share"))
        folder = base / APP_NAME
    else:
        folder = app_root() / "data"            # keep dev data inside the project
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def logs_dir() -> Path:
    folder = user_data_dir() / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def driver_dirs() -> list[Path]:
    """Places where librtlsdr / rtlsdr.dll may be shipped, most specific first."""
    candidates = [resource_path("drivers"), app_root() / "drivers"]
    seen, result = set(), []
    for c in candidates:
        if c.is_dir() and str(c) not in seen:
            seen.add(str(c))
            result.append(c)
    return result
